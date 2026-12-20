"""Marca de agua para copias de documentos de identidad (DNI, NIE, pasaporte…).

Escribe «SOLO PARA: destinatario · FINALIDAD: … · fecha» sobre el documento y lo
aplana a imagen, para que la marca no se pueda quitar editando el PDF. Todo se hace
en memoria: no se guarda nada en el NAS.

Dos intensidades:
- «fuerte»: mosaico diagonal bien visible. Para enviar a personas (inmobiliaria, gestoría…).
- «suave»: mosaico muy tenue y espaciado. Para formularios que leen el documento de forma
  automática (OCR), que pueden rechazar una copia muy marcada.
En las dos, el texto completo va además en una franja AÑADIDA debajo del documento
(no tapa nada).

Las funciones de texto y validación no necesitan PyMuPDF ni Pillow (se prueban en
tests/test_basico.py); `genera` los importa al usarse.
"""
import io
import math
import re
import unicodedata
from datetime import date

EXT_IMAGEN = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
EXT_ADMITIDAS = EXT_IMAGEN | {".pdf"}
MAX_PAGINAS = 10          # una copia de DNI son 1-2 páginas
MAX_LADO_PX = 2400        # resolución de salida (lado mayor); de sobra para leer un DNI
DPI_PDF = 200
ANGULO = -30              # grados; negativo = texto subiendo hacia la derecha

INTENSIDADES = {
    #          tamaño (× ancho)  opacidad  separación entre filas (× tamaño)
    "fuerte": (0.022, 0.34, 3.2),
    "suave": (0.017, 0.11, 7.0),
}
ROJO = (0.72, 0.09, 0.09)


class ErrorMarca(Exception):
    pass


def _limpia(valor: str, campo: str, minimo: int, maximo: int) -> str:
    v = " ".join((valor or "").split())
    if not minimo <= len(v) <= maximo:
        raise ErrorMarca(f"«{campo}» debe tener entre {minimo} y {maximo} caracteres.")
    if any(unicodedata.category(c).startswith("C") for c in v):
        raise ErrorMarca(f"«{campo}» tiene caracteres no válidos.")
    try:
        v.encode("latin-1")   # la fuente integrada (Helvetica) cubre el alfabeto latino
    except UnicodeEncodeError:
        raise ErrorMarca(f"«{campo}»: usa solo letras del alfabeto latino (sin emojis ni símbolos).")
    return v


def fecha_es(valor: str) -> str:
    """'2026-12-20' (campo de fecha del navegador) o '20/12/2026' → '20/12/2026'."""
    v = (valor or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v) or None
    if m:
        a, me, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
        if not m:
            raise ErrorMarca("Fecha no válida.")
        d, me, a = map(int, m.groups())
    try:
        f = date(a, me, d)
    except ValueError:
        raise ErrorMarca("Fecha no válida.")
    return f.strftime("%d/%m/%Y")


def texto_marca(destinatario: str, finalidad: str, fecha: str) -> str:
    dest = _limpia(destinatario, "Destinatario", 2, 60)
    fin = _limpia(finalidad, "Finalidad", 2, 80)
    return f"SOLO PARA: {dest} · FINALIDAD: {fin} · {fecha_es(fecha)}"


def nombre_salida(original: str, ext: str) -> str:
    """Nombre de descarga solo con ASCII (va en una cabecera HTTP)."""
    base = unicodedata.normalize("NFKD", original.rsplit(".", 1)[0]).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_")[:60] or "documento"
    return f"{base}_marca.{ext}"


# ---------------------------------------------------------------------------
# Dibujo (PyMuPDF + Pillow)
# ---------------------------------------------------------------------------

def _paginas_como_imagen(datos: bytes, ext: str):
    """Devuelve [(pixmap RGB, ancho de página en puntos)] con el lado mayor ≤ MAX_LADO_PX."""
    import fitz
    from PIL import Image, ImageOps

    if ext in EXT_IMAGEN:
        try:
            with Image.open(io.BytesIO(datos)) as im:
                im = ImageOps.exif_transpose(im)        # fotos del móvil: orientación correcta
                im = im.convert("RGB")
                im.thumbnail((MAX_LADO_PX, MAX_LADO_PX))
                buf = io.BytesIO()
                im.save(buf, "PNG")                     # se vuelve a codificar: sin EXIF
        except Exception:
            raise ErrorMarca("No se puede leer la imagen.")
        pix = fitz.Pixmap(buf.getvalue())
        return [(pix, min(595.0, pix.width * 72 / 150))]

    try:
        doc = fitz.open(stream=datos, filetype="pdf")
    except Exception:
        raise ErrorMarca("No se puede leer el PDF.")
    with doc:
        if doc.needs_pass:
            raise ErrorMarca("El PDF está protegido con contraseña.")
        if doc.page_count > MAX_PAGINAS:
            raise ErrorMarca(f"Demasiadas páginas ({doc.page_count}); el máximo es {MAX_PAGINAS}.")
        salida = []
        for p in doc:
            zoom = min(DPI_PDF / 72, MAX_LADO_PX / max(p.rect.width, p.rect.height))
            salida.append((p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False), p.rect.width))
        return salida


def _marca_pagina(pix, texto: str, intensidad: str):
    """Dibuja la marca sobre una imagen y la devuelve aplanada (pixmap)."""
    import fitz

    tam_rel, opacidad, sep = INTENSIDADES[intensidad]
    w, h = pix.width, pix.height
    fuente = fitz.Font("helv")
    franja = max(26, round(w * 0.04))

    doc = fitz.open()
    pagina = doc.new_page(width=w, height=h + franja)          # 1 punto = 1 píxel
    pagina.insert_image(fitz.Rect(0, 0, w, h), pixmap=pix)

    # Mosaico diagonal: filas desplazadas al tresbolillo, giradas alrededor del centro
    fs = max(10.0, w * tam_rel)
    tramo = texto + "   ·   "
    largo = fuente.text_length(tramo, fontsize=fs)
    paso_y = fs * sep
    cx, cy = w / 2, h / 2
    radio = math.hypot(w, h) / 2 + largo
    tw = fitz.TextWriter(pagina.rect)
    fila = 0
    y = -radio
    while y <= radio:
        x = -radio - (fila % 2) * largo / 2
        while x <= radio:
            tw.append(fitz.Point(cx + x, cy + y), tramo, font=fuente, fontsize=fs)
            x += largo
        y += paso_y
        fila += 1
    tw.write_text(pagina, color=ROJO, opacity=opacidad,
                  morph=(fitz.Point(cx, cy), fitz.Matrix(ANGULO)))

    # Franja añadida debajo (tapa el mosaico que sobresale, no el documento)
    pagina.draw_rect(fitz.Rect(0, h, w, h + franja), color=None, fill=ROJO, width=0)
    linea = texto + " · Copia no válida para otro uso"
    fs_f = franja * 0.5
    ancho = fuente.text_length(linea, fontsize=fs_f)
    if ancho > w - franja * 0.6:
        fs_f *= (w - franja * 0.6) / ancho
    tf = fitz.TextWriter(pagina.rect)
    tf.append(fitz.Point(franja * 0.3, h + franja / 2 + fs_f * 0.35), linea, font=fuente, fontsize=fs_f)
    tf.write_text(pagina, color=(1, 1, 1))

    plano = pagina.get_pixmap(alpha=False)                     # aplanado: ya no hay texto ni capas
    doc.close()
    return plano


def genera(datos: bytes, ext: str, texto: str, intensidad: str = "fuerte",
           formato: str = "auto") -> tuple[bytes, str, str]:
    """Devuelve (contenido, tipo MIME, extensión). Nada se escribe en disco."""
    import fitz

    ext = ext.lower()
    if ext not in EXT_ADMITIDAS:
        raise ErrorMarca(f"Formato no admitido ({ext}). Usa PDF, JPG, PNG o TIFF.")
    if intensidad not in INTENSIDADES:
        raise ErrorMarca("Intensidad no válida.")
    if formato == "auto":
        formato = "jpg" if ext in EXT_IMAGEN else "pdf"
    if formato not in ("jpg", "pdf"):
        raise ErrorMarca("Formato de salida no válido.")

    paginas = _paginas_como_imagen(datos, ext)
    if formato == "jpg" and len(paginas) > 1:
        raise ErrorMarca(f"El documento tiene {len(paginas)} páginas: descárgalo como PDF.")

    planas = [(_marca_pagina(pix, texto, intensidad), ancho_pt) for pix, ancho_pt in paginas]
    if formato == "jpg":
        return planas[0][0].tobytes("jpg", jpg_quality=88), "image/jpeg", "jpg"

    salida = fitz.open()
    for pix, ancho_pt in planas:
        escala = ancho_pt / pix.width
        p = salida.new_page(width=ancho_pt, height=pix.height * escala)
        p.insert_image(p.rect, stream=pix.tobytes("jpg", jpg_quality=88))
    salida.set_metadata({})
    salida.del_xml_metadata()
    contenido = salida.tobytes(garbage=4, deflate=True, clean=True)
    salida.close()
    return contenido, "application/pdf", "pdf"
