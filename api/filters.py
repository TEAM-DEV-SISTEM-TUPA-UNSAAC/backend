from decimal import Decimal
import unicodedata

from django.db.models import Q, QuerySet

from .models import Procedimiento

ALLOWED_ORDERING_FIELDS = {
    'codigo',
    '-codigo',
    'denominacion',
    '-denominacion',
    'monto_principal',
    '-monto_principal',
    'plazo_dias_habiles',
    '-plazo_dias_habiles',
    'n_requisitos',
    '-n_requisitos',
    'activo',
    '-activo',
    'creado_en',
    '-creado_en',
    'actualizado_en',
    '-actualizado_en',
}

EVALUACION_ALIASES = {
    'inmediata': Procedimiento.SilencioAdministrativo.AUTOMATICA,
    'automatica': Procedimiento.SilencioAdministrativo.AUTOMATICA,
    'regular': Procedimiento.SilencioAdministrativo.NEGATIVO,
    'negativo': Procedimiento.SilencioAdministrativo.NEGATIVO,
    'positivo': Procedimiento.SilencioAdministrativo.POSITIVO,
    'servicio': Procedimiento.SilencioAdministrativo.NO_APLICA,
    'no_aplica': Procedimiento.SilencioAdministrativo.NO_APLICA,
}


def normalizar_texto(texto: str) -> str:
    """Normaliza texto a minúsculas y remueve tildes/diacríticos para búsqueda consistente."""
    nfkd = unicodedata.normalize('NFKD', texto or '')
    sin_tildes = ''.join(ch for ch in nfkd if not unicodedata.combining(ch))
    return sin_tildes.lower().strip()


def _parse_multi_param(params, name: str) -> list[str]:
    """Obtiene valores múltiples desde `?k=a,b` o `?k=a&k=b`."""
    values: list[str] = []
    raw_list = params.getlist(name) if hasattr(params, 'getlist') else [params.get(name, '')]
    for raw in raw_list:
        if not raw:
            continue
        for item in str(raw).split(','):
            cleaned = item.strip()
            if cleaned:
                values.append(cleaned)
    return values


def _parse_bool_param(raw: str | None) -> bool | None:
    if raw is None or not str(raw).strip():
        return None
    val = str(raw).strip().lower()
    if val in ('1', 'true', 'yes', 'si', 'sí'):
        return True
    if val in ('0', 'false', 'no'):
        return False
    return None


def _filtrar_por_busqueda_textual(queryset: QuerySet, query: str) -> QuerySet:
    tokens = [t for t in normalizar_texto(query).split() if t]
    if not tokens:
        return queryset

    candidates = queryset.values_list(
        'id',
        'codigo',
        'denominacion',
        'descripcion',
        'unidad_responsable__nombre',
        'categoria__nombre',
    )

    matching_ids = []
    for proc_id, codigo, denom, desc, unidad, categoria in candidates:
        haystack = normalizar_texto(f'{codigo} {denom} {desc} {unidad} {categoria}')
        if all(token in haystack for token in tokens):
            matching_ids.append(proc_id)

    return queryset.filter(id__in=matching_ids)


def filtrar_procedimientos(
    queryset: QuerySet,
    params,
    *,
    permitir_filtro_activo: bool = False,
) -> QuerySet:
    # 1. Categoría (por ID numérico o slug)
    categorias = _parse_multi_param(params, 'categoria')
    if categorias:
        cat_query = Q()
        for item in categorias:
            if item.isdigit():
                cat_query |= Q(categoria_id=int(item))
            else:
                cat_query |= Q(categoria__slug__iexact=item) | Q(categoria__nombre__iexact=item)
        queryset = queryset.filter(cat_query)

    # 2. Grupo macro del portal (pills rápidos y categorías principales)
    grupos = [g.lower() for g in _parse_multi_param(params, 'grupo_portal')]
    if grupos:
        queryset = queryset.filter(categoria__grupo_portal__in=grupos)

    # 3. Tipo de trámite (PA / PE)
    tipos = [t.upper() for t in _parse_multi_param(params, 'tipo')]
    if tipos:
        queryset = queryset.filter(tipo__in=tipos)

    # 4. Canal virtual (true / false)
    canal_virtual = _parse_bool_param(params.get('canal_virtual'))
    if canal_virtual is not None:
        queryset = queryset.filter(canal_virtual=canal_virtual)

    # 5. Modalidad (VIRTUAL / PRESENCIAL / MIXTO)
    modalidades = [m.upper() for m in _parse_multi_param(params, 'modalidad')]
    if modalidades:
        queryset = queryset.filter(modalidad__in=modalidades)

    # 6. Plazo de atención (inmediato / 2a5 / mayor5)
    plazos = [p.lower() for p in _parse_multi_param(params, 'plazo')]
    if plazos:
        plazo_q = Q()
        valid_plazo = False
        for rango in plazos:
            if rango == 'inmediato':
                plazo_q |= Q(plazo_dias_habiles__lte=1)
                valid_plazo = True
            elif rango == '2a5':
                plazo_q |= Q(plazo_dias_habiles__gte=2, plazo_dias_habiles__lte=5)
                valid_plazo = True
            elif rango == 'mayor5':
                plazo_q |= Q(plazo_dias_habiles__gt=5)
                valid_plazo = True
        if valid_plazo:
            queryset = queryset.filter(plazo_q)

    # 7. Derecho de pago (alias booleano `gratuito` y rangos `pago`)
    gratuito_flag = _parse_bool_param(params.get('gratuito'))
    if gratuito_flag is not None:
        queryset = queryset.filter(es_gratuito=gratuito_flag)

    pagos = [p.lower() for p in _parse_multi_param(params, 'pago')]
    if pagos:
        pago_q = Q()
        valid_pago = False
        for rango in pagos:
            if rango == 'gratuito':
                pago_q |= Q(es_gratuito=True) | Q(monto_principal=Decimal('0.00'))
                valid_pago = True
            elif rango == 'hasta_50':
                pago_q |= Q(
                    es_gratuito=False,
                    monto_principal__gt=Decimal('0.00'),
                    monto_principal__lte=Decimal('50.00'),
                )
                valid_pago = True
            elif rango == '50_a_100':
                pago_q |= Q(
                    es_gratuito=False,
                    monto_principal__gt=Decimal('50.00'),
                    monto_principal__lte=Decimal('100.00'),
                )
                valid_pago = True
            elif rango == 'mas_100':
                pago_q |= Q(es_gratuito=False, monto_principal__gt=Decimal('100.00'))
                valid_pago = True
        if valid_pago:
            queryset = queryset.filter(pago_q)

    # 8. Silencio administrativo y alias ciudadanos (`silencio` / `evaluacion`)
    silencios_raw = _parse_multi_param(params, 'silencio') + _parse_multi_param(
        params, 'evaluacion'
    )
    if silencios_raw:
        silencios = []
        for item in silencios_raw:
            key = item.lower()
            silencios.append(EVALUACION_ALIASES.get(key, item.upper()))
        queryset = queryset.filter(silencio_administrativo__in=silencios)

    # 9. Unidad responsable (ID numérico o nombre)
    unidades = _parse_multi_param(params, 'unidad')
    if unidades:
        unidad_q = Q()
        for item in unidades:
            if item.isdigit():
                unidad_q |= Q(unidad_responsable_id=int(item))
            else:
                unidad_q |= Q(unidad_responsable__nombre__icontains=item)
        queryset = queryset.filter(unidad_q)

    # 10. Estado activo/borrador (solo habilitado en el catálogo administrativo)
    if permitir_filtro_activo:
        activo_flag = _parse_bool_param(params.get('activo'))
        if activo_flag is not None:
            queryset = queryset.filter(activo=activo_flag)

    # 11. Búsqueda textual insensible a tildes y mayúsculas (`q`)
    search_query = params.get('q', '').strip()
    if search_query:
        queryset = _filtrar_por_busqueda_textual(queryset, search_query)

    return queryset


def ordenar_procedimientos(queryset: QuerySet, ordering_param: str | None) -> QuerySet:
    if not ordering_param:
        return queryset.order_by('codigo')

    fields = [
        f.strip()
        for f in ordering_param.split(',')
        if f.strip() in ALLOWED_ORDERING_FIELDS
    ]
    if not fields:
        return queryset.order_by('codigo')

    if 'codigo' not in fields and '-codigo' not in fields:
        fields.append('codigo')
    return queryset.order_by(*fields)
