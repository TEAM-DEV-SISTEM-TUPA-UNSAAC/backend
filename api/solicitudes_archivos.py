import posixpath
import re
import unicodedata
from pathlib import Path

from django.http import FileResponse, Http404
from django.utils.cache import add_never_cache_headers
from rest_framework.exceptions import ValidationError

from .models import DocumentoAdjunto


def validar_archivo_subsanacion(campo, archivo, documento):
    extension = Path(archivo.name).suffix.lower()
    es_voucher = documento.tipo_adjunto == DocumentoAdjunto.TipoAdjunto.VOUCHER
    formatos = {'.pdf': ('application/pdf', b'%PDF-')}
    if es_voucher:
        formatos.update({
            '.jpg': ('image/jpeg', b'\xff\xd8\xff'),
            '.jpeg': ('image/jpeg', b'\xff\xd8\xff'),
            '.png': ('image/png', b'\x89PNG\r\n\x1a\n'),
        })

    formato = formatos.get(extension)
    if not formato or archivo.content_type not in (formato[0], 'application/octet-stream'):
        permitido = 'PDF, JPG o PNG' if es_voucher else 'PDF'
        raise ValidationError({campo: f'Adjunta un archivo {permitido}.'})

    limite_mb = 10 if es_voucher else 15
    if not es_voucher and documento.requisito:
        texto = f'{documento.requisito.descripcion} {documento.requisito.nota_aclaratoria}'
        texto = ''.join(
            letra for letra in unicodedata.normalize('NFD', texto) if not unicodedata.combining(letra)
        )
        if re.search(r'\bsilabos?\b', texto, flags=re.IGNORECASE):
            limite_mb = 25

    if not archivo.size or archivo.size > limite_mb * 1024 * 1024:
        raise ValidationError({campo: f'El archivo debe contener datos y pesar como máximo {limite_mb} MB.'})

    firma = formato[1]
    if archivo.read(len(firma)) != firma:
        raise ValidationError({campo: 'El contenido del archivo no coincide con su formato.'})
    archivo.seek(0)
    return extension


def respuesta_documento(documento):
    if not documento.archivo:
        raise Http404('Documento no disponible.')
    try:
        archivo = documento.archivo.open('rb')
    except FileNotFoundError as exc:
        raise Http404('Documento no disponible.') from exc

    respuesta = FileResponse(
        archivo,
        as_attachment=True,
        filename=documento.nombre_original or posixpath.basename(documento.archivo.name),
        content_type='application/octet-stream',
    )
    respuesta['X-Content-Type-Options'] = 'nosniff'
    add_never_cache_headers(respuesta)
    return respuesta
