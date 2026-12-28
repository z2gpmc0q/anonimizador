"""Copias del DNI (NIE, pasaporte…) para entregar a terceros: tapar datos y marca de agua.

1. `prepara`: convierte el documento (anverso y reverso, o un PDF) en imágenes y, con
   el OCR, propone las zonas que conviene tapar (número de soporte, también donde se
   repite en la zona de códigos; equipo de expedición; nombre de los padres; firma).
   Antes, la foto se puede recortar y enderezar (encuadre.py). El usuario lo ajusta en la web.
2. `genera`: tapa en negro las zonas elegidas, escribe «SOLO PARA: destinatario ·
   FINALIDAD: … · fecha» y lo aplana a imagen, para que ni lo tapado ni la marca se
   puedan quitar editando el archivo.

Dos intensidades de marca:
- «fuerte»: mosaico diagonal bien visible. Para enviar a personas (inmobiliaria, gestoría…).
- «suave»: mosaico muy tenue y espaciado. Para formularios que leen el documento de forma
  automática (OCR), que pueden rechazar una copia muy marcada.
En las dos, el texto completo (con la referencia del registro) va además en una franja
AÑADIDA debajo del documento (no tapa nada).

Todo se hace en memoria (y en /tmp, que es RAM, para el OCR): no se guarda el documento.
Las funciones de texto, validación y propuesta de zonas no necesitan PyMuPDF, Pillow ni
Tesseract (se prueban en tests/test_basico.py); el resto los importa al usarse.
"""
import base64
import io
import json
import math
import re
import secrets
import subprocess
import tempfile
import unicodedata
import time
from datetime import date
from pathlib import Path

from . import encuadre

EXT_IMAGEN = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
EXT_ADMITIDAS = EXT_IMAGEN | {".pdf"}
MAX_PAGINAS = 10          # una copia de DNI son 1-2 páginas
MAX_PAGINAS_JPG = 2       # en JPG se apilan las caras una debajo de otra
MAX_ZONAS = 40
MAX_LADO_PX = 2400        # resolución de salida (lado mayor); de sobra para leer un DNI
LADO_PREVIA_PX = 1200     # vista previa que se manda al navegador para ajustar las zonas
DPI_PDF = 200
LADO_RECORTE_PX = 4000    # resolución de trabajo del PDF antes de recortarlo
OCR_MAX_S = 20.0          # tope de la búsqueda de cada cara: si no acaba, se avisa y se tapa a mano
ANGULO = -30              # grados; negativo = texto subiendo hacia la derecha

INTENSIDADES = {
    #          tamaño (× ancho)  opacidad  separación entre filas (× tamaño)
    "fuerte": (0.022, 0.34, 3.2),
    "suave": (0.017, 0.11, 7.0),
}
ROJO = (0.72, 0.09, 0.09)

# Qué zonas tapa cada modo (criterio de la AEPD: soporte y equipo de expedición; además,
# lo que casi ningún trámite necesita: firma y nombre de los padres)
TIPOS_ZONA = {
    "soporte": "Nº de soporte",
    "equipo": "Equipo de expedición",
    "firma": "Firma",
    "padres": "Nombre de los padres",
    "foto": "Foto",
    "domicilio": "Domicilio",
    "oficina": "Oficina expedidora",
    "personal": "Número personal",
    "numero": "Número de pasaporte",
    "manual": "Zona añadida",
}
MODOS = {
    "minimo": {"soporte", "equipo"},
    "recomendado": {"soporte", "equipo", "firma", "padres"},
    "manual": set(),
}
# Pasaporte: la AEPD no tiene un criterio propio. Se aplica la misma idea que en el DNI a los datos que
# lleva la página (RD 896/2003, art. 10): sin padres ni domicilio, y con oficina expedidora y nº personal (el DNI)
MODOS_PASAPORTE = {
    "minimo": {"oficina"},
    "recomendado": {"oficina", "firma", "personal"},
    "manual": set(),
}
DOCUMENTOS = {"dni": MODOS, "pasaporte": MODOS_PASAPORTE}
ALFABETO_REF = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # sin 0/O ni 1/I: se dicta sin dudas


class ErrorMarca(Exception):
    pass


# ---------------------------------------------------------------------------
# Texto de la marca y validación
# ---------------------------------------------------------------------------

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


def limpia_campo(valor: str, campo: str, minimo: int, maximo: int) -> str:
    return _limpia(valor, campo, minimo, maximo)


def fecha_iso(valor: str) -> date:
    """'2026-12-20' (campo de fecha del navegador) o '20/12/2026' → date."""
    v = (valor or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        a, me, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
        if not m:
            raise ErrorMarca("Fecha no válida.")
        d, me, a = map(int, m.groups())
    try:
        return date(a, me, d)
    except ValueError:
        raise ErrorMarca("Fecha no válida.")


def fecha_es(valor: str) -> str:
    return fecha_iso(valor).strftime("%d/%m/%Y")


def campo_opcional(valor: str, campo: str, maximo: int) -> str:
    v = " ".join((valor or "").split())
    return _limpia(v, campo, 0, maximo) if v else ""


def texto_marca(destinatario: str, finalidad: str, fecha: str) -> str:
    dest = _limpia(destinatario, "Destinatario", 2, 60)
    fin = _limpia(finalidad, "Finalidad", 2, 80)
    return f"SOLO PARA: {dest} · FINALIDAD: {fin} · {fecha_es(fecha)}"


def nueva_ref() -> str:
    return "".join(secrets.choice(ALFABETO_REF) for _ in range(6))


def nombre_salida(original: str, ext: str) -> str:
    """Nombre de descarga solo con ASCII (va en una cabecera HTTP)."""
    base = unicodedata.normalize("NFKD", original.rsplit(".", 1)[0]).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_")[:60] or "documento"
    return f"{base}_marca.{ext}"


def valida_zonas(texto_json: str, paginas: int) -> list[dict]:
    """Zonas que llegan de la web: [{pagina, x, y, w, h, tipo}] en fracciones (0-1) de la página."""
    if not (texto_json or "").strip():
        return []
    try:
        zonas = json.loads(texto_json)
    except ValueError:
        raise ErrorMarca("Zonas no válidas.")
    if not isinstance(zonas, list) or len(zonas) > MAX_ZONAS:
        raise ErrorMarca("Zonas no válidas.")
    salida = []
    for z in zonas:
        try:
            p = int(z["pagina"])
            x, y, w, h = (float(z[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            raise ErrorMarca("Zonas no válidas.")
        if not 0 <= p < paginas or not all(math.isfinite(v) for v in (x, y, w, h)):
            raise ErrorMarca("Zonas no válidas.")
        x0, y0 = max(0.0, min(1.0, x)), max(0.0, min(1.0, y))
        x1, y1 = max(0.0, min(1.0, x + w)), max(0.0, min(1.0, y + h))
        if x1 - x0 < 0.003 or y1 - y0 < 0.003:
            continue
        tipo = z.get("tipo") if z.get("tipo") in TIPOS_ZONA else "manual"
        salida.append({"pagina": p, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "tipo": tipo})
    return salida


# ---------------------------------------------------------------------------
# Propuesta de zonas a partir del OCR (lógica pura: palabras con su caja en píxeles)
# ---------------------------------------------------------------------------

RE_SOPORTE = re.compile(r"[A-Z]{3}\d{6}")
RE_EQUIPO = re.compile(r"\d{5}[A-Z0-9]{1,5}")
RE_MRZ = re.compile(r"^[I1l][DO0][E£][S5$][P]")   # «IDESP», tolerando fallos típicos del OCR


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9/<]", "", t)


def lee_tsv(tsv: str) -> list[dict]:
    """Palabras de la salida TSV de Tesseract: {texto, x, y, w, h, linea}."""
    palabras = []
    for fila in tsv.splitlines()[1:]:
        c = fila.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        palabras.append({"texto": c[11].strip(), "x": int(c[6]), "y": int(c[7]), "w": int(c[8]), "h": int(c[9]),
                         "linea": (int(c[2]), int(c[3]), int(c[4]))})
    return palabras


def _caja(ps: list[dict]) -> tuple[float, float, float, float]:
    x0 = min(p["x"] for p in ps)
    y0 = min(p["y"] for p in ps)
    x1 = max(p["x"] + p["w"] for p in ps)
    y1 = max(p["y"] + p["h"] for p in ps)
    return x0, y0, x1, y1


def _trozo(p: dict, desde: int, hasta: int, largo: int) -> dict:
    """Parte de una palabra (caracteres desde-hasta), repartiendo su ancho por igual."""
    ancho = p["w"] / max(1, largo)
    return {**p, "x": round(p["x"] + desde * ancho), "w": max(1, round((hasta - desde) * ancho))}


ETIQUETAS = ("LUGAR", "LLOC", "HIJO", "HIJA", "FILL", "EQUIP", "SOPORT", "NOMBRE", "APELLID", "NACIMIENTO", "NAIXEMENT", "SEXO",
             "NACIONALIDAD", "AUTORID", "AUTHORI", "CADUCIDAD", "EXPEDICION", "PERSONAL", "PASAPORT", "VALIDEZ", "EMISION", "FIRMA", "DNI", "FECHA", "PROVINCIA", "IDESP")


def _es_etiqueta(texto: str) -> bool:
    return _norm(texto).startswith(ETIQUETAS)


def _bloque_debajo(palabras: list[dict], etiqueta: dict, max_lineas: int = 3) -> list[dict]:
    """Hasta `max_lineas` líneas bajo la etiqueta (y en su columna), hasta la etiqueta siguiente."""
    h = etiqueta["h"]
    lineas: list[list[dict]] = []
    for p in sorted(palabras, key=lambda p: p["y"] + p["h"] / 2):
        if p["y"] < etiqueta["y"] + 0.8 * h or p["x"] + p["w"] < etiqueta["x"] - h:
            continue
        if lineas and p["y"] + p["h"] / 2 - max(q["y"] + q["h"] / 2 for q in lineas[-1]) < 0.6 * p["h"]:
            lineas[-1].append(p)
        else:
            lineas.append([p])
    bloque, fondo = [], etiqueta["y"] + h
    for linea in lineas:
        linea.sort(key=lambda p: p["x"])
        # Solo palabras seguidas desde la columna de la etiqueta (sin saltar a la columna de al lado)
        seguidas = []
        for p in linea:
            if not seguidas and p["x"] > etiqueta["x"] + etiqueta["w"] + 3 * h:
                break
            if seguidas and p["x"] - (seguidas[-1]["x"] + seguidas[-1]["w"]) > 3 * max(h, p["h"]):
                break
            seguidas.append(p)
        if not seguidas:
            continue
        if _es_etiqueta(seguidas[0]["texto"]) or min(p["y"] for p in seguidas) - fondo > 3 * h:
            break
        bloque += seguidas
        fondo = max(p["y"] + p["h"] for p in seguidas)
        max_lineas -= 1
        if not max_lineas:
            break
    return bloque


# Palabras que acompañan a una etiqueta (también en catalán, gallego, euskera e inglés): no son el valor
ACOMPANAN = {"", "/", "DE", "A", "/A", "O", "DEL", "DELA", "FILLA", "FILL", "FILL/A", "FILLO/A", "HIJO/A", "HIJA", "SEME",
             "ALABA", "NUM", "SUPPORT", "SOPORT", "SOPORTE", "EQUIP", "EQUIPO", "EXPEDICION"}


def _valor(palabras: list[dict], etiqueta: dict, vale=None) -> list[dict]:
    """El dato de una etiqueta: a su derecha o, si ahí solo sigue el rótulo, en la línea de debajo."""
    derecha = [p for p in palabras if p["linea"] == etiqueta["linea"] and p is not etiqueta
               and p["x"] > etiqueta["x"] + etiqueta["w"] / 2]
    derecha = [p for p in derecha if _norm(p["texto"]) not in ACOMPANAN and not _es_etiqueta(p["texto"])]
    debajo = _bloque_debajo(palabras, etiqueta, 1)
    if vale:
        for grupo in (derecha, debajo):
            validos = [p for p in grupo if vale(_norm(p["texto"]))]
            if validos:
                return validos
    return derecha or debajo


def lectura(palabras: list[dict]) -> int:
    """Cuántas etiquetas propias de un documento de identidad se leen (0 = cara mal orientada o ilegible)."""
    vistas = {e for p in palabras for e in (*ETIQUETAS, "DOMICILI", "ESPANA", "IDENTIDAD", "PASSPORT") if e in _norm(p["texto"])}
    return len(vistas) + 2 * any(RE_MRZ.match(_norm(p["texto"])) or RE_MRZ_PAS.match(_norm(p["texto"])) for p in palabras)


# ----- Pasaporte (página de datos, dos líneas de códigos de 44 caracteres: OACI 9303, formato TD3) -----

RE_MRZ_PAS = re.compile(r"^P[<A-Z][A-Z]{3}.*<")
RE_NUM_PAS = re.compile(r"^[A-Z]{2,3}\d{6}$")
LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"


def tipo_documento(palabras: list[dict]) -> str:
    """'pasaporte', 'dni' o '' según lo que se lee."""
    ts = [_norm(p["texto"]) for p in palabras]
    if any(RE_MRZ_PAS.match(t) or t.startswith(("PASAPORT", "PASSPORT")) for t in ts):
        return "pasaporte"
    return "dni" if any(RE_MRZ.match(t) or t in {"DNI", "IDENTIDAD", "IDENTITAT"} for t in ts) else ""


def _filas(palabras: list[dict]) -> list[list[dict]]:
    """Palabras agrupadas por altura (el OCR disperso parte una misma línea en varios bloques)."""
    filas: list[list[dict]] = []
    for p in sorted(palabras, key=lambda p: p["y"] + p["h"] / 2):
        c = p["y"] + p["h"] / 2
        if filas and abs(c - sum(q["y"] + q["h"] / 2 for q in filas[-1]) / len(filas[-1])) < 0.5 * p["h"]:
            filas[-1].append(p)
        else:
            filas.append([p])
    return [sorted(f, key=lambda p: p["x"]) for f in filas]


def _codigos_pasaporte(palabras: list[dict], ancho: int, alto: int):
    """Segunda línea de códigos: (x0, x1, y0, y1) del texto completo, o None si no se lee bien."""
    lineas = []
    for f in _filas([p for p in palabras if p["y"] > 0.55 * alto and len(_norm(p["texto"])) >= 4]):
        x0, y0, x1, y1 = _caja(f)
        t = "".join(_norm(p["texto"]) for p in f)
        if x1 - x0 > 0.6 * ancho and len(t) >= 24:
            lineas.append((y0, y1, x0, x1, t))
    # La primera empieza por «P»; la segunda está justo debajo y es sobre todo cifras
    for n, (y0, y1, x0, x1, t) in enumerate(lineas):
        if sum(c.isdigit() for c in t[:30]) < 12 or t.startswith("P<"):
            continue
        # Las dos líneas empiezan y acaban a la vez: si a una le falta un extremo, lo da la otra
        if n and y0 - lineas[n - 1][1] < 3 * (y1 - y0):
            x0, x1 = min(x0, lineas[n - 1][2]), max(x1, lineas[n - 1][3])
        if (x1 - x0) / 44 > 0.3 * (y1 - y0) and x1 - x0 > 0.78 * ancho:
            return x0, x1, y0, y1
    return None


def _es_dni(t: str) -> bool:
    return bool(re.fullmatch(r"\d{8}[A-Z]", t)) and LETRAS_DNI[int(t[:8]) % 23] == t[8]


def propone_pasaporte(palabras: list[dict], ancho: int, alto: int) -> tuple[list[dict], list[str]]:
    """Zonas de la página de datos de un pasaporte y avisos de lo que conviene mirar a mano."""
    zonas: list[tuple[str, tuple]] = []
    mrz = _codigos_pasaporte(palabras, ancho, alto)
    techo = mrz[2] - 1.5 * (mrz[3] - mrz[2]) if mrz else 0.82 * alto    # por encima, los datos impresos
    arriba = [p for p in palabras if p["y"] + p["h"] / 2 < techo]
    for fila in _filas(arriba):
        for i, p in enumerate(fila):
            t = _norm(p["texto"])
            sig = fila[i + 1] if i + 1 < len(fila) else None
            if any(_es_dni(t[k:k + 9]) for k in range(max(0, len(t) - 8))):
                zonas.append(("personal", _caja([p])))
            elif sig and _es_dni(t + _norm(sig["texto"])[:1]) and sig["x"] - p["x"] - p["w"] < 2 * p["h"]:
                zonas.append(("personal", _caja([p, sig])))
            elif RE_NUM_PAS.match(t):
                zonas.append(("numero", _caja([p])))
    for p in arriba:
        t = _norm(p["texto"])
        if t.startswith("PERSONAL") and not any(z[0] == "personal" for z in zonas):
            valor = _valor(arriba, p, lambda t: sum(c.isdigit() for c in t) >= 6)
            if valor and any(c.isdigit() for q in valor for c in q["texto"]):
                zonas.append(("personal", _caja(valor[:2])))
        elif t.startswith(("AUTORID", "AUTHORI", "OFICINA")):
            valor = _valor(arriba, p, lambda t: RE_EQUIPO.fullmatch(t))
            if valor:
                zonas.append(("oficina", _caja(valor[:3])))
        elif t in {"FIRMA", "SIGNATURA", "SIGNATURE"}:
            x0, y0, x1, y1 = _caja([p])
            hl = y1 - y0
            zonas.append(("firma", (x0, y0, min(ancho, x0 + max(8 * (x1 - x0), 12 * hl)), min(techo, y1 + 5.5 * hl))))
    avisos = []
    if mrz:
        x0, x1, y0, y1 = mrz
        paso = (x1 - x0) / 44
        # Por posición y no por el texto: el OCR se come a menudo los «<» y desplaza el resto
        zonas.append(("numero", (x0, y0, x0 + 10 * paso, y1)))
        zonas.append(("personal", (x0 + 27.8 * paso, y0, x0 + 43 * paso, y1)))
    else:
        avisos.append("No he podido leer las líneas de códigos de abajo, donde se repite el número personal: "
                      "tápalo ahí a mano si lo ves.")
    if not any(t == "personal" and z[1] < techo for t, z in zonas):
        avisos.append("No he encontrado el número personal en los datos impresos: compruébalo.")
    return _une(zonas, ancho, alto), avisos


def propone_zonas(palabras: list[dict], ancho: int, alto: int) -> list[dict]:
    """Zonas a tapar (en píxeles) a partir de las palabras del OCR de una página."""
    zonas: list[tuple[str, tuple]] = []
    soportes: set[str] = set()

    for p in palabras:
        t = _norm(p["texto"])
        # Número de soporte: 3 letras + 6 cifras (DNI 3.0 y 4.0), con o sin etiqueta
        for m in RE_SOPORTE.finditer(t):
            if not RE_MRZ.match(t):
                soportes.add(m.group(0))
                zonas.append(("soporte", _caja([_trozo(p, m.start(), m.end(), len(t))])))
        # Zona de códigos: «IDESP» + soporte (9) + dígito de control → caracteres 5-15
        if RE_MRZ.match(t) and len(t) >= 15:
            zonas.append(("soporte", _caja([_trozo(p, 5, 15, len(t))])))

    for p in palabras:
        t = _norm(p["texto"])
        # El soporte que ya se conoce, repetido en otra palabra (zona de códigos mal leída)
        for s in soportes:
            i = t.find(s)
            if i >= 0 and RE_MRZ.match(t):
                zonas.append(("soporte", _caja([_trozo(p, i, i + len(s) + 1, len(t))])))
        if "SOPORT" in t:
            resto = _valor(palabras, p, lambda t: RE_SOPORTE.search(t))
            if resto:
                zonas.append(("soporte", _caja(resto)))
        elif t.startswith("EQUIP"):
            valor = _valor(palabras, p, lambda t: RE_EQUIPO.fullmatch(t))
            if valor:
                zonas.append(("equipo", _caja(valor[:2])))
        elif t.startswith(("HIJO", "HIJA", "FILL")):
            resto = _valor(palabras, p)
            if resto:
                zonas.append(("padres", _caja(resto)))
        elif t.startswith("DOMICILI"):
            bloque = _bloque_debajo(palabras, p)
            if bloque:
                zonas.append(("domicilio", _caja(bloque)))
        elif t in {"FIRMA", "SIGNATURA", "SIGNATURE"}:
            # La firma no es texto: se propone un recuadro junto a la etiqueta; el usuario lo ajusta
            x0, y0, x1, y1 = _caja([p])
            hl = y1 - y0
            zonas.append(("firma", (x0, y0, min(ancho, x0 + max(8 * (x1 - x0), 12 * hl)), min(alto, y1 + 5.5 * hl))))
        for m in RE_EQUIPO.finditer(t):
            if t.startswith("EQUIP") or RE_MRZ.match(t) or RE_SOPORTE.fullmatch(t):
                continue
            # Valor del equipo suelto, sin etiqueta leída: solo si hay una etiqueta EQUIPO cerca
            if any(_norm(q["texto"]).startswith("EQUIP") and abs(q["y"] - p["y"]) < 3 * p["h"] for q in palabras):
                zonas.append(("equipo", _caja([_trozo(p, m.start(), m.end(), len(t))])))

    return _une(zonas, ancho, alto)


def _une(zonas: list[tuple[str, tuple]], ancho: int, alto: int) -> list[dict]:
    """Margen alrededor; las cajas del mismo tipo que se solapan se unen en una. En fracciones de la página."""
    cajas: list[list] = []
    for tipo, (x0, y0, x1, y1) in zonas:
        m = max(3.0, 0.18 * (y1 - y0))
        c = [tipo, max(0, x0 - m), max(0, y0 - m), min(ancho, x1 + m), min(alto, y1 + m)]
        for o in cajas:
            if o[0] == tipo and _solapan(o[1:], c[1:]):
                o[1:] = [min(o[1], c[1]), min(o[2], c[2]), max(o[3], c[3]), max(o[4], c[4])]
                break
        else:
            cajas.append(c)
    return [{"tipo": t, "x": x0 / ancho, "y": y0 / alto, "w": (x1 - x0) / ancho, "h": (y1 - y0) / alto}
            for t, x0, y0, x1, y1 in cajas]


def _solapan(a, b) -> bool:
    """True si la intersección cubre al menos la mitad de la caja más pequeña."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    menor = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return menor > 0 and ix * iy >= 0.5 * menor


# ---------------------------------------------------------------------------
# Imágenes (PyMuPDF + Pillow + Tesseract)
# ---------------------------------------------------------------------------

def valida_giros(texto_json: str) -> list[int]:
    """Giro de cada página en grados, en el sentido de las agujas del reloj: 0, 90, 180 o 270."""
    if not (texto_json or "").strip():
        return []
    try:
        giros = json.loads(texto_json)
    except ValueError:
        raise ErrorMarca("Giros no válidos.")
    if not isinstance(giros, list) or len(giros) > MAX_PAGINAS or any(g not in (0, 90, 180, 270) for g in giros):
        raise ErrorMarca("Giros no válidos.")
    return [int(g) for g in giros]


def valida_documento(documento: str) -> str:
    if documento not in DOCUMENTOS:
        raise ErrorMarca("Tipo de documento no válido.")
    return documento


def valida_esquinas(texto_json: str) -> list:
    try:
        return encuadre.valida_esquinas(texto_json, MAX_PAGINAS)
    except encuadre.ErrorEncuadre as e:
        raise ErrorMarca(str(e))


def _imagenes(archivos: list[tuple[bytes, str]], pagina: int | None = None, para_recortar=lambda i: False):
    """[(datos, extensión)] → [(imagen RGB, ancho en puntos o None)], sin recortar, girar ni reducir."""
    import fitz
    from PIL import Image, ImageOps

    if not archivos:
        raise ErrorMarca("Falta el documento.")
    for _, ext in archivos:
        if ext not in EXT_ADMITIDAS:
            raise ErrorMarca(f"Formato no admitido ({ext}). Usa PDF, JPG, PNG o TIFF.")
    if any(ext == ".pdf" for _, ext in archivos) and len(archivos) > 1:
        raise ErrorMarca("Con un PDF, sube solo ese archivo (con las dos caras dentro).")

    paginas = []
    for datos, ext in archivos:
        if ext in EXT_IMAGEN:
            try:
                with Image.open(io.BytesIO(datos)) as im:
                    im = ImageOps.exif_transpose(im)        # fotos del móvil: orientación correcta
                    paginas.append((im.convert("RGB"), None))
            except Exception:
                raise ErrorMarca("No se puede leer la imagen.")
            continue
        try:
            doc = fitz.open(stream=datos, filetype="pdf")
        except Exception:
            raise ErrorMarca("No se puede leer el PDF.")
        with doc:
            if doc.needs_pass:
                raise ErrorMarca("El PDF está protegido con contraseña.")
            if doc.page_count > MAX_PAGINAS:
                raise ErrorMarca(f"Demasiadas páginas ({doc.page_count}); el máximo es {MAX_PAGINAS}.")
            for n, p in enumerate(doc):
                if pagina is not None and n != pagina:
                    continue
                mayor = max(p.rect.width, p.rect.height)
                zoom = (min(2.5 * DPI_PDF / 72, LADO_RECORTE_PX / mayor) if para_recortar(len(paginas))
                        else min(DPI_PDF / 72, MAX_LADO_PX / mayor))
                pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                paginas.append((Image.frombytes("RGB", (pix.width, pix.height), pix.samples), p.rect.width))
    if pagina is not None and not paginas:
        raise ErrorMarca("Esa página no existe.")
    return paginas


def carga(archivos: list[tuple[bytes, str]], giros: list[int] | None = None, esquinas: list | None = None,
          pagina: int | None = None, documento: str = "dni"):
    """[(datos, extensión)] → [(pixmap RGB, ancho de página en puntos)], lado mayor ≤ MAX_LADO_PX.

    Admite una o varias imágenes (anverso, reverso) o un único PDF. A cada página i se le aplica
    primero el recorte `esquinas[i]` (cuatro puntas en fracciones de la imagen original, o None) y
    después `giros[i]` (0, 90, 180 o 270 grados en el sentido de las agujas del reloj).
    Con `pagina` se carga solo esa página del PDF (y las listas llevan un único elemento).
    """
    import fitz

    giros, esquinas = giros or [], esquinas or []
    recorte = lambda i: esquinas[i] if i < len(esquinas) else None  # noqa: E731
    salida = []
    for i, (im, ancho_pt) in enumerate(_imagenes(archivos, pagina, lambda i: bool(recorte(i)))):
        g = giros[i] if i < len(giros) else 0
        if recorte(i):
            im, ancho_pt = encuadre.endereza(im, recorte(i), MAX_LADO_PX, documento), None
        ancho, alto = im.size
        if g:
            im = im.rotate(-g, expand=True)
        im.thumbnail((MAX_LADO_PX, MAX_LADO_PX))
        if ancho_pt is None:
            ancho_pt = min(595.0, im.width * 72 / 150)
        elif g in (90, 270):
            ancho_pt = ancho_pt * alto / ancho
        # Solo los píxeles: sin EXIF ni metadatos
        salida.append((fitz.Pixmap(fitz.csRGB, im.width, im.height, im.tobytes(), False), ancho_pt))
    return salida


def _ocr(pix, limite: float) -> list[dict]:
    """Palabras con su posición (Tesseract, modo texto disperso: va bien en tarjetas)."""
    if limite < 0.5:
        raise subprocess.TimeoutExpired("tesseract", limite)
    with tempfile.TemporaryDirectory(prefix="marca_") as d:
        ruta = Path(d) / "p.png"
        pix.save(str(ruta))
        r = subprocess.run(["tesseract", str(ruta), "stdout", "-l", "spa+eng", "--psm", "11", "tsv"],
                           capture_output=True, text=True, timeout=limite)
    if r.returncode != 0:
        return []
    return lee_tsv(r.stdout)


def _a_pillow(pix):
    from PIL import Image

    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _gira(pix, g: int):
    import fitz

    im = _a_pillow(pix).rotate(-g, expand=True)
    return fitz.Pixmap(fitz.csRGB, im.width, im.height, im.tobytes(), False)


def busca_zonas(pix, auto_giro: bool = False, documento: str = "dni", max_s: float = OCR_MAX_S) -> dict:
    """Zonas propuestas para una cara: {zonas, giro_extra, agotado, leido, avisos}.

    Si no se reconoce ninguna etiqueta y `auto_giro`, prueba las otras orientaciones: `giro_extra` es
    lo que hay que girar además (las zonas ya vienen en esa orientación). Nunca pasa de `max_s`.
    """
    fin = time.monotonic() + max_s
    mejor = (0, [], pix, -1)
    agotado = False
    # Una tarjeta es apaisada: si la cara está de pie, primero de lado; si no, del revés
    otras = [90, 270, 180] if pix.height > pix.width else [180, 90, 270]
    for g in [0] + (otras if auto_giro else []):
        try:
            cara = _gira(pix, g) if g else pix
            palabras = _ocr(cara, fin - time.monotonic())
        except subprocess.TimeoutExpired:
            agotado = mejor[3] < 1
            break
        n = lectura(palabras)
        if n > mejor[3]:
            mejor = (g, palabras, cara, n)
        if n >= 2:
            break
    g, palabras, cara, n = mejor
    if n < 1:
        g, cara = 0, pix      # no se ha leído nada en ninguna orientación: se deja como estaba
    zonas, avisos = [], []
    if documento == "pasaporte" and n >= 1:
        zonas, avisos = propone_pasaporte(palabras, cara.width, cara.height)
        if cara.height > cara.width:
            avisos.insert(0, "DOS_PAGINAS")      # el pasaporte abierto entero: sobra la página de arriba
    elif documento == "dni" and palabras:
        zonas = propone_zonas(palabras, cara.width, cara.height)
    foto = encuadre.busca_foto(_a_pillow(cara))
    if foto:
        zonas.append(dict(zip(("tipo", "x", "y", "w", "h"), ("foto", *foto))))
    return {"zonas": zonas, "giro_extra": g, "agotado": agotado, "leido": tipo_documento(palabras), "avisos": avisos}


def _previa(pix) -> str:
    import fitz

    escala = min(1.0, LADO_PREVIA_PX / max(pix.width, pix.height))
    previa = fitz.Pixmap(pix, round(pix.width * escala), round(pix.height * escala), None) if escala < 1 else pix
    return "data:image/jpeg;base64," + base64.b64encode(previa.tobytes("jpg", jpg_quality=82)).decode()


def prepara(archivos: list[tuple[bytes, str]], giros: list[int] | None = None, ocr: bool = True,
            esquinas: list | None = None, pagina: int | None = None, detectar: bool = False,
            auto_giro: bool = False, documento: str = "dni") -> list[dict]:
    """Vista previa de cada página y, según se pida, su contorno (`detectar`, en la imagen sin recortar
    ni girar) y las zonas propuestas para tapar (`ocr`). Todo se ajusta después en la web."""
    salida = []
    for pix, _ in carga(archivos, giros, esquinas, pagina, documento):
        p = {"imagen": _previa(pix), "ancho": pix.width, "alto": pix.height, "zonas": [], "giro_extra": 0,
             "agotado": False, "leido": "", "avisos": []}
        if detectar:
            p["esquinas"] = encuadre.busca_contorno(_a_pillow(pix), documento)
        if ocr:
            p.update(busca_zonas(pix, auto_giro, documento))
        salida.append(p)
    return salida


def _marca_pagina(pix, texto: str, intensidad: str, zonas: list[dict], ref: str, con_marca: bool = True):
    """Tapa las zonas, dibuja la marca (si `con_marca`) y devuelve la imagen aplanada (pixmap)."""
    import fitz

    tam_rel, opacidad, sep = INTENSIDADES[intensidad]
    w, h = pix.width, pix.height
    fuente = fitz.Font("helv")
    franja = max(26, round(w * 0.04)) if con_marca else 0

    doc = fitz.open()
    pagina = doc.new_page(width=w, height=h + franja)          # 1 punto = 1 píxel
    pagina.insert_image(fitz.Rect(0, 0, w, h), pixmap=pix)

    # Zonas tapadas: rectángulos negros; al aplanar, lo de debajo desaparece de verdad
    for z in zonas:
        pagina.draw_rect(fitz.Rect(z["x"] * w, z["y"] * h, (z["x"] + z["w"]) * w, (z["y"] + z["h"]) * h),
                         color=None, fill=(0, 0, 0), width=0)

    if not con_marca:
        plano = pagina.get_pixmap(alpha=False)
        doc.close()
        return plano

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
    linea = texto + (f" · Ref. {ref}" if ref else "") + " · Copia no válida para otro uso"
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


def _apila_jpg(pixmaps) -> bytes:
    """Caras una debajo de otra, al mismo ancho, en un solo JPG (sin EXIF)."""
    from PIL import Image

    imgs = [Image.frombytes("RGB", (p.width, p.height), p.samples) for p in pixmaps]
    ancho = max(i.width for i in imgs)
    imgs = [i if i.width == ancho else i.resize((ancho, round(i.height * ancho / i.width))) for i in imgs]
    hueco = round(ancho * 0.02)
    lienzo = Image.new("RGB", (ancho, sum(i.height for i in imgs) + hueco * (len(imgs) - 1)), (255, 255, 255))
    y = 0
    for i in imgs:
        lienzo.paste(i, (0, y))
        y += i.height + hueco
    buf = io.BytesIO()
    lienzo.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def genera(archivos: list[tuple[bytes, str]], texto: str, intensidad: str = "fuerte", formato: str = "auto",
           zonas: list[dict] | None = None, ref: str = "", paginas=None,
           con_marca: bool = True) -> tuple[bytes, str, str]:
    """Devuelve (contenido, tipo MIME, extensión). Nada se escribe en disco.

    Sin marca ni zonas, la copia sale igualmente aplanada y sin metadatos (no se usa desde la web,
    que exige tapar o marcar)."""
    import fitz

    if intensidad not in INTENSIDADES:
        raise ErrorMarca("Intensidad no válida.")
    if formato == "auto":
        formato = "pdf" if any(ext == ".pdf" for _, ext in archivos) else "jpg"
    if formato not in ("jpg", "pdf"):
        raise ErrorMarca("Formato de salida no válido.")

    paginas = paginas if paginas is not None else carga(archivos)
    if formato == "jpg" and len(paginas) > MAX_PAGINAS_JPG:
        raise ErrorMarca(f"El documento tiene {len(paginas)} páginas: descárgalo como PDF.")

    zonas = zonas or []
    planas = [(_marca_pagina(pix, texto, intensidad, [z for z in zonas if z["pagina"] == n], ref, con_marca), ancho_pt)
              for n, (pix, ancho_pt) in enumerate(paginas)]
    if formato == "jpg":
        if len(planas) == 1:
            return planas[0][0].tobytes("jpg", jpg_quality=88), "image/jpeg", "jpg"
        return _apila_jpg([p for p, _ in planas]), "image/jpeg", "jpg"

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
