import csv
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api.models import Categoria, Procedimiento, Requisito, Sede, UnidadResponsable


DATA_DIR = Path(__file__).resolve().parents[2] / 'data'
ARCHIVO_PROCEDIMIENTOS = 'tupa_procedimientos.csv'
ARCHIVO_REQUISITOS = 'tupa_requisitos.csv'

COLUMNAS_PROCEDIMIENTOS = {
    'codigo', 'tipo', 'categoria', 'denominacion', 'monto_principal_s/',
    'gratuito', 'conceptos_de_pago', 'plazo_dias_habiles',
    'silencio_administrativo', 'unidad_responsable', 'unidades_de_presentacion',
    'canal_virtual', 'portal_tramite', 'n_requisitos', 'pagina_pdf',
}
COLUMNAS_REQUISITOS = {'codigo', 'orden', 'requisito'}

TIPO = Procedimiento.TipoTramite
SILENCIO = Procedimiento.SilencioAdministrativo
MODALIDAD = Procedimiento.ModalidadAtencion
GRUPO_PORTAL = Categoria.GrupoPortal
GRUPO_POR_CATEGORIA = {
    'Admisión pregrado': GRUPO_PORTAL.ADMISION,
    'Admisión y traslados': GRUPO_PORTAL.ADMISION,
    'Convalidación y homologación': GRUPO_PORTAL.ADMISION,
    'Ingreso y matrícula': GRUPO_PORTAL.ADMISION,
    'Matrícula, cursos y reserva': GRUPO_PORTAL.ADMISION,
    'Residentado médico': GRUPO_PORTAL.ADMISION,
    'Segunda especialidad': GRUPO_PORTAL.ADMISION,
    'Grados, títulos y tesis': GRUPO_PORTAL.GRADOS,
    'Tesis, dictámenes y diplomas (pregrado)': GRUPO_PORTAL.GRADOS,
    'Certificados, constancias y certificaciones': GRUPO_PORTAL.CERTIFICADOS,
    'Constancias y acceso a información': GRUPO_PORTAL.CERTIFICADOS,
    'Carnés y biblioteca': GRUPO_PORTAL.CERTIFICADOS,
    'Posgrado: actos y certificados': GRUPO_PORTAL.POSGRADO,
    'Posgrado: admisión y matrícula': GRUPO_PORTAL.POSGRADO,
    'Posgrado: tesis, grados y diplomas': GRUPO_PORTAL.POSGRADO,
    'Bienestar, subsidios, renuncia y cese': GRUPO_PORTAL.ADMINISTRATIVO,
    'Devolución de pagos': GRUPO_PORTAL.ADMINISTRATIVO,
    'Pensiones D.L. 20530': GRUPO_PORTAL.ADMINISTRATIVO,
    'Recursos administrativos': GRUPO_PORTAL.ADMINISTRATIVO,
    'Visitantes y escolares': GRUPO_PORTAL.ADMINISTRATIVO,
}
SILENCIOS = {
    'positivo': SILENCIO.POSITIVO,
    'negativo': SILENCIO.NEGATIVO,
    'automática': SILENCIO.AUTOMATICA,
    'automatica': SILENCIO.AUTOMATICA,
    'aprobación automática': SILENCIO.AUTOMATICA,
    'no aplica': SILENCIO.NO_APLICA,
    'no aplica (servicio)': SILENCIO.NO_APLICA,
    'no_aplica': SILENCIO.NO_APLICA,
}


@dataclass(frozen=True)
class FilaProcedimiento:
    categoria: str
    unidad_responsable: str
    sedes: list[tuple[str, str]]
    cantidad_requisitos: int
    campos: dict


def leer_csv(nombre, columnas):
    ruta = DATA_DIR / nombre
    linea = 1
    try:
        with ruta.open(encoding='utf-8-sig', newline='') as archivo:
            lector = csv.DictReader(archivo, delimiter=';', strict=True)
            faltantes = columnas - set(lector.fieldnames or ())
            if faltantes:
                raise CommandError(f'{nombre}: faltan columnas: {", ".join(sorted(faltantes))}.')
            for fila in lector:
                linea = lector.line_num
                if None in fila or None in fila.values():
                    raise CommandError(f'{nombre}:{linea}: número de columnas incorrecto.')
                yield linea, fila
    except (OSError, UnicodeError, csv.Error) as error:
        raise CommandError(f'{nombre}:{linea}: {error}') from error


def tipo_tramite(etiqueta, codigo):
    etiqueta = etiqueta.strip().casefold()
    if etiqueta == 'pa' or etiqueta.startswith('procedimiento'):
        return TIPO.PA
    if etiqueta in {'pe', 'se'} or etiqueta.startswith('servicio'):
        return TIPO.PE
    if codigo.upper().startswith('PA'):
        return TIPO.PA
    # Los archivos oficiales identifican los servicios con códigos SE….
    if codigo.upper().startswith(('PE', 'SE')):
        return TIPO.PE
    raise ValueError(f'tipo de trámite desconocido: {etiqueta!r} para {codigo}.')


def booleano(fila, campo):
    valor = fila[campo].strip().casefold()
    if valor in {'sí', 'si'}:
        return True
    if valor == 'no':
        return False
    raise ValueError(f'{campo} debe ser Sí o No, se recibió {fila[campo]!r}.')


def texto_requerido(fila, campo):
    valor = fila[campo]
    if not valor.strip():
        raise ValueError(f'{campo} está vacío.')
    return valor


def entero(fila, campo, minimo=1):
    valor = fila[campo]
    if not valor.strip().isdecimal() or int(valor) < minimo:
        raise ValueError(f'{campo} debe ser un entero mayor o igual a {minimo}.')
    return int(valor)


def sedes_presentacion(texto):
    sedes = []
    if texto.strip():
        for entrada in texto.split('|'):
            unidad, _, ubicacion = (parte.strip() for parte in entrada.partition(':'))
            if not unidad or not ubicacion:
                raise ValueError(f'unidad de presentación inválida: {entrada!r}.')
            sedes.append((unidad, ubicacion))
    return sedes


def leer_procedimientos():
    procedimientos = {}
    campo_monto = Procedimiento._meta.get_field('monto_principal')
    for linea, fila in leer_csv(ARCHIVO_PROCEDIMIENTOS, COLUMNAS_PROCEDIMIENTOS):
        try:
            codigo = texto_requerido(fila, 'codigo').strip()
            if codigo in procedimientos:
                raise ValueError(f'código duplicado: {codigo}.')
            gratuito = booleano(fila, 'gratuito')
            virtual = booleano(fila, 'canal_virtual')
            monto = fila['monto_principal_s/'].strip()
            silencio = SILENCIOS.get(fila['silencio_administrativo'].strip().casefold())
            if silencio is None:
                raise ValueError(f'silencio administrativo desconocido: {fila["silencio_administrativo"]!r}.')

            procedimientos[codigo] = FilaProcedimiento(
                categoria=texto_requerido(fila, 'categoria'),
                unidad_responsable=texto_requerido(fila, 'unidad_responsable'),
                sedes=sedes_presentacion(fila['unidades_de_presentacion']),
                cantidad_requisitos=entero(fila, 'n_requisitos', minimo=0),
                campos={
                    'tipo': tipo_tramite(fila['tipo'], codigo),
                    'denominacion': texto_requerido(fila, 'denominacion'),
                    'monto_principal': Decimal('0.00') if gratuito or not monto else campo_monto.clean(monto, None),
                    'es_gratuito': gratuito,
                    'conceptos_pago': fila['conceptos_de_pago'],
                    'plazo_dias_habiles': entero(fila, 'plazo_dias_habiles'),
                    'silencio_administrativo': silencio,
                    'canal_virtual': virtual,
                    'portal_tramite': booleano(fila, 'portal_tramite'),
                    'modalidad': MODALIDAD.VIRTUAL if virtual else MODALIDAD.PRESENCIAL,
                    'pagina_pdf': entero(fila, 'pagina_pdf') if fila['pagina_pdf'].strip() else None,
                },
            )
        except (ValidationError, ValueError) as error:
            raise CommandError(f'{ARCHIVO_PROCEDIMIENTOS}:{linea}: {error}') from error
    return procedimientos


def leer_requisitos(procedimientos):
    requisitos = {}
    cantidades = Counter()
    for linea, fila in leer_csv(ARCHIVO_REQUISITOS, COLUMNAS_REQUISITOS):
        try:
            codigo = texto_requerido(fila, 'codigo').strip()
            orden = entero(fila, 'orden')
            if codigo not in procedimientos:
                raise ValueError(f'el procedimiento {codigo} no existe en {ARCHIVO_PROCEDIMIENTOS}.')
            if (codigo, orden) in requisitos:
                raise ValueError(f'requisito duplicado: {codigo}, orden {orden}.')
            requisitos[codigo, orden] = texto_requerido(fila, 'requisito')
            cantidades[codigo] += 1
        except ValueError as error:
            raise CommandError(f'{ARCHIVO_REQUISITOS}:{linea}: {error}') from error

    for codigo, fila in procedimientos.items():
        if cantidades[codigo] != fila.cantidad_requisitos:
            raise CommandError(
                f'{codigo}: se esperaban {fila.cantidad_requisitos} requisitos en '
                f'{ARCHIVO_REQUISITOS} y se encontraron {cantidades[codigo]}.'
            )
    return requisitos


@transaction.atomic
def guardar_catalogo(procedimientos, requisitos):
    guardados = {}
    for codigo, fila in procedimientos.items():
        grupo = GRUPO_POR_CATEGORIA.get(fila.categoria)
        categoria, _ = Categoria.objects.update_or_create(
            nombre=fila.categoria,
            defaults={'grupo_portal': grupo} if grupo is not None else {},
        )
        unidad, _ = UnidadResponsable.objects.get_or_create(nombre=fila.unidad_responsable)
        procedimiento, _ = Procedimiento.objects.update_or_create(
            codigo=codigo,
            defaults={**fila.campos, 'categoria': categoria, 'unidad_responsable': unidad},
        )
        sedes = []
        for unidad_presentacion, ubicacion in fila.sedes:
            sede, _ = Sede.objects.get_or_create(
                unidad_presentacion=unidad_presentacion,
                ubicacion=ubicacion,
                defaults={'es_filial': ubicacion.casefold().startswith('filial ')},
            )
            sedes.append(sede)
        procedimiento.sedes_presentacion.set(sedes)
        guardados[codigo] = procedimiento

    for (codigo, orden), descripcion in requisitos.items():
        Requisito.objects.update_or_create(
            procedimiento=guardados[codigo],
            orden=orden,
            defaults={'descripcion': descripcion},
        )


class Command(BaseCommand):
    help = 'Importa el catálogo oficial del TUPA UNSAAC desde los dos CSV de la aplicación.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Valida los CSV y muestra sus conteos sin escribir en la base de datos.',
        )

    def handle(self, *args, **options):
        procedimientos = leer_procedimientos()
        requisitos = leer_requisitos(procedimientos)
        if options['dry_run']:
            resultado = 'Simulación completada. Sin cambios en la base de datos'
        else:
            guardar_catalogo(procedimientos, requisitos)
            resultado = 'Catálogo importado'

        virtuales = sum(fila.campos['canal_virtual'] for fila in procedimientos.values())
        gratuitos = sum(fila.campos['es_gratuito'] for fila in procedimientos.values())
        self.stdout.write(self.style.SUCCESS(
            f'{resultado}: {len(procedimientos)} procedimientos, {len(requisitos)} requisitos, '
            f'{virtuales} virtuales, {len(procedimientos) - virtuales} presenciales '
            f'y {gratuitos} gratuitos.'
        ))
