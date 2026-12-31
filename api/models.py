from decimal import Decimal
from pathlib import Path
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.text import get_valid_filename, slugify

from .business_days import sumar_dias_habiles

CLAVE_ALFABETO = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'


def generar_clave_seguridad() -> str:
    """Genera una clave web corta sin caracteres ambiguos (ej. UNS-7K4M-SEC)."""
    codigo = ''.join(secrets.choice(CLAVE_ALFABETO) for _ in range(4))
    return f'UNS-{codigo}-SEC'


def documento_upload_path(instance: 'DocumentoAdjunto', filename: str) -> str:
    """Ruta organizada para archivos subidos: expedientes/<anio>/<numero_expediente>/<archivo>."""
    safe_name = get_valid_filename(Path(filename).name) or 'documento.pdf'
    expediente = instance.expediente
    numero = expediente.numero_expediente or 'SIN-CODIGO'
    fecha_ref = expediente.fecha_ingreso or timezone.now()
    anio = timezone.localtime(fecha_ref).year if timezone.is_aware(fecha_ref) else fecha_ref.year
    return f'expedientes/{anio}/{numero}/{safe_name}'


class Categoria(models.Model):
    class GrupoPortal(models.TextChoices):
        ADMISION = 'admision', 'Admisión y Convalidación'
        GRADOS = 'grados', 'Grados y Títulos'
        CERTIFICADOS = 'certificados', 'Certificados y Constancias'
        POSGRADO = 'posgrado', 'Posgrado'
        ADMINISTRATIVO = 'administrativo', 'Administrativo e Institucional'

    nombre = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    grupo_portal = models.CharField(
        max_length=30,
        choices=GrupoPortal.choices,
        default=GrupoPortal.ADMINISTRATIVO,
        db_index=True,
    )
    orden = models.PositiveSmallIntegerField(default=0)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['orden', 'nombre']
        verbose_name = 'Categoría'
        verbose_name_plural = 'Categorías'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.nombre)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre


class UnidadResponsable(models.Model):
    nombre = models.CharField(max_length=150, unique=True)
    sigla = models.CharField(max_length=30, blank=True)
    direccion = models.CharField(max_length=255, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Unidad Responsable'
        verbose_name_plural = 'Unidades Responsables'

    def __str__(self):
        return f'{self.nombre} ({self.sigla})' if self.sigla else self.nombre


class Sede(models.Model):
    nombre = models.CharField(
        max_length=220,
        blank=True,
        help_text='Etiqueta completa de la unidad de presentación y sede (se autogenera si se deja vacío).',
    )
    unidad_presentacion = models.CharField(max_length=150)
    ubicacion = models.CharField(max_length=150, db_index=True)
    direccion = models.CharField(max_length=255, blank=True)
    es_filial = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['ubicacion', 'unidad_presentacion']
        verbose_name = 'Sede de Presentación'
        verbose_name_plural = 'Sedes de Presentación'
        constraints = [
            models.UniqueConstraint(
                fields=['unidad_presentacion', 'ubicacion'],
                name='unique_sede_unidad_ubicacion',
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.nombre:
            self.nombre = f'{self.unidad_presentacion} : {self.ubicacion}'
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre or f'{self.unidad_presentacion} : {self.ubicacion}'


class Procedimiento(models.Model):
    class TipoTramite(models.TextChoices):
        PA = 'PA', 'Procedimiento Administrativo (PA)'
        PE = 'PE', 'Servicio en Exclusividad (PE)'

    class SilencioAdministrativo(models.TextChoices):
        POSITIVO = 'POSITIVO', 'Positivo'
        NEGATIVO = 'NEGATIVO', 'Negativo'
        AUTOMATICA = 'AUTOMATICA', 'Aprobación Automática'
        NO_APLICA = 'NO_APLICA', 'No aplica (servicio)'

    class ModalidadAtencion(models.TextChoices):
        VIRTUAL = 'VIRTUAL', 'Virtual'
        PRESENCIAL = 'PRESENCIAL', 'Presencial'
        MIXTO = 'MIXTO', 'Mixto (Virtual y Presencial)'

    codigo = models.CharField(max_length=20, unique=True, db_index=True)
    tipo = models.CharField(
        max_length=2,
        choices=TipoTramite.choices,
        default=TipoTramite.PA,
    )
    categoria = models.ForeignKey(
        Categoria,
        on_delete=models.PROTECT,
        related_name='procedimientos',
    )
    unidad_responsable = models.ForeignKey(
        UnidadResponsable,
        on_delete=models.PROTECT,
        related_name='procedimientos',
    )
    denominacion = models.CharField(max_length=255)
    descripcion = models.TextField(blank=True)
    monto_principal = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    es_gratuito = models.BooleanField(default=False)
    conceptos_pago = models.TextField(blank=True)
    plazo_dias_habiles = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )
    silencio_administrativo = models.CharField(
        max_length=20,
        choices=SilencioAdministrativo.choices,
        default=SilencioAdministrativo.NO_APLICA,
    )
    canal_virtual = models.BooleanField(default=False)
    portal_tramite = models.BooleanField(default=False)
    modalidad = models.CharField(
        max_length=15,
        choices=ModalidadAtencion.choices,
        default=ModalidadAtencion.PRESENCIAL,
    )
    sedes_presentacion = models.ManyToManyField(
        Sede,
        related_name='procedimientos',
        blank=True,
    )
    pagina_pdf = models.PositiveSmallIntegerField(null=True, blank=True)
    base_legal = models.TextField(blank=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['codigo']
        verbose_name = 'Procedimiento TUPA'
        verbose_name_plural = 'Procedimientos TUPA'
        indexes = [
            models.Index(fields=['tipo'], name='idx_proc_tipo'),
            models.Index(fields=['canal_virtual'], name='idx_proc_canal_virtual'),
            models.Index(fields=['es_gratuito'], name='idx_proc_es_gratuito'),
            models.Index(fields=['silencio_administrativo'], name='idx_proc_silencio'),
            models.Index(fields=['plazo_dias_habiles'], name='idx_proc_plazo'),
            models.Index(fields=['modalidad'], name='idx_proc_modalidad'),
            models.Index(fields=['activo', 'codigo'], name='idx_proc_activo_codigo'),
        ]

    def clean(self):
        super().clean()
        if self.es_gratuito and self.monto_principal > Decimal('0.00'):
            raise ValidationError(
                {'monto_principal': 'Un procedimiento gratuito debe tener monto principal igual a 0.00.'}
            )

    def __str__(self):
        return f'{self.codigo} - {self.denominacion}'


class Requisito(models.Model):
    procedimiento = models.ForeignKey(
        Procedimiento,
        on_delete=models.CASCADE,
        related_name='requisitos',
    )
    orden = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    descripcion = models.TextField()
    es_obligatorio = models.BooleanField(default=True)
    nota_aclaratoria = models.TextField(blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['procedimiento', 'orden']
        verbose_name = 'Requisito'
        verbose_name_plural = 'Requisitos'
        constraints = [
            models.UniqueConstraint(
                fields=['procedimiento', 'orden'],
                name='unique_requisito_procedimiento_orden',
            ),
        ]

    def __str__(self):
        resumen = self.descripcion[:60] + ('...' if len(self.descripcion) > 60 else '')
        return f'{self.procedimiento.codigo} #{self.orden}: {resumen}'


class Feriado(models.Model):
    fecha = models.DateField(unique=True, db_index=True)
    descripcion = models.CharField(max_length=150)
    es_local_cusco = models.BooleanField(default=False)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['fecha']
        verbose_name = 'Feriado'
        verbose_name_plural = 'Feriados'

    def __str__(self):
        alcance = 'Cusco' if self.es_local_cusco else 'Nacional'
        return f'{self.fecha.isoformat()} — {self.descripcion} ({alcance})'


class SecuenciaExpediente(models.Model):
    anio = models.PositiveSmallIntegerField(unique=True)
    ultimo_correlativo = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-anio']
        verbose_name = 'Secuencia de Expediente'
        verbose_name_plural = 'Secuencias de Expedientes'

    @classmethod
    def siguiente_numero(cls, anio: int) -> str:
        """Genera el siguiente código atómico EXP-YYYY-XXXXXX sin colisiones concurrentes."""
        with transaction.atomic():
            secuencia, _ = cls.objects.select_for_update().get_or_create(
                anio=anio,
                defaults={'ultimo_correlativo': 0},
            )
            secuencia.ultimo_correlativo += 1
            secuencia.save(update_fields=['ultimo_correlativo'])
            return f'EXP-{anio}-{secuencia.ultimo_correlativo:06d}'

    def __str__(self):
        return f'{self.anio}: {self.ultimo_correlativo:06d}'


class Expediente(models.Model):
    class CanalIngreso(models.TextChoices):
        VIRTUAL = 'VIRTUAL', 'Virtual'
        PRESENCIAL = 'PRESENCIAL', 'Presencial'

    class EstadoExpediente(models.TextChoices):
        REGISTRADO = 'REGISTRADO', 'Registrado'
        EN_CALIFICACION = 'EN_CALIFICACION', 'En Calificación'
        OBSERVADO = 'OBSERVADO', 'Observado'
        SUBSANADO = 'SUBSANADO', 'Subsanado'
        APROBADO = 'APROBADO', 'Aprobado'
        RECHAZADO = 'RECHAZADO', 'Rechazado'

    numero_expediente = models.CharField(
        max_length=25,
        unique=True,
        db_index=True,
        blank=True,
    )
    clave_seguridad = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        blank=True,
    )
    procedimiento = models.ForeignKey(
        Procedimiento,
        on_delete=models.PROTECT,
        related_name='expedientes',
    )
    solicitante = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='expedientes_solicitados',
        null=True,
        blank=True,
    )
    canal_ingreso = models.CharField(
        max_length=15,
        choices=CanalIngreso.choices,
        default=CanalIngreso.VIRTUAL,
    )
    sede_recepcion = models.ForeignKey(
        Sede,
        on_delete=models.PROTECT,
        related_name='expedientes_recibidos',
        null=True,
        blank=True,
    )

    # Snapshot de datos del administrado al momento de presentar la solicitud
    dni_administrado = models.CharField(max_length=20, db_index=True)
    nombre_administrado = models.CharField(max_length=200)
    correo_administrado = models.EmailField(blank=True)
    telefono_administrado = models.CharField(max_length=20, blank=True)
    carrera_destino = models.CharField(max_length=150, blank=True)

    # Pago de tasa TUPA
    monto_pagado = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    numero_operacion_pago = models.CharField(max_length=60, blank=True)
    fecha_pago = models.DateField(null=True, blank=True)
    voucher_verificado = models.BooleanField(default=False)

    # Estado procesal, declaraciones y plazos
    estado = models.CharField(
        max_length=20,
        choices=EstadoExpediente.choices,
        default=EstadoExpediente.REGISTRADO,
    )
    observaciones_solicitante = models.TextField(blank=True)
    aclaracion_ciudadano = models.TextField(blank=True)
    dictamen_tecnico = models.TextField(blank=True)
    declaracion_jurada_aceptada = models.BooleanField(default=False)
    firma_simulada_en = models.DateTimeField(null=True, blank=True)

    fecha_ingreso = models.DateTimeField(default=timezone.now, db_index=True)
    fecha_limite_legal = models.DateField(null=True, blank=True, db_index=True)
    fecha_limite_subsanacion = models.DateTimeField(null=True, blank=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    total_folios = models.PositiveIntegerField(default=0)
    unidad_actual = models.ForeignKey(
        UnidadResponsable,
        on_delete=models.PROTECT,
        related_name='expedientes_en_unidad',
        null=True,
        blank=True,
    )
    asignado_a = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='expedientes_asignados',
        null=True,
        blank=True,
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-fecha_ingreso', '-id']
        verbose_name = 'Expediente'
        verbose_name_plural = 'Expedientes'
        indexes = [
            models.Index(fields=['estado', 'fecha_ingreso'], name='idx_exp_estado_fecha'),
            models.Index(fields=['canal_ingreso'], name='idx_exp_canal'),
            models.Index(fields=['solicitante', 'estado'], name='idx_exp_solicitante_estado'),
            models.Index(fields=['unidad_actual', 'estado'], name='idx_exp_unidad_estado'),
        ]

    def _generar_clave_unica(self) -> str:
        for _ in range(20):
            candidata = generar_clave_seguridad()
            if not Expediente.objects.filter(clave_seguridad=candidata).exists():
                return candidata
        raise ValidationError('No fue posible generar una clave de seguridad única.')

    def save(self, *args, **kwargs):
        if not self.fecha_ingreso:
            self.fecha_ingreso = timezone.now()

        if not self.numero_expediente:
            fecha_ref = (
                timezone.localtime(self.fecha_ingreso)
                if timezone.is_aware(self.fecha_ingreso)
                else self.fecha_ingreso
            )
            self.numero_expediente = SecuenciaExpediente.siguiente_numero(fecha_ref.year)

        if not self.clave_seguridad:
            self.clave_seguridad = self._generar_clave_unica()

        if self.unidad_actual_id is None and self.procedimiento_id is not None:
            self.unidad_actual = self.procedimiento.unidad_responsable

        if self.fecha_limite_legal is None and self.procedimiento_id is not None:
            self.fecha_limite_legal = sumar_dias_habiles(
                self.fecha_ingreso,
                self.procedimiento.plazo_dias_habiles,
            )

        super().save(*args, **kwargs)

    @property
    def etapa_actual(self) -> int:
        if self.estado in (self.EstadoExpediente.APROBADO, self.EstadoExpediente.RECHAZADO):
            return 5
        if self.estado in (
            self.EstadoExpediente.EN_CALIFICACION,
            self.EstadoExpediente.OBSERVADO,
            self.EstadoExpediente.SUBSANADO,
        ):
            return 2
        return 1

    def etapa_segun_trazabilidad(self, ultimo_evento):
        if ultimo_evento and ultimo_evento.estado_resultante == self.estado:
            return max(self.etapa_actual, ultimo_evento.etapa)
        return self.etapa_actual

    def __str__(self):
        return f'{self.numero_expediente} — {self.procedimiento.codigo} ({self.get_estado_display()})'


class DocumentoAdjunto(models.Model):
    class TipoAdjunto(models.TextChoices):
        REQUISITO = 'REQUISITO', 'Requisito'
        VOUCHER = 'VOUCHER', 'Comprobante de Pago'
        ANEXO = 'ANEXO', 'Anexo / Subsanación'

    class EstadoCalificacion(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        CONFORME = 'CONFORME', 'Conforme'
        OBSERVADO = 'OBSERVADO', 'Observado'
        NO_CUMPLE = 'NO_CUMPLE', 'No cumple'

    expediente = models.ForeignKey(
        Expediente,
        on_delete=models.CASCADE,
        related_name='documentos',
    )
    requisito = models.ForeignKey(
        Requisito,
        on_delete=models.SET_NULL,
        related_name='documentos_adjuntos',
        null=True,
        blank=True,
    )
    tipo_adjunto = models.CharField(
        max_length=15,
        choices=TipoAdjunto.choices,
        default=TipoAdjunto.REQUISITO,
    )
    archivo = models.FileField(upload_to=documento_upload_path)
    nombre_original = models.CharField(max_length=255, blank=True)
    tamano_bytes = models.PositiveBigIntegerField(default=0)
    folio_inicio = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    folio_fin = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    estado_calificacion = models.CharField(
        max_length=15,
        choices=EstadoCalificacion.choices,
        default=EstadoCalificacion.PENDIENTE,
    )
    observacion_evaluador = models.TextField(blank=True)
    version = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['expediente', 'folio_inicio', 'id']
        verbose_name = 'Documento Adjunto'
        verbose_name_plural = 'Documentos Adjuntos'
        indexes = [
            models.Index(
                fields=['expediente', 'estado_calificacion'],
                name='idx_doc_exp_estado',
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.folio_inicio is not None
            and self.folio_fin is not None
            and self.folio_fin < self.folio_inicio
        ):
            raise ValidationError(
                {'folio_fin': 'El folio final no puede ser menor al folio inicial.'}
            )

    def save(self, *args, **kwargs):
        if self.archivo and not self.nombre_original:
            self.nombre_original = Path(self.archivo.name).name
        if self.archivo and not self.tamano_bytes:
            try:
                self.tamano_bytes = self.archivo.size
            except OSError:
                pass
        super().save(*args, **kwargs)

    @property
    def rango_folios(self) -> str:
        if self.folio_inicio is None:
            return ''
        if self.folio_fin is None or self.folio_fin == self.folio_inicio:
            return f'Folio {self.folio_inicio:03d}'
        return f'Folios {self.folio_inicio:03d} al {self.folio_fin:03d}'

    def __str__(self):
        etiqueta = self.nombre_original or self.get_tipo_adjunto_display()
        return f'{self.expediente.numero_expediente} — {etiqueta} (v{self.version})'


class TrazabilidadExpediente(models.Model):
    expediente = models.ForeignKey(
        Expediente,
        on_delete=models.CASCADE,
        related_name='trazabilidad',
    )
    etapa = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    estado_resultante = models.CharField(
        max_length=20,
        choices=Expediente.EstadoExpediente.choices,
    )
    titulo = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='eventos_trazabilidad',
        null=True,
        blank=True,
    )
    creado_en = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['creado_en', 'id']
        verbose_name = 'Evento de Trazabilidad'
        verbose_name_plural = 'Trazabilidad de Expedientes'
        indexes = [
            models.Index(fields=['expediente', 'creado_en'], name='idx_traza_exp_fecha'),
        ]

    def __str__(self):
        return f'{self.expediente.numero_expediente} [Etapa {self.etapa}] {self.titulo}'


class PerfilUsuario(models.Model):
    class RolUsuario(models.TextChoices):
        CIUDADANO = 'CIUDADANO', 'Ciudadano / Estudiante'
        OPERADOR = 'OPERADOR', 'Operador de Mesa de Partes'
        EVALUADOR = 'EVALUADOR', 'Evaluador / Especialista'
        ADMIN = 'ADMIN', 'Administrador del Sistema'

    class TipoDocumento(models.TextChoices):
        DNI = 'DNI', 'Documento Nacional de Identidad (DNI)'
        CE = 'CE', 'Carné de Extranjería (CE)'
        PASAPORTE = 'PASAPORTE', 'Pasaporte'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='perfil',
    )
    rol = models.CharField(
        max_length=20,
        choices=RolUsuario.choices,
        default=RolUsuario.CIUDADANO,
        db_index=True,
    )
    tipo_documento = models.CharField(
        max_length=15,
        choices=TipoDocumento.choices,
        default=TipoDocumento.DNI,
    )
    numero_documento = models.CharField(max_length=20, unique=True, db_index=True)
    telefono = models.CharField(max_length=20, blank=True)
    unidad_responsable = models.ForeignKey(
        UnidadResponsable,
        on_delete=models.SET_NULL,
        related_name='personal_asignado',
        null=True,
        blank=True,
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['rol', 'numero_documento']
        verbose_name = 'Perfil de Usuario'
        verbose_name_plural = 'Perfiles de Usuario'
        indexes = [
            models.Index(
                fields=['tipo_documento', 'numero_documento'],
                name='idx_perfil_tipo_num_doc',
            ),
        ]

    @property
    def es_personal_administrativo(self) -> bool:
        return self.rol in (
            self.RolUsuario.OPERADOR,
            self.RolUsuario.EVALUADOR,
            self.RolUsuario.ADMIN,
        )

    @property
    def nombre_completo(self) -> str:
        full_name = self.user.get_full_name().strip()
        return full_name or self.user.username

    def __str__(self):
        return f'{self.nombre_completo} ({self.get_rol_display()} · {self.numero_documento})'
