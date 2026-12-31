import logging
import posixpath
import re
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from django.db import transaction
from django.http import FileResponse, Http404
from django.utils.cache import add_never_cache_headers
from rest_framework.exceptions import ValidationError

from .models import DocumentoAdjunto

logger = logging.getLogger(__name__)

FORMATOS_PDF = {'.pdf': ('application/pdf', b'%PDF-')}
FORMATOS_IMAGEN = {
    '.jpg': ('image/jpeg', b'\xff\xd8\xff'),
    '.jpeg': ('image/jpeg', b'\xff\xd8\xff'),
    '.png': ('image/png', b'\x89PNG\r\n\x1a\n'),
}


def _sin_tildes(texto):
    return ''.join(
        letra for letra in unicodedata.normalize('NFD', texto) if not unicodedata.combining(letra)
    )


def _limite_requisito(requisito):
    if requisito:
        texto = _sin_tildes(f'{requisito.descripcion} {requisito.nota_aclaratoria}')
        if re.search(r'\bsilabos?\b', texto, flags=re.IGNORECASE):
            return 25
    return 15


def _validar_formato(campo, archivo, *, permite_imagen, limite_mb, mime_generico=False):
    extension = Path(archivo.name).suffix.lower()
    formatos = FORMATOS_PDF | FORMATOS_IMAGEN if permite_imagen else FORMATOS_PDF
    formato = formatos.get(extension)
    if not formato or (
        archivo.content_type != formato[0]
        and not (mime_generico and archivo.content_type == 'application/octet-stream')
    ):
        permitido = 'PDF, JPG o PNG' if permite_imagen else 'PDF'
        raise ValidationError({campo: f'Adjunta un archivo {permitido}.'})

    if not archivo.size or archivo.size > limite_mb * 1024 * 1024:
        raise ValidationError({campo: f'El archivo debe contener datos y pesar como máximo {limite_mb} MB.'})

    firma = formato[1]
    if archivo.read(len(firma)) != firma:
        raise ValidationError({campo: 'El contenido del archivo no coincide con su formato.'})
    archivo.seek(0)
    return extension


def validar_archivo_solicitud(campo, archivo, requisito=None):
    es_voucher = requisito is None
    es_dni = requisito is not None and re.search(
        r'\b(?:dni|documento nacional de identidad)\b', _sin_tildes(requisito.descripcion), re.IGNORECASE,
    )
    extension = _validar_formato(
        campo, archivo, permite_imagen=es_voucher or es_dni,
        limite_mb=10 if es_voucher else _limite_requisito(requisito),
    )
    try:
        if extension == '.pdf':
            with PdfReader(archivo, strict=True) as lector:
                folios = 0 if lector.is_encrypted else len(lector.pages)
        else:
            formato = 'PNG' if extension == '.png' else 'JPEG'
            with Image.open(archivo, formats=(formato,)) as imagen:
                imagen.verify()
            with Image.open(archivo, formats=(formato,)) as imagen:
                imagen.load()
            folios = 1
    except (
        PyPdfError, OSError, ValueError, TypeError, KeyError, IndexError,
        OverflowError, RecursionError, SyntaxError, Image.DecompressionBombError,
    ) as exc:
        raise ValidationError({campo: 'El archivo está dañado o no se puede leer.'}) from exc
    finally:
        archivo.seek(0)

    if not folios:
        raise ValidationError({campo: 'Adjunta un PDF con al menos una página y sin contraseña.'})
    return extension, folios


def validar_archivo_subsanacion(campo, archivo, documento):
    es_voucher = documento.tipo_adjunto == DocumentoAdjunto.TipoAdjunto.VOUCHER
    return _validar_formato(
        campo, archivo, permite_imagen=es_voucher, mime_generico=True,
        limite_mb=10 if es_voucher else _limite_requisito(documento.requisito),
    )


@contextmanager
def guardar_adjuntos_atomicamente():
    archivos_guardados = []
    try:
        with transaction.atomic():
            yield archivos_guardados
    except Exception:
        # El almacenamiento de archivos no participa en la transacción SQL.
        for storage, nombre in archivos_guardados:
            try:
                storage.delete(nombre)
            except Exception:
                logger.exception('No se pudo retirar el adjunto %s tras revertir la transacción.', nombre)
        raise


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
