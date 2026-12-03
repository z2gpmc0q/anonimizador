"""Anonimizador local de documentos - API + interfaz web."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

from . import pipeline, reglas, seudo
from .detector import Detector

USUARIO = os.environ.get("ANON_USER", "")
CLAVE = os.environ.get("ANON_PASSWORD", "")
DIR_DATOS = Path(os.environ.get("DATA_DIR", "/data"))
RETENCION_DIAS = float(os.environ.get("RETENTION_DAYS", "1"))
MAX_BYTES = int(os.environ.get("MAX_MB", "50")) * 1024 * 1024
DIR_ENTRADA = Path(os.environ.get("DIR_ENTRADA", "/entrada"))   # carpeta «Anonimizar» del NAS (solo lectura)
DIR_SALIDA = Path(os.environ.get("DIR_SALIDA", "/salida"))      # carpeta «Anonimizados» del NAS
SESION_DIAS = float(os.environ.get("SESSION_DAYS", "30"))   # «Recordarme en este dispositivo»
SESION_CORTA_H = 12                                         # sin «Recordarme»: hasta cerrar el navegador (máx. 12 h)

if not USUARIO or len(CLAVE) < 12:
    raise SystemExit("Define ANON_USER y ANON_PASSWORD (mínimo 12 caracteres) en el archivo .env")

DIR_TRABAJOS = DIR_DATOS / "trabajos"
DIR_TRABAJOS.mkdir(parents=True, exist_ok=True)
# Conversaciones: agrupan documentos que comparten marcadores
DIR_CONV = DIR_DATOS / "conversaciones"
DIR_CONV.mkdir(parents=True, exist_ok=True)
_lock_conv = threading.Lock()
# Listas editables desde la web; se guardan en el volumen de datos
DIR_LISTAS = DIR_DATOS / "listas"
DIR_LISTAS.mkdir(parents=True, exist_ok=True)
LISTAS = ("terminos", "permitidos")
for _n in LISTAS:
    if not (DIR_LISTAS / f"{_n}.txt").exists():
        shutil.copyfile(Path(__file__).parent / "listas_defecto" / f"{_n}.txt", DIR_LISTAS / f"{_n}.txt")
RE_ID = re.compile(r"^[0-9a-f]{32}$")
ESTATICO = Path(__file__).parent / "static"
_RUTA_VERSION = Path(__file__).resolve().parent.parent / "VERSION"
VERSION = "v" + _RUTA_VERSION.read_text().strip() if _RUTA_VERSION.is_file() else "dev"

app = FastAPI(title="Anonimizador", docs_url=None, redoc_url=None, openapi_url=None)
seguridad = HTTPBasic(realm="Anonimizador", auto_error=False)
detector = Detector(DIR_LISTAS)

# ---------------------------------------------------------------------------
# Sesión: cookie firmada (HMAC). La clave depende de un secreto guardado en el volumen
# y de la contraseña: si cambias ANON_PASSWORD, todas las sesiones recordadas caducan.
# ---------------------------------------------------------------------------
COOKIE = "anon_sesion"
_RUTA_SECRETO = DIR_DATOS / "clave_sesion"
if not _RUTA_SECRETO.exists():
    _RUTA_SECRETO.write_bytes(secrets.token_bytes(32))
    _RUTA_SECRETO.chmod(0o600)
_CLAVE_FIRMA = hmac.new(_RUTA_SECRETO.read_bytes(), CLAVE.encode(), hashlib.sha256).digest()
_fallos: list[float] = []   # intentos fallidos recientes (freno a la fuerza bruta)
_lock_fallos = threading.Lock()


def _firma(caduca: int) -> str:
    return hmac.new(_CLAVE_FIRMA, f"{USUARIO}|{caduca}".encode(), hashlib.sha256).hexdigest()


def _sesion_valida(valor: str | None) -> bool:
    if not valor or "." not in valor:
        return False
    caduca, _, firma = valor.partition(".")
    if not caduca.isdigit() or int(caduca) < time.time():
        return False
    return secrets.compare_digest(firma, _firma(int(caduca)))


def _credenciales_validas(usuario: str, clave: str) -> bool:
    ok_u = secrets.compare_digest(usuario.encode(), USUARIO.encode())
    ok_c = secrets.compare_digest(clave.encode(), CLAVE.encode())
    return ok_u and ok_c


def _fallo_de_acceso() -> None:
    """Registra un intento fallido, espera 1 s y, con demasiados seguidos, bloquea 15 min."""
    ahora = time.time()
    with _lock_fallos:
        _fallos[:] = [t for t in _fallos if ahora - t < 900]
        _fallos.append(ahora)
        demasiados = len(_fallos) > 10
    time.sleep(1)
    if demasiados:
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos.")


def _autenticado(request: Request, cred: HTTPBasicCredentials | None) -> bool:
    if _sesion_valida(request.cookies.get(COOKIE)):
        return True
    if cred is not None:   # autenticación básica: pruebas automáticas y scripts
        if _credenciales_validas(cred.username, cred.password):
            return True
        _fallo_de_acceso()
    return False


def autentica(request: Request, cred: HTTPBasicCredentials | None = Depends(seguridad)) -> None:
    # Sin cabecera WWW-Authenticate: el navegador no abre su ventanita; la web muestra su página de acceso
    if not _autenticado(request, cred):
        raise HTTPException(401, "Sesión caducada o no iniciada")


def _limpia_antiguos() -> None:
    limite = time.time() - RETENCION_DIAS * 86400
    for d in DIR_TRABAJOS.iterdir():
        if d.is_dir() and d.stat().st_mtime < limite:
            shutil.rmtree(d, ignore_errors=True)
    for f in DIR_CONV.glob("*.json"):
        if f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def _contexto(texto: str, valor: str, ancho: int = 45) -> dict:
    """Trozo de texto alrededor de la primera aparición: {antes, valor, despues}."""
    m = seudo.regex_valor(valor).search(texto)
    if not m:
        return {"antes": "", "valor": valor, "despues": ""}
    plano = lambda t: " ".join(t.split())  # noqa: E731
    antes = plano(texto[max(0, m.start() - ancho):m.start()])
    despues = plano(texto[m.end():m.end() + ancho])
    return {"antes": ("…" if m.start() > ancho else "") + antes, "valor": plano(m.group(0)),
            "despues": despues + ("…" if m.end() + ancho < len(texto) else "")}


def _ruta_conv(cid: str) -> Path:
    if not RE_ID.match(cid):
        raise HTTPException(400, "Identificador no válido")
    f = DIR_CONV / f"{cid}.json"
    if not f.is_file():
        raise HTTPException(404, "Conversación no encontrada (puede haber caducado)")
    return f


def _lee_conv(cid: str) -> dict:
    return json.loads(_ruta_conv(cid).read_text(encoding="utf-8"))


def _guarda_conv(conv: dict) -> None:
    conv["actualizado"] = time.time()
    tmp = DIR_CONV / f"{conv['id']}.json.tmp"
    tmp.write_text(json.dumps(conv, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DIR_CONV / f"{conv['id']}.json")


def _dir(job: str) -> Path:
    if not RE_ID.match(job):
        raise HTTPException(400, "Identificador no válido")
    d = DIR_TRABAJOS / job
    if not d.is_dir():
        raise HTTPException(404, "Trabajo no encontrado (puede haber caducado)")
    return d


def _lee(d: Path, nombre: str):
    return json.loads((d / nombre).read_text(encoding="utf-8"))


def _escribe(d: Path, nombre: str, datos) -> None:
    (d / nombre).write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


@app.get("/salud", include_in_schema=False)
def salud():
    return {"ok": True, "version": VERSION, "modelos_cargados": detector.modelos_cargados()}


@app.get("/", response_class=HTMLResponse)
def inicio(request: Request, cred: HTTPBasicCredentials | None = Depends(seguridad)):
    pagina = "index.html" if _autenticado(request, cred) else "acceso.html"
    return (ESTATICO / pagina).read_text(encoding="utf-8")


class PeticionAcceso(BaseModel):
    usuario: str
    clave: str
    recordar: bool = False


@app.post("/api/acceso")
def acceso(p: PeticionAcceso, request: Request, response: Response):
    if not _credenciales_validas(p.usuario, p.clave):
        _fallo_de_acceso()
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    duracion = SESION_DIAS * 86400 if p.recordar else SESION_CORTA_H * 3600
    caduca = int(time.time() + duracion)
    response.set_cookie(
        COOKIE, f"{caduca}.{_firma(caduca)}",
        max_age=int(duracion) if p.recordar else None,   # sin «Recordarme»: se borra al cerrar el navegador
        httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/",
    )
    return {"ok": True}


@app.post("/api/salir")
def salir(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Carpetas del NAS: elegir el documento en «Anonimizar» y guardar el resultado en «Anonimizados»
# ---------------------------------------------------------------------------
def _carpeta(p: Path, escribir: bool = False) -> bool:
    return p.is_dir() and os.access(p, os.R_OK | os.X_OK | (os.W_OK if escribir else 0))


def _ruta_entrada(relativa: str) -> Path:
    """Ruta de un archivo de la carpeta de entrada, sin salir de ella (ni con «..» ni con enlaces)."""
    base = DIR_ENTRADA.resolve()
    ruta = (base / relativa).resolve()
    if not _carpeta(DIR_ENTRADA) or not ruta.is_relative_to(base) or not ruta.is_file():
        raise HTTPException(404, "No encuentro ese archivo en la carpeta del NAS")
    if ruta.suffix.lower() not in pipeline.EXT_ADMITIDAS:
        raise HTTPException(415, f"Formato no admitido ({ruta.suffix}). Usa PDF, JPG, PNG o TIFF.")
    return ruta


@app.get("/api/nas", dependencies=[Depends(autentica)])
def nas():
    """Qué carpetas del NAS están montadas y los documentos de la de entrada (los más recientes primero)."""
    archivos = []
    if _carpeta(DIR_ENTRADA):
        base = DIR_ENTRADA.resolve()
        for f in base.rglob("*"):
            rel = f.relative_to(base)
            if (len(rel.parts) > 4 or any(x.startswith((".", "#", "@")) for x in rel.parts)
                    or f.suffix.lower() not in pipeline.EXT_ADMITIDAS or not f.is_file()):
                continue
            st = f.stat()
            archivos.append({"ruta": str(rel), "tam": st.st_size, "fecha": st.st_mtime})
        archivos.sort(key=lambda a: a["fecha"], reverse=True)
    return {"entrada": _carpeta(DIR_ENTRADA), "salida": _carpeta(DIR_SALIDA, escribir=True),
            "archivos": archivos[:300]}


@app.post("/api/guardar/{job}", dependencies=[Depends(autentica)])
def guardar_en_nas(job: str):
    """Copia el PDF tachado y el texto a «Anonimizados» sin sobrescribir nada."""
    d = _dir(job)
    if not _carpeta(DIR_SALIDA, escribir=True):
        raise HTTPException(409, "La carpeta «Anonimizados» no está montada o no tiene permiso de escritura")
    if not (d / "tachado.pdf").is_file():
        raise HTTPException(409, "Primero oculta los datos")
    base = Path(_lee(d, "info.json")["nombre"]).stem + "_anonimizado"
    n, sufijo = 1, ""
    while (DIR_SALIDA / f"{base}{sufijo}.pdf").exists() or (DIR_SALIDA / f"{base}{sufijo}.txt").exists():
        n += 1
        sufijo = f"_{n}"
    guardados = []
    for origen, ext in (("tachado.pdf", ".pdf"), ("texto.txt", ".txt")):
        if (d / origen).is_file():
            destino = DIR_SALIDA / f"{base}{sufijo}{ext}"
            shutil.copyfile(d / origen, destino)
            guardados.append(destino.name)
    return {"guardados": guardados}


@app.post("/api/analizar", dependencies=[Depends(autentica)])
def analizar(archivo: UploadFile | None = File(None), nas: str = Form(""), terminos: str = Form(""),
             idioma: str = Form("auto"), conversacion: str = Form(""), nombre_conversacion: str = Form("")):
    _limpia_antiguos()
    conv = _lee_conv(conversacion) if conversacion else None
    if nas:                        # documento elegido en la carpeta «Anonimizar» del NAS
        ruta_nas = _ruta_entrada(nas)
        nombre, fuente = ruta_nas.name, ruta_nas.open("rb")
    elif archivo is not None:      # documento subido desde el navegador
        nombre, fuente = Path(archivo.filename or "documento.pdf").name, archivo.file
    else:
        raise HTTPException(422, "Falta el documento")
    ext = Path(nombre).suffix.lower()
    if ext not in pipeline.EXT_ADMITIDAS:
        raise HTTPException(415, f"Formato no admitido ({ext}). Usa PDF, JPG, PNG o TIFF.")

    job = uuid.uuid4().hex
    d = DIR_TRABAJOS / job
    d.mkdir(mode=0o700)
    original = d / f"original{ext}"
    total = 0
    try:
        with original.open("wb") as f:
            while bloque := fuente.read(1024 * 1024):
                total += len(bloque)
                if total > MAX_BYTES:
                    f.close()
                    shutil.rmtree(d, ignore_errors=True)
                    raise HTTPException(413, "Archivo demasiado grande")
                f.write(bloque)
    finally:
        if nas:
            fuente.close()

    try:
        ocr = pipeline.prepara(original, d / "trabajo.pdf")
        paginas = pipeline.extrae_paginas(d / "trabajo.pdf")
        entidades, idiomas = detector.analiza(paginas, terminos.splitlines(), idioma)
    except pipeline.ErrorDocumento as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(422, str(e))
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise
    finally:
        original.unlink(missing_ok=True)  # el original no se conserva

    with _lock_conv:
        if conv is None:
            conv = {"id": uuid.uuid4().hex, "creado": time.time(), "mapa": [], "documentos": [],
                    "nombre": nombre_conversacion.strip()[:80] or f"{Path(nombre).stem} ({time.strftime('%d/%m %H:%M')})"}
        else:
            conv = _lee_conv(conv["id"])
        conv["documentos"].append({"id": job, "nombre": nombre})
        _guarda_conv(conv)

    texto = pipeline.texto_con_paginas(paginas)
    # Frase donde aparece cada dato, para revisar sin abrir el documento
    for e in entidades:
        e["contexto"] = _contexto(texto, e["valor"])

    # Valores que ya tienen marcador en la conversación: se aplicarán siempre
    previos = {seudo.normaliza(e["valor"]): e["marcador"] for e in conv["mapa"]}
    for e in entidades:
        if seudo.normaliza(e["valor"]) in previos:
            e["marcador"] = previos.pop(seudo.normaliza(e["valor"]))
            e["marcado"] = True
    siguiente = max((e["id"] for e in entidades), default=-1) + 1
    for m in conv["mapa"]:
        if seudo.normaliza(m["valor"]) in previos and seudo.cuenta(texto, m["valor"]):
            entidades.append({"id": siguiente, "valor": m["valor"], "tipo": m["tipo"], "score": 1.0,
                              "origen": "conversación", "etiqueta": reglas.ETIQUETAS.get(m["tipo"], "DATO"),
                              "apariciones": seudo.cuenta(texto, m["valor"]), "marcado": True,
                              "marcador": m["marcador"], "contexto": _contexto(texto, m["valor"])})
            siguiente += 1

    info = {"id": job, "nombre": nombre, "creado": time.time(), "paginas": len(paginas), "ocr": ocr,
            "idiomas": sorted(set(idiomas)), "conversacion": conv["id"], "nombre_conversacion": conv["nombre"]}
    _escribe(d, "info.json", info)
    _escribe(d, "paginas.json", paginas)
    _escribe(d, "entidades.json", entidades)
    return {**info, "entidades": entidades, "texto": texto}


class PeticionGenerar(BaseModel):
    seleccion: list[int] = []
    extra: list[str] = []
    instruccion: bool = True


@app.post("/api/generar/{job}", dependencies=[Depends(autentica)])
def generar(job: str, p: PeticionGenerar):
    d = _dir(job)
    paginas = _lee(d, "paginas.json")
    entidades = {e["id"]: e for e in _lee(d, "entidades.json")}
    items = [{"valor": entidades[i]["valor"], "tipo": entidades[i]["tipo"]} for i in p.seleccion if i in entidades]
    for t in p.extra:
        valor, _, tipo = t.partition(";")
        if valor.strip():
            items.append({"valor": valor.strip(), "tipo": reglas.tipo_desde(tipo)})

    texto = pipeline.texto_con_paginas(paginas)
    cid = _lee(d, "info.json")["conversacion"]
    with _lock_conv:
        conv = _lee_conv(cid)
        mapa_total = seudo.construye_mapa(texto, items, previo=conv["mapa"])
        conv["mapa"] = [{k: e[k] for k in ("marcador", "valor", "tipo")} for e in mapa_total]
        _guarda_conv(conv)
    mapa = [e for e in mapa_total if e["apariciones"] > 0]   # lo que aparece en ESTE documento
    salida = seudo.aplica(texto, mapa)
    if p.instruccion:
        salida = seudo.INSTRUCCION_LLM + salida

    avisos = pipeline.tacha(d / "trabajo.pdf", d / "tachado.pdf", mapa)
    # Verificación: ¿queda algún valor en el PDF tachado o en el texto?
    texto_pdf = "\n".join(pipeline.extrae_paginas(d / "tachado.pdf"))
    resto_pdf = seudo.residuales(texto_pdf, mapa)
    resto_txt = seudo.residuales(salida, mapa)

    (d / "texto.txt").write_text(salida, encoding="utf-8")
    _escribe(d, "mapa.json", mapa)
    os.utime(d)
    return {"texto": salida, "mapa": mapa, "avisos": avisos,
            "residuales_pdf": resto_pdf, "residuales_texto": resto_txt}


@app.get("/api/descargar/{job}/{fichero}", dependencies=[Depends(autentica)])
def descargar(job: str, fichero: str):
    d = _dir(job)
    if fichero not in {"tachado.pdf", "texto.txt"} or not (d / fichero).is_file():
        raise HTTPException(404, "No disponible")
    base = Path(_lee(d, "info.json")["nombre"]).stem
    sufijo = "_anonimizado.pdf" if fichero.endswith(".pdf") else "_anonimizado.txt"
    return FileResponse(d / fichero, filename=base + sufijo)


@app.get("/api/conversaciones", dependencies=[Depends(autentica)])
def conversaciones():
    _limpia_antiguos()
    out = []
    for f in DIR_CONV.glob("*.json"):
        c = json.loads(f.read_text(encoding="utf-8"))
        out.append({"id": c["id"], "nombre": c["nombre"], "actualizado": c["actualizado"],
                    "documentos": [x["nombre"] for x in c["documentos"]], "marcadores": len(c["mapa"])})
    return sorted(out, key=lambda c: c["actualizado"], reverse=True)


class PeticionRestaurar(BaseModel):
    texto: str


@app.post("/api/restaurar/{cid}", dependencies=[Depends(autentica)])
def restaurar(cid: str, p: PeticionRestaurar):
    texto, desconocidos = seudo.restaura(p.texto, _lee_conv(cid)["mapa"])
    return {"texto": texto, "desconocidos": desconocidos}


@app.delete("/api/conversaciones/{cid}", dependencies=[Depends(autentica)])
def borrar_conversacion(cid: str):
    with _lock_conv:
        conv = _lee_conv(cid)
        for doc in conv["documentos"]:
            if RE_ID.match(doc["id"]):
                shutil.rmtree(DIR_TRABAJOS / doc["id"], ignore_errors=True)
        _ruta_conv(cid).unlink()
    return {"ok": True}


class PeticionListas(BaseModel):
    terminos: str
    permitidos: str


@app.get("/api/listas", dependencies=[Depends(autentica)])
def leer_listas():
    return {n: (DIR_LISTAS / f"{n}.txt").read_text(encoding="utf-8") for n in LISTAS}


class PeticionTermino(BaseModel):
    lista: str          # "terminos" (Ocultar siempre) o "permitidos" (No ocultar nunca)
    valor: str
    tipo: str = ""      # solo para "terminos": PERSONA, LUGAR, DNI…


_lock_listas = threading.Lock()


def _valida_termino(p: PeticionTermino) -> tuple[Path, str]:
    if p.lista not in LISTAS:
        raise HTTPException(422, "Lista desconocida")
    valor = " ".join(p.valor.split())
    if not 2 <= len(valor) <= 200 or ";" in valor or valor.startswith("#"):
        raise HTTPException(422, "Valor no válido para la lista")
    return DIR_LISTAS / f"{p.lista}.txt", valor


def _valores_de(lineas: list[str]) -> set[str]:
    return {seudo.normaliza(l.partition(";")[0]) for l in lineas if l.strip() and not l.lstrip().startswith("#")}


def _escribe_lista(ruta: Path, lineas: list[str]) -> None:
    tmp = ruta.with_suffix(".txt.tmp")
    tmp.write_text("\n".join(lineas).rstrip("\n") + "\n", encoding="utf-8")
    tmp.replace(ruta)


@app.post("/api/listas/termino", dependencies=[Depends(autentica)])
def anadir_termino(p: PeticionTermino):
    """Añade un valor a una lista desde la revisión. No duplica: si ya está, no hace nada."""
    ruta, valor = _valida_termino(p)
    linea = valor
    if p.lista == "terminos":
        tipo = reglas.tipo_desde(p.tipo or "DATO")
        linea = f"{valor};{reglas.ETIQUETAS.get(tipo, 'DATO')}"
    with _lock_listas:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
        if seudo.normaliza(valor) in _valores_de(lineas):
            return {"anadido": False}
        _escribe_lista(ruta, lineas + [linea])
    return {"anadido": True}


@app.post("/api/listas/termino/quitar", dependencies=[Depends(autentica)])
def quitar_termino(p: PeticionTermino):
    """Deshace un «Ocultar siempre» / «No ocultar nunca»: quita las líneas con ese valor."""
    ruta, valor = _valida_termino(p)
    clave = seudo.normaliza(valor)
    with _lock_listas:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
        quedan = [l for l in lineas if l.lstrip().startswith("#") or not l.strip()
                  or seudo.normaliza(l.partition(";")[0]) != clave]
        if len(quedan) != len(lineas):
            _escribe_lista(ruta, quedan)
    return {"quitado": len(quedan) != len(lineas)}


@app.put("/api/listas", dependencies=[Depends(autentica)])
def guardar_listas(p: PeticionListas):
    for n in LISTAS:
        if len(getattr(p, n)) > 200_000:
            raise HTTPException(413, f"La lista {n} es demasiado larga")
    with _lock_listas:
        for n in LISTAS:
            tmp = DIR_LISTAS / f"{n}.txt.tmp"
            tmp.write_text(getattr(p, n).replace("\r\n", "\n"), encoding="utf-8")
            tmp.replace(DIR_LISTAS / f"{n}.txt")
    return {"ok": True}
