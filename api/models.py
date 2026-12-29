from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify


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
