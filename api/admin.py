from django.contrib import admin
from django.db.models import Count

from .business_days import calcular_plazo_subsanacion
from .models import (
    Categoria,
    DocumentoAdjunto,
    Expediente,
    Feriado,
    PerfilUsuario,
    Procedimiento,
    Requisito,
    Sede,
    TrazabilidadExpediente,
    UnidadResponsable,
)

admin.site.site_header = 'Portal TUPA UNSAAC — Administración'
admin.site.site_title = 'Admin TUPA UNSAAC'
admin.site.index_title = 'Gestión del Catálogo Normativo y Expedientes TUPA'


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


@admin.register(Feriado)
class FeriadoAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'descripcion', 'es_local_cusco')
    list_filter = ('es_local_cusco',)
    search_fields = ('descripcion',)
    date_hierarchy = 'fecha'
    ordering = ('fecha',)
    readonly_fields = ('creado_en', 'actualizado_en')


class DocumentoAdjuntoInline(admin.TabularInline):
    model = DocumentoAdjunto
    extra = 0
    fields = (
        'tipo_adjunto',
        'requisito',
        'archivo',
        'nombre_original',
        'folio_inicio',
        'folio_fin',
        'estado_calificacion',
        'observacion_evaluador',
        'version',
    )
    readonly_fields = ('version',)
    autocomplete_fields = ('requisito',)


class TrazabilidadExpedienteInline(admin.TabularInline):
    model = TrazabilidadExpediente
    extra = 0
    fields = ('etapa', 'estado_resultante', 'titulo', 'descripcion', 'usuario', 'creado_en')
    readonly_fields = ('creado_en',)
    ordering = ('creado_en', 'id')


@admin.register(Expediente)
class ExpedienteAdmin(admin.ModelAdmin):
    list_display = (
        'numero_expediente',
        'clave_seguridad',
        'procedimiento',
        'dni_administrado',
        'nombre_administrado',
        'canal_ingreso',
        'estado',
        'fecha_ingreso',
        'fecha_limite_legal',
        'total_folios',
        'unidad_actual',
    )
    list_filter = (
        'estado',
        'canal_ingreso',
        'voucher_verificado',
        'unidad_actual',
        'sede_recepcion',
    )
    search_fields = (
        'numero_expediente',
        'clave_seguridad',
        'dni_administrado',
        'nombre_administrado',
        'correo_administrado',
        'procedimiento__codigo',
        'procedimiento__denominacion',
    )
    autocomplete_fields = ('procedimiento', 'sede_recepcion', 'unidad_actual')
    inlines = [DocumentoAdjuntoInline, TrazabilidadExpedienteInline]
    readonly_fields = ('creado_en', 'actualizado_en')
    date_hierarchy = 'fecha_ingreso'
    ordering = ('-fecha_ingreso',)
    list_per_page = 25
    actions = ['marcar_como_observado_48h']

    fieldsets = (
        (
            'Identificación del Expediente',
            {
                'fields': (
                    'numero_expediente',
                    'clave_seguridad',
                    'procedimiento',
                    'solicitante',
                    'canal_ingreso',
                    'sede_recepcion',
                )
            },
        ),
        (
            'Datos del Administrado',
            {
                'fields': (
                    'dni_administrado',
                    'nombre_administrado',
                    'correo_administrado',
                    'telefono_administrado',
                    'carrera_destino',
                )
            },
        ),
        (
            'Pago y Comprobante TUPA',
            {
                'fields': (
                    'monto_pagado',
                    'numero_operacion_pago',
                    'fecha_pago',
                    'voucher_verificado',
                )
            },
        ),
        (
            'Estado Procesal y Plazos',
            {
                'fields': (
                    'estado',
                    'unidad_actual',
                    'asignado_a',
                    'total_folios',
                    'fecha_ingreso',
                    'fecha_limite_legal',
                    'fecha_limite_subsanacion',
                    'fecha_resolucion',
                )
            },
        ),
        (
            'Observaciones, Declaración Jurada y Dictamen',
            {
                'fields': (
                    'declaracion_jurada_aceptada',
                    'firma_simulada_en',
                    'observaciones_solicitante',
                    'aclaracion_ciudadano',
                    'dictamen_tecnico',
                    'creado_en',
                    'actualizado_en',
                ),
                'classes': ('collapse',),
            },
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related('procedimiento', 'unidad_actual', 'sede_recepcion', 'solicitante')
        )

    @admin.action(description='Marcar seleccionados como OBSERVADO (plazo 48h hábiles)')
    def marcar_como_observado_48h(self, request, queryset):
        plazo = calcular_plazo_subsanacion()
        actualizados = queryset.update(
            estado=Expediente.EstadoExpediente.OBSERVADO,
            fecha_limite_subsanacion=plazo,
        )
        self.message_user(
            request,
            f'{actualizados} expediente(s) marcados como OBSERVADO con plazo hasta {plazo:%d/%m/%Y %H:%M}.',
        )


@admin.register(DocumentoAdjunto)
class DocumentoAdjuntoAdmin(admin.ModelAdmin):
    list_display = (
        'expediente',
        'tipo_adjunto',
        'nombre_original',
        'rango_folios_col',
        'estado_calificacion',
        'version',
    )
    list_filter = ('tipo_adjunto', 'estado_calificacion')
    search_fields = (
        'expediente__numero_expediente',
        'nombre_original',
        'observacion_evaluador',
    )
    autocomplete_fields = ('expediente', 'requisito')
    readonly_fields = ('creado_en', 'actualizado_en')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('expediente', 'requisito')

    @admin.display(description='Folios')
    def rango_folios_col(self, obj):
        return obj.rango_folios or '—'


@admin.register(TrazabilidadExpediente)
class TrazabilidadExpedienteAdmin(admin.ModelAdmin):
    list_display = ('expediente', 'etapa', 'estado_resultante', 'titulo', 'usuario', 'creado_en')
    list_filter = ('etapa', 'estado_resultante')
    search_fields = ('expediente__numero_expediente', 'titulo', 'descripcion')
    autocomplete_fields = ('expediente',)
    readonly_fields = ('creado_en',)
    ordering = ('-creado_en',)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('expediente', 'usuario')


@admin.register(PerfilUsuario)
class PerfilUsuarioAdmin(admin.ModelAdmin):
    list_display = (
        'numero_documento',
        'tipo_documento',
        'nombre_completo_col',
        'email_col',
        'rol',
        'unidad_responsable',
        'telefono',
    )
    list_filter = ('rol', 'tipo_documento', 'unidad_responsable')
    search_fields = (
        'numero_documento',
        'user__username',
        'user__email',
        'user__first_name',
        'user__last_name',
        'telefono',
    )
    autocomplete_fields = ('unidad_responsable',)
    readonly_fields = ('creado_en', 'actualizado_en')
    ordering = ('rol', 'numero_documento')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'unidad_responsable')

    @admin.display(description='Nombre completo', ordering='user__last_name')
    def nombre_completo_col(self, obj):
        return obj.nombre_completo

    @admin.display(description='Correo', ordering='user__email')
    def email_col(self, obj):
        return obj.user.email
