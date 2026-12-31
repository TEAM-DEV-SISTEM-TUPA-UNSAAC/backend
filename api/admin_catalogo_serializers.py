from collections.abc import Mapping
from decimal import Decimal
import re

from django.db import IntegrityError, transaction
from django.db.models import Max
from rest_framework import serializers

from .models import Categoria, Procedimiento, Requisito, Sede, UnidadResponsable
from .serializers import ProcedimientoDetailSerializer, ProcedimientoListSerializer

CODIGO_PROCEDIMIENTO_RE = re.compile(r'^[A-Z0-9][A-Z0-9._-]{0,19}$')
MAX_SMALLINT = 32767


class AdminRequisitoSerializer(serializers.ModelSerializer):
    procedimiento_codigo = serializers.CharField(
        source='procedimiento.codigo',
        read_only=True,
    )
    orden = serializers.IntegerField(
        min_value=1,
        max_value=MAX_SMALLINT,
        required=False,
        allow_null=True,
    )
    descripcion = serializers.CharField(allow_blank=False, trim_whitespace=True)
    es_obligatorio = serializers.BooleanField(required=False, default=True)
    nota_aclaratoria = serializers.CharField(
        required=False,
        allow_blank=True,
        default='',
    )

    class Meta:
        model = Requisito
        fields = (
            'id',
            'procedimiento_codigo',
            'orden',
            'descripcion',
            'es_obligatorio',
            'nota_aclaratoria',
            'creado_en',
            'actualizado_en',
        )
        read_only_fields = ('id', 'procedimiento_codigo', 'creado_en', 'actualizado_en')

    def validate_descripcion(self, value: str) -> str:
        limpio = value.strip()
        if not limpio:
            raise serializers.ValidationError('La descripción del requisito no puede estar vacía.')
        return limpio

    def validate(self, attrs):
        if 'orden' in attrs and attrs['orden'] is None:
            if self.instance is not None:
                raise serializers.ValidationError({'orden': 'El orden del requisito no puede ser nulo.'})
            attrs.pop('orden')

        procedimiento = (
            self.instance.procedimiento
            if self.instance is not None
            else self.context.get('procedimiento')
        )
        if procedimiento is not None and 'orden' in attrs:
            qs = Requisito.objects.filter(
                procedimiento=procedimiento,
                orden=attrs['orden'],
            )
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'orden': 'Ya existe un requisito con ese orden en este procedimiento.'}
                )
        return attrs

    def create(self, validated_data):
        procedimiento = self.context['procedimiento']
        try:
            with transaction.atomic():
                if 'orden' not in validated_data:
                    ultimo_orden = (
                        procedimiento.requisitos.aggregate(max_orden=Max('orden'))['max_orden']
                        or 0
                    )
                    siguiente_orden = ultimo_orden + 1
                    if siguiente_orden > MAX_SMALLINT:
                        raise serializers.ValidationError(
                            {'orden': 'Se alcanzó el límite máximo de orden para requisitos.'}
                        )
                    validated_data['orden'] = siguiente_orden
                return Requisito.objects.create(
                    procedimiento=procedimiento,
                    **validated_data,
                )
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {'orden': 'Ya existe un requisito con ese orden en este procedimiento.'}
            ) from exc

    def update(self, instance, validated_data):
        try:
            with transaction.atomic():
                for campo, valor in validated_data.items():
                    setattr(instance, campo, valor)
                instance.save()
                return instance
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {'orden': 'Ya existe un requisito con ese orden en este procedimiento.'}
            ) from exc


class AdminProcedimientoListSerializer(ProcedimientoListSerializer):
    class Meta(ProcedimientoListSerializer.Meta):
        fields = ProcedimientoListSerializer.Meta.fields + (
            'activo',
            'creado_en',
            'actualizado_en',
        )


class AdminProcedimientoDetailSerializer(ProcedimientoDetailSerializer):
    requisitos = AdminRequisitoSerializer(many=True, read_only=True)

    class Meta(ProcedimientoDetailSerializer.Meta):
        fields = ProcedimientoDetailSerializer.Meta.fields + (
            'activo',
            'creado_en',
            'actualizado_en',
        )


class AdminProcedimientoWriteSerializer(serializers.ModelSerializer):
    codigo = serializers.CharField(max_length=20)
    tipo = serializers.ChoiceField(
        choices=Procedimiento.TipoTramite.choices,
        default=Procedimiento.TipoTramite.PA,
        required=False,
    )
    categoria = serializers.PrimaryKeyRelatedField(queryset=Categoria.objects.all())
    unidad_responsable = serializers.PrimaryKeyRelatedField(
        queryset=UnidadResponsable.objects.all()
    )
    denominacion = serializers.CharField(max_length=255, allow_blank=False, trim_whitespace=True)
    descripcion = serializers.CharField(required=False, allow_blank=True, default='')
    monto_principal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.00'),
        required=False,
    )
    es_gratuito = serializers.BooleanField(required=False)
    conceptos_pago = serializers.CharField(required=False, allow_blank=True, default='')
    plazo_dias_habiles = serializers.IntegerField(
        min_value=1,
        max_value=MAX_SMALLINT,
        required=False,
    )
    silencio_administrativo = serializers.ChoiceField(
        choices=Procedimiento.SilencioAdministrativo.choices,
        required=False,
    )
    canal_virtual = serializers.BooleanField(required=False)
    portal_tramite = serializers.BooleanField(required=False)
    modalidad = serializers.ChoiceField(
        choices=Procedimiento.ModalidadAtencion.choices,
        required=False,
    )
    sedes_presentacion = serializers.PrimaryKeyRelatedField(
        queryset=Sede.objects.all(),
        many=True,
        required=False,
    )
    pagina_pdf = serializers.IntegerField(
        min_value=1,
        max_value=MAX_SMALLINT,
        required=False,
        allow_null=True,
    )
    base_legal = serializers.CharField(required=False, allow_blank=True, default='')
    activo = serializers.BooleanField(required=False)

    class Meta:
        model = Procedimiento
        fields = (
            'codigo',
            'tipo',
            'categoria',
            'unidad_responsable',
            'denominacion',
            'descripcion',
            'monto_principal',
            'es_gratuito',
            'conceptos_pago',
            'plazo_dias_habiles',
            'silencio_administrativo',
            'canal_virtual',
            'portal_tramite',
            'modalidad',
            'sedes_presentacion',
            'pagina_pdf',
            'base_legal',
            'activo',
        )

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            mutable = data.copy() if hasattr(data, 'copy') else dict(data)
            for alias, campo in (
                ('categoria_id', 'categoria'),
                ('unidad_responsable_id', 'unidad_responsable'),
            ):
                if alias in mutable:
                    if campo in mutable and str(mutable[alias]) != str(mutable[campo]):
                        raise serializers.ValidationError(
                            {campo: f'Conflicto entre los campos "{campo}" y "{alias}".'}
                        )
                    if campo not in mutable:
                        mutable[campo] = mutable[alias]
                    mutable.pop(alias, None)
            data = mutable
        return super().to_internal_value(data)

    def validate_codigo(self, value: str) -> str:
        codigo = value.strip().upper()
        if not codigo or not CODIGO_PROCEDIMIENTO_RE.fullmatch(codigo):
            raise serializers.ValidationError(
                'El código debe contener solo letras mayúsculas, dígitos, puntos, guiones o guion bajo.'
            )
        if self.instance is not None:
            if codigo != self.instance.codigo.upper():
                raise serializers.ValidationError(
                    'El código de un procedimiento existente no puede modificarse.'
                )
            return self.instance.codigo
        if Procedimiento.objects.filter(codigo__iexact=codigo).exists():
            raise serializers.ValidationError(
                'Ya existe un procedimiento registrado con este código.'
            )
        return codigo

    def validate_denominacion(self, value: str) -> str:
        limpio = value.strip()
        if not limpio:
            raise serializers.ValidationError('La denominación no puede estar vacía.')
        return limpio

    def validate(self, attrs):
        if self.instance is None:
            es_gratuito = attrs.get('es_gratuito', False)
            monto = attrs.get('monto_principal', Decimal('0.00'))
        else:
            es_gratuito = attrs.get('es_gratuito', self.instance.es_gratuito)
            monto = attrs.get('monto_principal', self.instance.monto_principal)

        if es_gratuito and monto > Decimal('0.00'):
            raise serializers.ValidationError(
                {'monto_principal': 'Un procedimiento gratuito debe tener monto principal igual a 0.00.'}
            )
        if not es_gratuito and monto <= Decimal('0.00'):
            raise serializers.ValidationError(
                {'monto_principal': 'Un procedimiento no gratuito debe tener un monto principal mayor a 0.00.'}
            )

        modalidad_cls = Procedimiento.ModalidadAtencion
        if self.instance is None:
            if 'modalidad' not in attrs:
                canal_virtual = attrs.get('canal_virtual', False)
                attrs['modalidad'] = (
                    modalidad_cls.VIRTUAL if canal_virtual else modalidad_cls.PRESENCIAL
                )
        elif 'canal_virtual' in attrs and 'modalidad' not in attrs:
            if not attrs['canal_virtual'] and self.instance.modalidad != modalidad_cls.PRESENCIAL:
                attrs['modalidad'] = modalidad_cls.PRESENCIAL
            elif attrs['canal_virtual'] and self.instance.modalidad == modalidad_cls.PRESENCIAL:
                attrs['modalidad'] = modalidad_cls.VIRTUAL

        return attrs

    def create(self, validated_data):
        sedes = validated_data.pop('sedes_presentacion', None)
        try:
            with transaction.atomic():
                procedimiento = Procedimiento.objects.create(**validated_data)
                if sedes is not None:
                    procedimiento.sedes_presentacion.set(sedes)
                return procedimiento
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {'codigo': 'Ya existe un procedimiento registrado con este código.'}
            ) from exc

    def update(self, instance, validated_data):
        sedes = validated_data.pop('sedes_presentacion', None)
        validated_data.pop('codigo', None)
        with transaction.atomic():
            for campo, valor in validated_data.items():
                setattr(instance, campo, valor)
            instance.save()
            if sedes is not None:
                instance.sedes_presentacion.set(sedes)
            return instance
