"""OCR, extracción de texto y tachado de PDF (todo local)."""
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import fitz  # PyMuPDF

from . import jpeg
from .seudo import regex_valor

EXT_IMAGEN = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
EXT_ADMITIDAS = EXT_IMAGEN | {".pdf"}
MIN_CHARS_PAGINA = 20
OCR_TIMEOUT_S = 900
IMAGEN_MIN = 0.003        # menos del 0,3 % de la página es un icono, no una firma ni un sello
REDACT_IMG = getattr(fitz, "PDF_REDACT_IMAGE_PIXELS", 2)


class ErrorDocumento(Exception):
    pass


def _paginas_sin_texto(pdf: Path) -> int:
    with fitz.open(pdf) as doc:
        if doc.needs_pass:
            raise ErrorDocumento("El PDF está protegido con contraseña.")
        return sum(1 for p in doc if len(p.get_text("text").strip()) < MIN_CHARS_PAGINA)


def paginas_con_imagenes(pdf: Path) -> list[int]:
    """Páginas con texto propio que además llevan imágenes: esas páginas no pasan por OCR, así que una
    firma escaneada, un sello o un logotipo con nombre no se analizan ni se tachan."""
    salida = []
    with fitz.open(pdf) as doc:
        for n, p in enumerate(doc, 1):
            if len(p.get_text("text").strip()) < MIN_CHARS_PAGINA:
                continue
            total = abs(p.rect.width * p.rect.height) or 1
            for i in p.get_image_info():
                caja = fitz.Rect(i["bbox"]) & p.rect
                if not caja.is_empty and caja.width * caja.height / total >= IMAGEN_MIN:
                    salida.append(n)
                    break
    return salida


def _mata(p: subprocess.Popen) -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)       # también los Tesseract que haya lanzado
    except ProcessLookupError:
        pass
    p.wait()


def _ocr(entrada: Path, salida: Path, es_imagen: bool, total: int = 1,
         avance: Callable[[int, int], None] | None = None) -> None:
    cmd = [
        "ocrmypdf", "-l", "spa+cat+eng", "--skip-text", "--rotate-pages", "--deskew",
        "--output-type", "pdf", "--optimize", "0", "--jobs", "2", "--quiet",
        # PDF con firma digital (pólizas, documentos oficiales): anonimizar ya la invalida,
        # así que el OCR puede seguir en lugar de fallar con DigitalSignatureError
        "--invalidate-digital-signatures",
    ]
    if es_imagen:
        cmd += ["--image-dpi", "300"]
    cmd += [str(entrada), str(salida)]
    # Carpeta temporal propia: ocrmypdf deja en ella un archivo por página leída, y contándolos se sabe
    # por dónde va. Si algún día cambian de nombre, solo se pierde el detalle, no el OCR.
    with tempfile.TemporaryDirectory(prefix="ocr_") as tmp, open(Path(tmp) / "errores.txt", "w+", encoding="utf-8") as err:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err, env={**os.environ, "TMPDIR": tmp},
                             start_new_session=True)
        fin = time.monotonic() + OCR_TIMEOUT_S
        try:
            while p.poll() is None:
                if time.monotonic() > fin:
                    raise ErrorDocumento(f"El OCR ha pasado de {OCR_TIMEOUT_S // 60} minutos. Prueba con menos páginas.")
                if avance:
                    leidas = {f.name[:6] for f in Path(tmp).glob("ocrmypdf.io.*/[0-9]*_ocr_*") if f.stat().st_size}
                    avance(min(len(leidas), total), total)
                try:
                    p.wait(0.5)
                except subprocess.TimeoutExpired:
                    pass
        except BaseException:
            _mata(p)
            raise
        err.seek(0)
        detalle = err.read().strip()[-400:]
    if p.returncode == 8:
        raise ErrorDocumento("El PDF está cifrado.")
    if p.returncode != 0:
        raise ErrorDocumento(f"Fallo de OCR (código {p.returncode}): {detalle}")


def _aplana(pdf: Path) -> None:
    """Convierte formularios y anotaciones en contenido fijo para que su texto se analice."""
    with fitz.open(pdf) as doc:
        if hasattr(doc, "bake"):
            doc.bake(annots=True, widgets=True)
            doc.save(pdf.with_suffix(".tmp.pdf"), garbage=3, deflate=True)
    pdf.with_suffix(".tmp.pdf").replace(pdf)


def prepara(original: Path, trabajo: Path, avance: Callable[[int, int], None] | None = None) -> bool:
    """Deja en `trabajo` un PDF con capa de texto. Devuelve True si se hizo OCR.
    `avance(leídas, total)` se llama cada medio segundo mientras dura; si lanza, el OCR se corta."""
    ext = original.suffix.lower()
    if ext not in EXT_ADMITIDAS:
        raise ErrorDocumento(f"Formato no admitido: {ext}")
    if ext in EXT_IMAGEN:
        _ocr(original, trabajo, es_imagen=True, avance=avance)
        return True
    sin_texto = _paginas_sin_texto(original)
    if sin_texto == 0:
        shutil.copyfile(original, trabajo)
        _aplana(trabajo)
        return False
    _ocr(original, trabajo, es_imagen=False, total=sin_texto, avance=avance)
    _aplana(trabajo)
    return True


def extrae_paginas(pdf: Path) -> list[str]:
    with fitz.open(pdf) as doc:
        return [p.get_text("text") for p in doc]


def texto_con_paginas(paginas: list[str]) -> str:
    return "\n\n".join(f"--- Página {i} ---\n{t.strip()}" for i, t in enumerate(paginas, 1))


def tacha(entrada: Path, salida: Path, mapa: list[dict]) -> list[str]:
    """Tacha en negro cada aparición (con el marcador en blanco encima).

    Busca todas las variantes reales del valor (mayúsculas, saltos de línea)
    tal como aparecen en el texto de cada página. Devuelve avisos.
    """
    avisos: list[str] = []
    orden = sorted(mapa, key=lambda e: len(e["valor"]), reverse=True)
    with fitz.open(entrada) as doc:
        for n, pagina in enumerate(doc, 1):
            texto = pagina.get_text("text")
            hay = False
            usados: list = []
            for e in orden:
                variantes = {" ".join(m.group(0).split()) for m in regex_valor(e["valor"]).finditer(texto)}
                for v in variantes:
                    quads = pagina.search_for(v, quads=True)
                    if not quads:
                        avisos.append(f"Pág. {n}: no se pudo localizar «{v}» para tacharlo.")
                    for q in quads:
                        if any(r.contains(q.rect) for r in usados):
                            continue  # ya cubierto por un valor más largo
                        usados.append(q.rect)
                        pagina.add_redact_annot(
                            q, text=e["marcador"], fontname="helv", fontsize=6,
                            fill=(0, 0, 0), text_color=(1, 1, 1), cross_out=False,
                        )
                        hay = True
            for enlace in pagina.get_links():
                pagina.delete_link(enlace)
            if hay:
                pagina.apply_redactions(images=REDACT_IMG)

        doc.set_metadata({})
        doc.del_xml_metadata()
        for nombre in list(doc.embfile_names()):
            doc.embfile_del(nombre)
        _limpia_imagenes(doc)
        doc.save(salida, garbage=4, deflate=True, clean=True)
    return avisos


def _limpia_imagenes(doc) -> None:
    """Quita EXIF/XMP de las imágenes JPEG del PDF y el XMP propio de cada imagen."""
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                continue
            if doc.xref_get_key(xref, "Metadata")[0] != "null":
                doc.xref_set_key(xref, "Metadata", "null")
            filtro = doc.xref_get_key(xref, "Filter")[1]
            if filtro not in ("/DCTDecode", "[/DCTDecode]"):
                continue
            crudo = doc.xref_stream_raw(xref)
            limpio = jpeg.sin_metadatos(crudo)
            if limpio == crudo:
                continue
            parametros = doc.xref_get_key(xref, "DecodeParms")
            doc.update_stream(xref, limpio, compress=False)
            doc.xref_set_key(xref, "Filter", "/DCTDecode")
            if parametros[0] != "null":
                doc.xref_set_key(xref, "DecodeParms", parametros[1])
        except Exception:  # una imagen rara no debe impedir generar el PDF
            continue
