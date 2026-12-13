"""Quita los metadatos de un JPEG sin recomprimirlo (sin dependencias externas).

Las fotos del móvil llevan EXIF (ubicación GPS, modelo, fecha, autor) y a veces
XMP, IPTC o comentarios. img2pdf (lo usa el OCR) las mete tal cual dentro del PDF,
así que el PDF tachado las arrastraría aunque se borren los metadatos del PDF.

Se conservan solo los segmentos necesarios para ver bien la imagen:
APP0 (JFIF), APP2 con perfil de color ICC y APP14 (Adobe, colores CMYK).
"""

_CONSERVAR_APP = {0xE0, 0xEE}  # APP0 JFIF, APP14 Adobe


def sin_metadatos(datos: bytes) -> bytes:
    """Devuelve el JPEG sin EXIF/XMP/IPTC/comentarios. Si no es un JPEG válido, lo devuelve igual."""
    if len(datos) < 4 or datos[:2] != b"\xff\xd8":
        return datos
    salida = bytearray(b"\xff\xd8")
    i = 2
    n = len(datos)
    while i < n:
        if datos[i] != 0xFF:
            return datos  # estructura inesperada: no tocar
        while i < n and datos[i] == 0xFF:  # bytes de relleno
            i += 1
        if i >= n:
            return datos
        marca = datos[i]
        i += 1
        if marca == 0xDA:  # inicio de los datos de imagen: el resto se copia entero
            salida += b"\xff\xda" + datos[i:]
            return bytes(salida)
        if marca == 0xD9:  # fin de imagen
            salida += b"\xff\xd9"
            return bytes(salida)
        if 0xD0 <= marca <= 0xD7 or marca == 0x01:  # marcas sin longitud
            salida += bytes((0xFF, marca))
            continue
        if i + 2 > n:
            return datos
        largo = int.from_bytes(datos[i:i + 2], "big")
        if largo < 2 or i + largo > n:
            return datos
        segmento = datos[i:i + largo]
        i += largo
        es_app = 0xE0 <= marca <= 0xEF
        icc = marca == 0xE2 and segmento[2:14] == b"ICC_PROFILE\x00"
        if marca == 0xFE or (es_app and marca not in _CONSERVAR_APP and not icc):
            continue  # COM, EXIF, XMP, IPTC, etc.
        salida += bytes((0xFF, marca)) + segmento
    return datos
