"""Anonimizador local de documentos - API + interfaz web."""
import hashlib
import hmac
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from . import almacen, marca, pipeline, registro, reglas, seudo, tareas
from .detector import Detector
from .freno import Bloqueado, Freno

USUARIO = os.environ.get("ANON_USER", "")
CLAVE = os.environ.get("ANON_PASSWORD", "")
DIR_DATOS = Path(os.environ.get("DATA_DIR", "/data"))
RETENCION_DIAS = float(os.environ.get("RETENTION_DAYS", "1"))
MAX_BYTES = int(os.environ.get("MAX_MB", "50")) * 1024 * 1024
SESION_DIAS = float(os.environ.get("SESSION_DAYS", "30"))   # «Recordarme en este dispositivo»
SESION_CORTA_H = 12                                         # sin «Recordarme»: hasta cerrar el navegador (máx. 12 h)

if not USUARIO or len(CLAVE) < 12:
    raise SystemExit("Define ANON_USER y ANON_PASSWORD (mínimo 12 caracteres) en el archivo .env")

# Documentos analizados y su tabla de marcadores: temporales, caducan a los RETENTION_DAYS días
ALMACEN = almacen.Almacen(DIR_DATOS, RETENCION_DIAS)
RE_REF = re.compile(r"^[A-Z2-9]{6}$")
# Copias del DNI entregadas (sin imágenes). Va en su propio volumen (/registro) para poder incluirlo
# en las copias de seguridad sin incluir los trabajos temporales; si no está montado, en /data/registro.
DIR_REGISTRO, _aviso_registro = registro.elige_carpeta(Path(os.environ.get("REGISTRO_DIR", "/registro")),
                                                       DIR_DATOS / "registro")
if _aviso_registro:
    print(_aviso_registro, flush=True)
REGISTRO = registro.Registro(DIR_REGISTRO)
# Listas editables desde la web. Van junto al registro, en el volumen que entra en la copia de seguridad;
# si ese volumen no está montado, donde siempre (/data/listas).
LISTAS = ("terminos", "permitidos")
_LISTAS_ANTIGUAS = DIR_DATOS / "listas"
DIR_LISTAS = _LISTAS_ANTIGUAS if DIR_REGISTRO == DIR_DATOS / "registro" else DIR_REGISTRO / "listas"
if _copiadas := almacen.trae_listas(DIR_LISTAS, _LISTAS_ANTIGUAS, LISTAS):
    print(f"Listas copiadas de {_LISTAS_ANTIGUAS} a {DIR_LISTAS}: {', '.join(_copiadas)}", flush=True)
for _n in LISTAS:
    if not (DIR_LISTAS / f"{_n}.txt").exists():
        shutil.copyfile(Path(__file__).parent / "listas_defecto" / f"{_n}.txt", DIR_LISTAS / f"{_n}.txt")
ESTATICO = Path(__file__).parent / "static"
_RUTA_VERSION = Path(__file__).resolve().parent.parent / "VERSION"
VERSION = "v" + _RUTA_VERSION.read_text().strip() if _RUTA_VERSION.is_file() else "dev"

app = FastAPI(title="Anonimizador", docs_url=None, redoc_url=None, openapi_url=None)
seguridad = HTTPBasic(realm="Anonimizador", auto_error=False)
detector = Detector(DIR_LISTAS)
COLA = tareas.Cola(errores_previstos=(pipeline.ErrorDocumento,))


# ----- Errores del almacén y cabeceras de seguridad -----
@app.exception_handler(almacen.IdNoValido)
def _id_no_valido(_: Request, __: Exception):
    return JSONResponse({"detail": "Identificador no válido"}, 400)


@app.exception_handler(almacen.NoEncontrado)
def _no_encontrado(_: Request, e: Exception):
    return JSONResponse({"detail": str(e)}, 404)


@app.exception_handler(almacen.ErrorBorrado)
def _error_borrado(_: Request, e: Exception):
    return JSONResponse({"detail": str(e)}, 500)


CABECERAS = {
    # La página solo puede cargar cosas de sí misma y solo puede hablar con este servidor: aunque un
    # documento consiguiera colar código, no podría enviar nada fuera. («unsafe-inline»: el código de la
    # web va dentro de la propia página.)
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Cache-Control": "no-store",        # nada de esto debe quedar en la caché del navegador
}


@app.middleware("http")
async def _cabeceras(request: Request, siguiente):
    r = await siguiente(request)
    for k, v in CABECERAS.items():
        r.headers.setdefault(k, v)
    return r


# ----- Caducidad: al arrancar y cada hora, sin depender de que alguien abra la web -----
def _limpia() -> None:
    n = ALMACEN.limpia(COLA.activas())
    if n:
        print(f"Limpieza: {n} documento(s) caducado(s) borrado(s)", flush=True)


def _limpia_cada_hora() -> None:
    while True:
        time.sleep(3600)
        try:
            _limpia()
        except Exception as e:      # que un fallo puntual no pare la limpieza para siempre
            print(f"Limpieza: {e!r}", flush=True)


if _n := ALMACEN.limpia_interrumpidos():
    print(f"Limpieza: {_n} análisis interrumpido(s) borrado(s)", flush=True)
_limpia()
threading.Thread(target=_limpia_cada_hora, daemon=True, name="limpieza").start()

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
FRENO = Freno()              # tras 10 fallos en 15 minutos desde una dirección, no se comprueba nada más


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


def _entra(request: Request, usuario: str, clave: str) -> bool:
    try:
        ok = FRENO.intenta(request.client.host if request.client else "", lambda: _credenciales_validas(usuario, clave))
    except Bloqueado as e:
        raise HTTPException(429, str(e), headers={"Retry-After": str(e.segundos)}) from None
    if not ok:
        time.sleep(1)
    return ok


def _autenticado(request: Request, cred: HTTPBasicCredentials | None) -> bool:
    if _sesion_valida(request.cookies.get(COOKIE)):
        return True
    if cred is not None:   # autenticación básica: pruebas automáticas y scripts
        return _entra(request, cred.username, cred.password)
    return False


def autentica(request: Request, cred: HTTPBasicCredentials | None = Depends(seguridad)) -> None:
    # Sin cabecera WWW-Authenticate: el navegador no abre su ventanita; la web muestra su página de acceso
    if not _autenticado(request, cred):
        raise HTTPException(401, "Sesión caducada o no iniciada")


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
    if not _entra(request, p.usuario, p.clave):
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


def _recibe(archivo: UploadFile) -> tuple[str, str, Path]:
    """Guarda el archivo subido en la carpeta de un trabajo nuevo: (id, nombre, ruta)."""
    nombre = Path(archivo.filename or "documento.pdf").name
    ext = Path(nombre).suffix.lower()
    if ext not in pipeline.EXT_ADMITIDAS:
        raise HTTPException(415, f"Formato no admitido ({ext}). Usa PDF, JPG, PNG o TIFF.")
    job = uuid.uuid4().hex
    d = ALMACEN.nuevo(job)
    original = d / f"original{ext}"
    total = 0
    try:
        with original.open("wb") as f:
            while bloque := archivo.file.read(1024 * 1024):
                total += len(bloque)
                if total > MAX_BYTES:
                    raise HTTPException(413, f"El archivo pasa de {MAX_BYTES // 1048576} MB.")
                f.write(bloque)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return job, nombre, original


def _analiza(job: str, nombre: str, original: Path, terminos: str, idioma: str, conversacion: str,
             nombre_conversacion: str, tarea: tareas.Tarea | None = None) -> None:
    """Analiza el documento y lo deja listo para revisar. Si falla o se cancela, no queda nada en el NAS."""
    d = original.parent
    avanza = tarea.avanza if tarea else (lambda *_: None)
    try:
        avanza("preparando")
        imagenes = pipeline.paginas_con_imagenes(original) if original.suffix == ".pdf" else []
        ocr = pipeline.prepara(original, d / "trabajo.pdf", lambda hecho, total: avanza("ocr", hecho, total))
        original.unlink(missing_ok=True)      # el original no se conserva
        paginas = pipeline.extrae_paginas(d / "trabajo.pdf")
        entidades, idiomas = detector.analiza(paginas, terminos.splitlines(), idioma,
                                              avance=lambda hecho, total: avanza("datos", hecho, total))
        avanza("guardando")
        texto = pipeline.texto_con_paginas(paginas)
        for e in entidades:       # frase donde aparece cada dato, para revisar sin abrir el documento
            e["contexto"] = _contexto(texto, e["valor"])
        almacen.escribe_json(d / "paginas.json", paginas)
        almacen.escribe_json(d / "entidades.json", entidades)
        with ALMACEN.lock:
            try:
                conv = ALMACEN.lee_conv(conversacion) if conversacion else None
            except almacen.NoEncontrado:
                conv = None                   # la han borrado mientras se analizaba: marcadores nuevos
            if conv is None:
                conv = {"id": uuid.uuid4().hex, "creado": time.time(), "mapa": [], "documentos": [],
                        "nombre": nombre_conversacion.strip()[:80]
                        or f"{Path(nombre).stem} ({time.strftime('%d/%m %H:%M')})"}
            conv["documentos"].append({"id": job, "nombre": nombre})
            # `info.json` va el último: es lo que marca que el documento está completo
            almacen.escribe_json(d / "info.json", {
                "id": job, "nombre": nombre, "creado": time.time(), "paginas": len(paginas), "ocr": ocr,
                "idiomas": sorted(set(idiomas)), "imagenes": imagenes,
                "conversacion": conv["id"], "nombre_conversacion": conv["nombre"]})
            ALMACEN.guarda_conv(conv)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise


def _mapa_con_origen(conv: dict) -> list[dict]:
    """El mapa de la conversación, con el documento que introdujo cada dato (`doc`). Las entradas de la v1.10
    y anteriores no lo llevan: si la conversación tiene un solo documento, son suyas."""
    unico = conv["documentos"][0]["id"] if len(conv["documentos"]) == 1 else ""
    return [{"doc": unico, **e} for e in conv["mapa"]]


def _documento(job: str) -> dict:
    """Todo lo que la web necesita para revisar un documento, o para volver a él más tarde."""
    info = ALMACEN.lee(job, "info.json")
    paginas, entidades = ALMACEN.lee(job, "paginas.json"), ALMACEN.lee(job, "entidades.json")
    texto = pipeline.texto_con_paginas(paginas)
    # Valores que otro documento de la conversación ya convirtió en marcador: se ocultan siempre
    try:
        mapa_conv = _mapa_con_origen(ALMACEN.lee_conv(info["conversacion"]))
    except almacen.NoEncontrado:
        mapa_conv = []
    ajenos = {seudo.normaliza(e["valor"]): e for e in mapa_conv if e["doc"] != job}
    for e in entidades:
        if m := ajenos.pop(seudo.normaliza(e["valor"]), None):
            e["marcador"], e["marcado"] = m["marcador"], True
    siguiente = max((e["id"] for e in entidades), default=-1) + 1
    for m in ajenos.values():
        if n := seudo.cuenta(texto, m["valor"]):
            entidades.append({"id": siguiente, "valor": m["valor"], "tipo": m["tipo"], "score": 1.0,
                              "origen": "conversación", "etiqueta": reglas.ETIQUETAS.get(m["tipo"], "DATO"),
                              "apariciones": n, "marcado": True, "marcador": m["marcador"],
                              "contexto": _contexto(texto, m["valor"])})
            siguiente += 1
    revision = ALMACEN.lee(job, "revision.json", defecto={})
    if revision:
        elegidas = set(revision["seleccion"])
        for e in entidades:
            if not e.get("marcador"):
                e["marcado"] = e["id"] in elegidas
    salida = {**info, "entidades": entidades, "texto": texto, "extra": revision.get("extra", []),
              "caduca": ALMACEN.caduca(job)}
    resultado = ALMACEN.lee(job, "resultado.json", defecto={})
    if not resultado and (mapa := ALMACEN.lee(job, "mapa.json", defecto={})):      # generado con la v1.10 o anterior
        resultado = {"mapa": mapa, "avisos": [], "residuales_pdf": [], "residuales_texto": []}
    if resultado and (ALMACEN.dir(job) / "texto.txt").is_file():
        salida["resultado"] = {**resultado, "texto": (ALMACEN.dir(job) / "texto.txt").read_text(encoding="utf-8")}
    return salida


@app.post("/api/analizar", dependencies=[Depends(autentica)])
def analizar(archivo: UploadFile = File(...), terminos: str = Form(""), idioma: str = Form("auto"),
             conversacion: str = Form(""), nombre_conversacion: str = Form("")):
    """Analiza y responde al terminar (para scripts y pruebas; la web usa /api/documentos)."""
    if conversacion:
        ALMACEN.lee_conv(conversacion)
    job, nombre, original = _recibe(archivo)
    try:
        _analiza(job, nombre, original, terminos, idioma, conversacion, nombre_conversacion)
    except pipeline.ErrorDocumento as e:
        raise HTTPException(422, str(e)) from e
    return _documento(job)


@app.post("/api/documentos", status_code=202, dependencies=[Depends(autentica)])
def documento_nuevo(archivo: UploadFile = File(...), terminos: str = Form(""), idioma: str = Form("auto"),
                    conversacion: str = Form("")):
    """Pone el documento en cola y responde al momento. El progreso, en /api/tareas/<id>."""
    if conversacion:
        ALMACEN.lee_conv(conversacion)
    job, nombre, original = _recibe(archivo)
    COLA.lanza(tareas.Tarea(job, nombre, lambda t: _analiza(job, nombre, original, terminos, idioma, conversacion, "", t)))
    return COLA.estado(job)


@app.get("/api/tareas/{job}", dependencies=[Depends(autentica)])
def tarea_estado(job: str):
    if estado := COLA.estado(job):
        return estado
    ALMACEN.dir(job)            # 404 si no existe
    return {"id": job, "estado": "listo"}


@app.post("/api/tareas/{job}/cancelar", dependencies=[Depends(autentica)])
def tarea_cancela(job: str):
    return {"cancelada": COLA.cancela(job)}


@app.get("/api/documentos", dependencies=[Depends(autentica)])
def documentos_recientes():
    return {"documentos": ALMACEN.documentos(), "en_marcha": COLA.pendientes(), "retencion_dias": RETENCION_DIAS}


@app.get("/api/documentos/{job}", dependencies=[Depends(autentica)])
def documento_abre(job: str):
    return _documento(job)


@app.delete("/api/documentos/{job}", dependencies=[Depends(autentica)])
def documento_borra(job: str):
    ALMACEN.borra_documento(job)
    return {"ok": True}


class PeticionRevision(BaseModel):
    seleccion: list[int] = Field(default=[], max_length=20_000)
    extra: list[str] = Field(default=[], max_length=2_000)


@app.put("/api/documentos/{job}/revision", dependencies=[Depends(autentica)])
def documento_revision(job: str, p: PeticionRevision):
    """Guarda lo que se va marcando en la revisión, para no perderlo si se cierra la página."""
    d = ALMACEN.dir(job)
    fecha = d.stat().st_mtime
    almacen.escribe_json(d / "revision.json", p.model_dump())
    os.utime(d, (fecha, fecha))        # revisar no alarga el plazo de borrado
    return {"ok": True}


class PeticionGenerar(BaseModel):
    seleccion: list[int] = []
    extra: list[str] = []
    instruccion: bool = True


@app.post("/api/generar/{job}", dependencies=[Depends(autentica)])
def generar(job: str, p: PeticionGenerar):
    d = ALMACEN.dir(job)
    paginas = ALMACEN.lee(job, "paginas.json")
    entidades = {e["id"]: e for e in ALMACEN.lee(job, "entidades.json")}
    items = [{"valor": entidades[i]["valor"], "tipo": entidades[i]["tipo"]} for i in p.seleccion if i in entidades]
    for t in p.extra:
        valor, _, tipo = t.partition(";")
        if valor.strip():
            items.append({"valor": valor.strip(), "tipo": reglas.tipo_desde(tipo)})

    texto = pipeline.texto_con_paginas(paginas)
    cid = ALMACEN.lee(job, "info.json")["conversacion"]
    with ALMACEN.lock:
        conv = ALMACEN.lee_conv(cid)
        mapa_total = [{"doc": job, **e} for e in seudo.construye_mapa(texto, items, previo=_mapa_con_origen(conv))]
        conv["mapa"] = [{k: e[k] for k in ("marcador", "valor", "tipo", "doc")} for e in mapa_total]
        ALMACEN.guarda_conv(conv)
    # Lo que se oculta en ESTE documento
    mapa = [{k: v for k, v in e.items() if k != "doc"} for e in seudo.aplicables(mapa_total, job, items)]
    salida = seudo.aplica(texto, mapa)
    if p.instruccion:
        salida = seudo.INSTRUCCION_LLM + salida

    avisos = pipeline.tacha(d / "trabajo.pdf", d / "tachado.pdf", mapa)
    # Verificación: ¿queda algún valor en el PDF tachado o en el texto?
    texto_pdf = "\n".join(pipeline.extrae_paginas(d / "tachado.pdf"))
    resultado = {"mapa": mapa, "avisos": avisos, "residuales_pdf": seudo.residuales(texto_pdf, mapa),
                 "residuales_texto": seudo.residuales(salida, mapa)}
    almacen.escribe_json(d / "revision.json", {"seleccion": p.seleccion, "extra": p.extra})
    almacen.escribe_json(d / "resultado.json", resultado)
    (d / "texto.txt").write_text(salida, encoding="utf-8")
    os.utime(d)
    return {"texto": salida, **resultado}


@app.get("/api/descargar/{job}/{fichero}", dependencies=[Depends(autentica)])
def descargar(job: str, fichero: str):
    d = ALMACEN.dir(job)
    if fichero not in {"tachado.pdf", "texto.txt"} or not (d / fichero).is_file():
        raise HTTPException(404, "No disponible")
    base = Path(ALMACEN.lee(job, "info.json")["nombre"]).stem
    sufijo = "_anonimizado.pdf" if fichero.endswith(".pdf") else "_anonimizado.txt"
    return FileResponse(d / fichero, filename=base + sufijo)


def _lee_subidas(*subidas: UploadFile | None) -> list[tuple[bytes, str, str]]:
    """[(datos, extensión, nombre)] de los archivos subidos (anverso y, opcional, reverso)."""
    salida, total = [], 0
    for a in subidas:
        if a is None or not a.filename:
            continue
        nombre = Path(a.filename).name
        ext = Path(nombre).suffix.lower()
        if ext not in marca.EXT_ADMITIDAS:
            raise HTTPException(415, f"Formato no admitido ({ext}). Usa PDF, JPG, PNG o TIFF.")
        datos = a.file.read(MAX_BYTES + 1)
        total += len(datos)
        if total > MAX_BYTES:
            raise HTTPException(413, "Archivo demasiado grande")
        salida.append((datos, ext, nombre))
    if not salida:
        raise HTTPException(422, "Falta el documento.")
    return salida


@app.post("/api/marca/preparar", dependencies=[Depends(autentica)])
def marca_preparar(archivo: UploadFile = File(...), reverso: UploadFile | None = File(None),
                   giros: str = Form(""), esquinas: str = Form(""), ocr: bool = Form(True),
                   detectar: bool = Form(False), auto_giro: bool = Form(False), pagina: int | None = Form(None),
                   documento: str = Form("dni")):
    """Vista previa y, si se pide, contorno del documento (`detectar`) y zonas propuestas para tapar (`ocr`).
    Con `pagina`, solo esa página del PDF. No se guarda nada."""
    subidas = _lee_subidas(archivo, reverso)
    try:
        paginas = marca.prepara([(d, e) for d, e, _ in subidas], marca.valida_giros(giros), ocr,
                                marca.valida_esquinas(esquinas), pagina, detectar, auto_giro,
                                marca.valida_documento(documento))
    except marca.ErrorMarca as e:
        raise HTTPException(422, str(e))
    return {"paginas": paginas, "tipos": marca.TIPOS_ZONA, "modos": {k: sorted(v) for k, v in marca.DOCUMENTOS[documento].items()}}


@app.post("/api/marca", dependencies=[Depends(autentica)])
def marca_de_agua(archivo: UploadFile = File(...), reverso: UploadFile | None = File(None),
                  destinatario: str = Form(""), finalidad: str = Form(""), fecha: str = Form(""),
                  contacto: str = Form(""), medio: str = Form(""), notas: str = Form(""),
                  tapar: bool = Form(True), con_marca: bool = Form(True),
                  intensidad: str = Form("fuerte"), formato: str = Form("auto"), zonas: str = Form(""),
                  giros: str = Form(""), esquinas: str = Form(""), documento: str = Form("dni"), registrar: bool = Form(True), plazo: str = Form("3m")):
    """Copia del DNI con datos tapados (`tapar`) y/o marca de agua (`con_marca`), aplanada a imagen.
    El documento no se guarda; si `registrar`, se anota la entrega (sin la imagen) en el registro."""
    if not (tapar or con_marca):
        raise HTTPException(422, "Elige al menos una opción: tapar datos o añadir la marca de agua.")
    subidas = _lee_subidas(archivo, reverso)
    archivos = [(d, e) for d, e, _ in subidas]
    try:
        texto = marca.texto_marca(destinatario, finalidad, fecha) if (con_marca or registrar) else ""
        if registrar:
            if plazo not in registro.PLAZOS_MESES:
                raise marca.ErrorMarca("Plazo de recordatorio no válido.")
            if medio not in registro.MEDIOS:
                raise marca.ErrorMarca("Medio de entrega no válido.")
            contacto = marca.campo_opcional(contacto, "Persona de contacto", 80)
            notas = " ".join((notas or "").split())[:500]
        paginas = marca.carga(archivos, marca.valida_giros(giros), marca.valida_esquinas(esquinas),
                              documento=marca.valida_documento(documento))
        lista_zonas = marca.valida_zonas(zonas, len(paginas)) if tapar else []
        if tapar and not lista_zonas and not con_marca:
            raise marca.ErrorMarca("No hay ninguna zona que tapar: añade alguna o activa la marca de agua.")
        ref = marca.nueva_ref() if registrar else ""
        contenido, tipo, ext_salida = marca.genera(archivos, texto, intensidad, formato, lista_zonas, ref,
                                                   paginas=paginas, con_marca=con_marca)
    except marca.ErrorMarca as e:
        raise HTTPException(422, str(e))
    finally:
        del archivos, subidas[:]
    cabeceras = {"Cache-Control": "no-store"}
    if registrar:
        entrega = marca.fecha_iso(fecha)
        REGISTRO.anade(ref=ref, destinatario=marca.limpia_campo(destinatario, "Destinatario", 2, 60),
                       finalidad=marca.limpia_campo(finalidad, "Finalidad", 2, 80), fecha=entrega.isoformat(),
                       revisar=registro.fecha_revision(entrega, plazo), intensidad=intensidad,
                       tapado=[z["tipo"] for z in lista_zonas], caras=len(paginas), formato=ext_salida,
                       contacto=contacto, medio=medio, notas=notas, marca=con_marca)
        cabeceras["X-Copia-Ref"] = ref
    nombre = marca.nombre_salida(Path(archivo.filename or "documento.jpg").name, ext_salida)
    cabeceras["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return Response(contenido, media_type=tipo, headers=cabeceras)


@app.get("/api/registro", dependencies=[Depends(autentica)])
def registro_lista():
    return {"copias": REGISTRO.lista(), "estados": registro.ESTADOS, "medios": registro.MEDIOS}


@app.get("/api/registro.csv", dependencies=[Depends(autentica)])
def registro_csv():
    return Response(REGISTRO.csv(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="copias_entregadas_{time.strftime("%Y%m%d")}.csv"',
        "Cache-Control": "no-store"})


@app.post("/api/registro/importar", dependencies=[Depends(autentica)])
def registro_importa(archivo: UploadFile = File(...)):
    """Restaura copias desde un CSV exportado. Las referencias que ya están no se tocan."""
    datos = archivo.file.read(5 * 1024 * 1024 + 1)
    if len(datos) > 5 * 1024 * 1024:
        raise HTTPException(413, "Archivo demasiado grande")
    try:
        return REGISTRO.importa_csv(datos.decode("utf-8"))
    except UnicodeDecodeError:
        raise HTTPException(422, "El CSV debe estar en UTF-8 (el que exporta la app lo está)")
    except ValueError as e:
        raise HTTPException(422, str(e))


class PeticionCopia(BaseModel):
    estado: str | None = None
    notas: str | None = None
    revisar: str | None = ""     # "" = no cambiar; null = sin recordatorio; "AAAA-MM-DD"


def _ref(ref: str) -> str:
    if not RE_REF.match(ref):
        raise HTTPException(400, "Referencia no válida")
    return ref


@app.patch("/api/registro/{ref}", dependencies=[Depends(autentica)])
def registro_actualiza(ref: str, p: PeticionCopia):
    revisar = p.revisar
    if revisar:
        try:
            revisar = marca.fecha_iso(revisar).isoformat()
        except marca.ErrorMarca as e:
            raise HTTPException(422, str(e))
    try:
        return REGISTRO.actualiza(_ref(ref), estado=p.estado, notas=p.notas, revisar=revisar)
    except KeyError:
        raise HTTPException(404, "Copia no encontrada")
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.delete("/api/registro/{ref}", dependencies=[Depends(autentica)])
def registro_borra(ref: str):
    if not REGISTRO.borra(_ref(ref)):
        raise HTTPException(404, "Copia no encontrada")
    return {"ok": True}


@app.get("/api/conversaciones", dependencies=[Depends(autentica)])
def conversaciones():
    return ALMACEN.lista_conversaciones()


class PeticionRestaurar(BaseModel):
    texto: str


@app.post("/api/restaurar/{cid}", dependencies=[Depends(autentica)])
def restaurar(cid: str, p: PeticionRestaurar):
    texto, desconocidos = seudo.restaura(p.texto, ALMACEN.lee_conv(cid)["mapa"])
    return {"texto": texto, "desconocidos": desconocidos}


@app.delete("/api/conversaciones/{cid}", dependencies=[Depends(autentica)])
def borrar_conversacion(cid: str):
    ALMACEN.borra_conversacion(cid)
    return {"ok": True}


class PeticionListas(BaseModel):
    terminos: str
    permitidos: str
    version: str = ""       # la que devolvió GET; si ya no es la actual, 409 (la web junta los cambios)


_lock_listas = threading.Lock()


def _listas() -> dict:
    d = {n: (DIR_LISTAS / f"{n}.txt").read_text(encoding="utf-8") for n in LISTAS}
    d["version"] = hashlib.sha256("\0".join(d[n] for n in LISTAS).encode()).hexdigest()[:16]
    return d


@app.get("/api/listas", dependencies=[Depends(autentica)])
def leer_listas():
    with _lock_listas:
        return _listas()


class PeticionTermino(BaseModel):
    lista: str          # "terminos" (Ocultar siempre) o "permitidos" (No ocultar nunca)
    valor: str
    tipo: str = ""      # solo para "terminos": PERSONA, LUGAR, DNI…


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
        if p.version and p.version != _listas()["version"]:
            raise HTTPException(409, "Las listas han cambiado desde que las abriste.")
        for n in LISTAS:
            tmp = DIR_LISTAS / f"{n}.txt.tmp"
            tmp.write_text(getattr(p, n).replace("\r\n", "\n"), encoding="utf-8")
            tmp.replace(DIR_LISTAS / f"{n}.txt")
        version = _listas()["version"]
    return {"ok": True, "version": version}
