from django.contrib import admin
from django.db.models import Count

from .models import Categoria, Procedimiento, Requisito, Sede, UnidadResponsable

admin.site.site_header = 'Portal TUPA UNSAAC — Administración'
admin.site.site_title = 'Admin TUPA UNSAAC'
admin.site.index_title = 'Gestión del Catálogo Normativo TUPA'


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'slug', 'grupo_portal', 'orden', 'total_procedimientos')
    list_filter = ('grupo_portal',)
    search_fields = ('nombre', 'slug')
    prepopulated_fields = {'slug': ('nombre',)}
    ordering = ('orden', 'nombre')
    readonly_fields = ('creado_en', 'actualizado_en')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _total_procedimientos=Count('procedimientos', distinct=True)
        )

    @admin.display(description='Procedimientos', ordering='_total_procedimientos')
    def total_procedimientos(self, obj):
        return obj._total_procedimientos


@admin.register(UnidadResponsable)
class UnidadResponsableAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'sigla', 'total_procedimientos')
    search_fields = ('nombre', 'sigla', 'direccion')
    ordering = ('nombre',)
    readonly_fields = ('creado_en', 'actualizado_en')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _total_procedimientos=Count('procedimientos', distinct=True)
        )

    @admin.display(description='Procedimientos', ordering='_total_procedimientos')
    def total_procedimientos(self, obj):
        return obj._total_procedimientos


@admin.register(Sede)
class SedeAdmin(admin.ModelAdmin):
    list_display = ('unidad_presentacion', 'ubicacion', 'es_filial', 'total_procedimientos')
    list_filter = ('es_filial', 'ubicacion')
    search_fields = ('nombre', 'unidad_presentacion', 'ubicacion', 'direccion')
    ordering = ('ubicacion', 'unidad_presentacion')
    readonly_fields = ('creado_en', 'actualizado_en')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _total_procedimientos=Count('procedimientos', distinct=True)
        )

    @admin.display(description='Procedimientos', ordering='_total_procedimientos')
    def total_procedimientos(self, obj):
        return obj._total_procedimientos


class RequisitoInline(admin.TabularInline):
    model = Requisito
    extra = 1
    fields = ('orden', 'descripcion', 'es_obligatorio', 'nota_aclaratoria')
    ordering = ('orden',)


@admin.register(Procedimiento)
class ProcedimientoAdmin(admin.ModelAdmin):
    list_display = (
        'codigo',
        'denominacion_corta',
        'tipo',
        'categoria',
        'unidad_responsable',
        'tasa_formateada',
        'plazo_dias_habiles',
        'modalidad',
        'canal_virtual',
        'silencio_administrativo',
        'total_requisitos',
        'activo',
    )
    list_filter = (
        'activo',
        'tipo',
        'modalidad',
        'canal_virtual',
        'portal_tramite',
        'es_gratuito',
        'silencio_administrativo',
        'categoria__grupo_portal',
        'unidad_responsable',
    )
    search_fields = (
        'codigo',
        'denominacion',
        'unidad_responsable__nombre',
        'categoria__nombre',
        'requisitos__descripcion',
    )
    autocomplete_fields = ('categoria', 'unidad_responsable')
    filter_horizontal = ('sedes_presentacion',)
    inlines = [RequisitoInline]
    readonly_fields = ('creado_en', 'actualizado_en')
    ordering = ('codigo',)
    list_per_page = 25

    fieldsets = (
        (
            'Identificación del Procedimiento',
            {
                'fields': (
                    'codigo',
                    'tipo',
                    'activo',
                    'categoria',
                    'unidad_responsable',
                    'denominacion',
                    'descripcion',
                )
            },
        ),
        (
            'Costos y Plazos Legales',
            {
                'fields': (
                    'es_gratuito',
                    'monto_principal',
                    'conceptos_pago',
                    'plazo_dias_habiles',
                    'silencio_administrativo',
                )
            },
        ),
        (
            'Canales y Sedes de Presentación',
            {
                'fields': (
                    'modalidad',
                    'canal_virtual',
                    'portal_tramite',
                    'sedes_presentacion',
                )
            },
        ),
        (
            'Referencia Normativa y Auditoría',
            {
                'fields': ('pagina_pdf', 'base_legal', 'creado_en', 'actualizado_en'),
                'classes': ('collapse',),
            },
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related('categoria', 'unidad_responsable')
            .annotate(_total_requisitos=Count('requisitos', distinct=True))
        )

    @admin.display(description='Denominación', ordering='denominacion')
    def denominacion_corta(self, obj):
        return obj.denominacion[:65] + ('...' if len(obj.denominacion) > 65 else '')

    @admin.display(description='Derecho de pago', ordering='monto_principal')
    def tasa_formateada(self, obj):
        if obj.es_gratuito:
            return 'Gratuito'
        return f'S/ {obj.monto_principal:.2f}'

    @admin.display(description='Requisitos', ordering='_total_requisitos')
    def total_requisitos(self, obj):
        return obj._total_requisitos


@admin.register(Requisito)
class RequisitoAdmin(admin.ModelAdmin):
    list_display = ('procedimiento', 'orden', 'descripcion_corta', 'es_obligatorio')
    list_filter = ('es_obligatorio', 'procedimiento__tipo')
    search_fields = ('procedimiento__codigo', 'procedimiento__denominacion', 'descripcion')
    autocomplete_fields = ('procedimiento',)
    ordering = ('procedimiento__codigo', 'orden')
    readonly_fields = ('creado_en', 'actualizado_en')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('procedimiento')

    @admin.display(description='Descripción')
    def descripcion_corta(self, obj):
        return obj.descripcion[:80] + ('...' if len(obj.descripcion) > 80 else '')
