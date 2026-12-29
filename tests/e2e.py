"""Prueba de extremo a extremo contra el contenedor en marcha (la ejecuta GitHub Actions).

Uso: python3 tests/e2e.py http://127.0.0.1:8010 usuario contraseña
Solo usa la biblioteca estándar.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE, USER, CLAVE = sys.argv[1], sys.argv[2], sys.argv[3]
FIX = Path(__file__).parent / "fixtures"
AUTH = "Basic " + base64.b64encode(f"{USER}:{CLAVE}".encode()).decode()
fallos: list[str] = []


def peticion(metodo, ruta, cuerpo=None, tipo=None, auth=True, crudo=False):
    req = urllib.request.Request(BASE + ruta, data=cuerpo, method=metodo)
    if auth:
        req.add_header("Authorization", AUTH)
    if tipo:
        req.add_header("Content-Type", tipo)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            datos = r.read()
            return r.status, (datos if crudo else json.loads(datos))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def multipart(ruta_archivo: Path, campos: dict):
    lim = uuid.uuid4().hex
    partes = []
    for k, v in campos.items():
        partes.append(f'--{lim}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    partes.append(
        f'--{lim}\r\nContent-Disposition: form-data; name="archivo"; filename="{ruta_archivo.name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode() + ruta_archivo.read_bytes() + b"\r\n"
    )
    partes.append(f"--{lim}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={lim}"


def comprueba(cond, texto):
    print(("  OK   " if cond else "  FALLO ") + texto)
    if not cond:
        fallos.append(texto)
        if os.environ.get("GITHUB_ACTIONS") or os.environ.get("SALIDA"):
            print(f"::error title=e2e::{texto[:900]}")   # aparece como anotación en GitHub


def espera_salud():
    for _ in range(90):
        try:
            with urllib.request.urlopen(BASE + "/salud", timeout=3) as r:
                if r.status == 200:
                    return
        except Exception:
            pass
        time.sleep(2)
    sys.exit("El contenedor no respondió en /salud")


def analiza_y_genera(archivo: Path, idioma="auto", conversacion=""):
    cuerpo, tipo = multipart(archivo, {"terminos": "", "idioma": idioma, "conversacion": conversacion,
                                       "nombre_conversacion": "Prueba CI"})
    t0 = time.time()
    st, a = peticion("POST", "/api/analizar", cuerpo, tipo)
    comprueba(st == 200, f"{archivo.name}: análisis responde 200 ({time.time() - t0:.1f} s) {'' if st == 200 else a}")
    if st != 200:
        return None, None
    seleccion = [e["id"] for e in a["entidades"] if e["marcado"] and not e.get("marcador")]
    st, g = peticion("POST", f"/api/generar/{a['id']}",
                     json.dumps({"seleccion": seleccion, "extra": [], "instruccion": True}).encode(),
                     "application/json")
    comprueba(st == 200, f"{archivo.name}: generación responde 200")
    return a, (g if st == 200 else None)


espera_salud()
print("Contenedor listo")
st, salud = peticion("GET", "/salud", auth=False)
version_esperada = "v" + (Path(__file__).resolve().parents[1] / "VERSION").read_text().strip() \
    if (Path(__file__).resolve().parents[1] / "VERSION").is_file() else None
print(f"  INFO  versión de la imagen: {salud.get('version')}")

print("\n[Seguridad]")
st, _ = peticion("GET", "/api/conversaciones", auth=False)
comprueba(st == 401, "sin credenciales → 401")

print("\n[Acceso con sesión]")


def acceso(usuario, clave, recordar):
    cuerpo = json.dumps({"usuario": usuario, "clave": clave, "recordar": recordar}).encode()
    req = urllib.request.Request(BASE + "/api/acceso", data=cuerpo, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as e:
        return e.code, ""


def con_cookie(ruta, cookie):
    req = urllib.request.Request(BASE + ruta, headers={"Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


st, _ = acceso(USER, CLAVE + "x", True)
comprueba(st == 401, "contraseña incorrecta → 401")
st, sc = acceso(USER, CLAVE, True)
cookie = sc.split(";")[0]
comprueba(st == 200 and cookie.startswith("anon_sesion=") and "Max-Age" in sc and "HttpOnly" in sc
          and "SameSite=strict" in sc, "acceso con «Recordarme» → cookie HttpOnly, SameSite, con caducidad")
st, sc_corta = acceso(USER, CLAVE, False)
comprueba(st == 200 and "Max-Age" not in sc_corta, "sin «Recordarme» → cookie de sesión del navegador")
st, _ = con_cookie("/api/listas", cookie)
comprueba(st == 200, "la cookie da acceso a la API")
st, _ = con_cookie("/api/listas", cookie[:-1] + ("0" if cookie[-1] != "0" else "1"))
comprueba(st == 401, "cookie manipulada → 401")
st, html = con_cookie("/", "")
comprueba(st == 200 and "Recordarme" in html, "sin sesión, / muestra la página de acceso")
st, html = con_cookie("/", cookie)
comprueba(st == 200 and "salir()" in html, "con sesión, / muestra la aplicación")

print("\n[Listas]")
st, listas = peticion("GET", "/api/listas")
comprueba(st == 200 and "terminos" in listas, "leer listas")
nuevo = listas["terminos"] + "\nPere Soler Bosch;PERSONA\n"
st, _ = peticion("PUT", "/api/listas", json.dumps({"terminos": nuevo, "permitidos": listas["permitidos"]}).encode(),
                 "application/json")
comprueba(st == 200, "guardar listas")


def termino(accion, lista, valor, tipo=""):
    ruta = "/api/listas/termino" + ("/quitar" if accion == "quitar" else "")
    return peticion("POST", ruta, json.dumps({"lista": lista, "valor": valor, "tipo": tipo}).encode(), "application/json")


st, r = termino("anadir", "permitidos", "Mutua Ficticia")
comprueba(st == 200 and r.get("anadido") is True, "«No ocultar nunca» desde la revisión: añade")
st, r = termino("anadir", "permitidos", "mutua  ficticia")
comprueba(st == 200 and r.get("anadido") is False, "no duplica (mayúsculas y espacios)")
st, r = termino("anadir", "terminos", "Txema Ficticio", "PERSONA")
_, listas2 = peticion("GET", "/api/listas")
comprueba(st == 200 and "Txema Ficticio;PERSONA" in listas2["terminos"], "«Ocultar siempre» guarda valor;TIPO")
st, r = termino("quitar", "terminos", "Txema Ficticio")
_, listas3 = peticion("GET", "/api/listas")
comprueba(st == 200 and r.get("quitado") is True and "Txema Ficticio" not in listas3["terminos"]
          and "Pere Soler Bosch;PERSONA" in listas3["terminos"], "«Deshacer» quita solo ese término")
st, _ = termino("anadir", "terminos", "a;b")
comprueba(st == 422, "rechaza valores con «;»")
st, _ = termino("anadir", "otra", "Algo")
comprueba(st == 422, "rechaza listas desconocidas")
termino("quitar", "permitidos", "Mutua Ficticia")

print("\n[PDF digital es/ca/en]")
a, g = analiza_y_genera(FIX / "contrato_digital.pdf")
if a and g:
    valores = {e["valor"]: e for e in a["entidades"]}
    tipos = {e["tipo"] for e in a["entidades"]}
    comprueba(set(a["idiomas"]) == {"es", "ca", "en"}, f"idiomas detectados {a['idiomas']}")
    comprueba(a["ocr"] is False, "no aplica OCR a un PDF digital")
    for v in ["45127839E", "38291746N", "X1234567L", "ES91 2100 0418 4502 0005 1332",
              "laura.martinez@correo-ejemplo.es", "emily.clarke@example.co.uk"]:
        comprueba(v in valores, f"detecta {v}")
    comprueba(any("612 345 678" in v for v in valores), "detecta teléfono español")
    for v, t in [("9872023VH5797S0001WX", "ES_CATASTRO"), ("ES0031408123456789HH", "ES_CUPS"),
                 ("POL2024-0098765", "ES_REFERENCIA")]:
        comprueba(valores.get(v, {}).get("tipo") == t, f"detecta {v} como {t} ({valores.get(v, {}).get('tipo')})")
    comprueba(any("Laura Martínez Soto" in v for v in valores), "detecta persona (es)")
    comprueba(any("Montserrat Vilaró" in v for v in valores), "detecta persona (ca)")
    comprueba(any("John Smith" in v for v in valores), "detecta persona (en)")
    comprueba(any(v.startswith("Calle Mayor 12") for v in valores), "detecta dirección (es)")
    comprueba(any(v.startswith("Carrer de Balmes") for v in valores), "detecta dirección (ca)")
    comprueba(any("Baker Street" in v for v in valores), "detecta dirección (en)")
    comprueba(valores.get("Pere Soler Bosch", {}).get("origen") == "lista", "aplica la lista 'siempre anonimizar'")
    # Factura en MAYÚSCULAS
    comprueba(any("LÓPEZ GARCÍA" in v for v in valores), "detecta titular en mayúsculas (factura)")
    comprueba(any(v.startswith("CL MAYOR 12") for v in valores), "detecta dirección abreviada «CL MAYOR 12»")
    comprueba(any("28013 MADRID" in v for v in valores), "detecta «código postal + población» (solo o en la dirección)")
    vacias = [v for v in valores if v.casefold() in {"es", "en", "el", "de", "la", "total", "importe"}
              or (len(v) <= 3 and v.isupper() and not any(c.isdigit() for c in v))]
    comprueba(not vacias, f"sin palabras sueltas sobredetectadas {vacias}")
    con_tratamiento = [v for v, e in valores.items() if e["tipo"] == "PERSON" and v.split()[0].rstrip(".") in
                       {"D", "Dña", "Mr", "Mrs", "Sr", "Sra"}]
    comprueba(not con_tratamiento, f"nombres sin tratamiento (una persona = un marcador) {con_tratamiento}")
    comprueba(g["residuales_pdf"] == [], f"PDF tachado sin restos {g['residuales_pdf']}")
    comprueba(g["residuales_texto"] == [], "texto sin restos")
    comprueba("45127839E" not in g["texto"] and "[DNI_1]" in g["texto"], "texto seudonimizado")
    comprueba("28013" not in g["texto"] and "MAYOR 12" not in g["texto"], "dirección de la factura oculta en el texto")
    comprueba("es importante revisar" in g["texto"] and "En el periodo" in g["texto"],
              "no tacha palabras comunes («es», «En»)")
    st, pdf = peticion("GET", f"/api/descargar/{a['id']}/tachado.pdf", crudo=True)
    comprueba(st == 200 and pdf[:4] == b"%PDF", "descarga del PDF tachado")
    comprueba(b"Laura" not in pdf and b"45127839" not in pdf, "PDF tachado sin datos ni metadatos en claro")
    respuesta = "Según el contrato, [PERSONA_1] y PERSONA_2 firman; DNI [DNI_1]."
    st, r = peticion("POST", f"/api/restaurar/{a['conversacion']}", json.dumps({"texto": respuesta}).encode(),
                     "application/json")
    real = {m["marcador"]: m["valor"] for m in g["mapa"]}
    comprueba(st == 200 and real["DNI_1"] in r["texto"] and real["PERSONA_2"] in r["texto"], "restauración")
    marcador_dni = {m["valor"]: m["marcador"] for m in g["mapa"]}.get("45127839E")
    conv1 = a["conversacion"]
    st, salud = peticion("GET", "/salud", auth=False)
    comprueba("gliner" in salud.get("modelos_cargados", []), f"GLiNER cargado {salud.get('modelos_cargados')}")
    print("  INFO  detecciones aportadas por GLiNER:",
          [e["valor"] for e in a["entidades"] if e["origen"] == "gliner"])

print("\n[Imagen escaneada, en la MISMA conversación]")
a, g = analiza_y_genera(FIX / "contrato_escaneado.png", conversacion=conv1)
if a and g:
    comprueba(a["conversacion"] == conv1, "se añade a la conversación existente")
    previo = {e["valor"]: e.get("marcador") for e in a["entidades"]}
    comprueba(previo.get("45127839E") == marcador_dni, f"el DNI conserva su marcador ({marcador_dni})")
    comprueba(f"[{marcador_dni}]" in g["texto"], "el texto usa el mismo marcador que el primer documento")
    valores = {e["valor"] for e in a["entidades"]}
    comprueba(a["ocr"] is True, "aplica OCR")
    comprueba("45127839E" in valores, "detecta DNI tras OCR")
    comprueba(any("2100 0418" in v for v in valores), "detecta IBAN tras OCR")
    comprueba(g["residuales_pdf"] == [], f"PDF escaneado tachado sin restos {g['residuales_pdf']}")
    comprueba(not g["avisos"], f"sin avisos de tachado {g['avisos']}")

print("\n[Foto JPEG con EXIF, en la MISMA conversación]")
original = (FIX / "foto_movil.jpg").read_bytes()
comprueba(b"Secreto_EXIF" in original, "la foto de prueba lleva EXIF y comentario")
a, g = analiza_y_genera(FIX / "foto_movil.jpg", conversacion=conv1)
if a and g:
    st, pdf = peticion("GET", f"/api/descargar/{a['id']}/tachado.pdf", crudo=True)
    comprueba(st == 200 and pdf[:4] == b"%PDF", "descarga del PDF de la foto")
    comprueba(b"Secreto_EXIF" not in pdf, "el PDF no conserva el EXIF ni el comentario de la foto")
    comprueba(b"Exif\x00\x00" not in pdf, "el PDF no lleva ningún bloque EXIF")
    comprueba("NOTA DE MANTENIMIENTO" in g["texto"].upper(), "la imagen sigue legible para el OCR tras limpiarla")

print("\n[Marca de agua]")
SALIDA = Path(os.environ["SALIDA"]) if os.environ.get("SALIDA") else None   # ejemplos para revisar a ojo
campos = {"destinatario": "Inmobiliaria Ejemplo SL", "finalidad": "Contrato de alquiler", "fecha": "2026-12-20",
          "intensidad": "fuerte", "formato": "auto"}
cuerpo, tipo = multipart(FIX / "foto_movil.jpg", campos)
st, jpg = peticion("POST", "/api/marca", cuerpo, tipo, crudo=True)
comprueba(st == 200 and jpg[:3] == b"\xff\xd8\xff", "foto → JPG con marca (intensidad fuerte)")
if st == 200:
    comprueba(b"Secreto_EXIF" not in jpg and b"Exif\x00\x00" not in jpg, "la copia con marca no lleva EXIF")
    if SALIDA:
        (SALIDA / "marca_fuerte.jpg").write_bytes(jpg)
cuerpo, tipo = multipart(FIX / "contrato_digital.pdf", {**campos, "intensidad": "suave"})
st, pdf = peticion("POST", "/api/marca", cuerpo, tipo, crudo=True)
comprueba(st == 200 and pdf[:4] == b"%PDF", "PDF → PDF con marca (intensidad suave)")
if st == 200:
    # Aplanado: el PDF de salida es solo imagen; no queda ni el texto ni el autor del original
    comprueba(b"Laura" not in pdf and b"45127839" not in pdf and b"/Font" not in pdf,
              "PDF con marca aplanado a imagen (sin texto ni metadatos del original)")
    if SALIDA:
        (SALIDA / "marca_suave.pdf").write_bytes(pdf)
cuerpo, tipo = multipart(FIX / "contrato_escaneado.png", {**campos, "intensidad": "suave"})
st, jpg = peticion("POST", "/api/marca", cuerpo, tipo, crudo=True)
comprueba(st == 200 and jpg[:3] == b"\xff\xd8\xff", "PNG → JPG con marca (intensidad suave)")
if st == 200 and SALIDA:
    (SALIDA / "marca_suave.jpg").write_bytes(jpg)
cuerpo, tipo = multipart(FIX / "contrato_digital.pdf", {**campos, "formato": "jpg"})
st, r = peticion("POST", "/api/marca", cuerpo, tipo)
comprueba(st == 422 and "PDF" in r, "PDF de varias páginas → JPG se rechaza con explicación")
cuerpo, tipo = multipart(FIX / "foto_movil.jpg", {**campos, "fecha": "2026-02-30"})
st, _ = peticion("POST", "/api/marca", cuerpo, tipo)
comprueba(st == 422, "fecha imposible → 422")
cuerpo, tipo = multipart(FIX / "foto_movil.jpg", {**campos, "destinatario": ""})
st, _ = peticion("POST", "/api/marca", cuerpo, tipo)
comprueba(st == 422, "sin destinatario → 422")
cuerpo, tipo = multipart(FIX / "foto_movil.jpg", campos)
st, _ = peticion("POST", "/api/marca", cuerpo, tipo, auth=False)
comprueba(st == 401, "marca de agua sin credenciales → 401")

print("\n[Copia del DNI: zonas a tapar y registro]")


def multipart_varios(archivos: dict, campos: dict):
    lim = uuid.uuid4().hex
    partes = [f'--{lim}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in campos.items()]
    for nombre, ruta in archivos.items():
        partes.append(f'--{lim}\r\nContent-Disposition: form-data; name="{nombre}"; filename="{ruta.name}"\r\n'
                      f"Content-Type: application/octet-stream\r\n\r\n".encode() + ruta.read_bytes() + b"\r\n")
    partes.append(f"--{lim}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={lim}"


caras = {"archivo": FIX / "dni_anverso.png", "reverso": FIX / "dni_reverso.png"}
cuerpo, tipo = multipart_varios(caras, {})
st, prep = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 200 and len(prep.get("paginas", [])) == 2 if isinstance(prep, dict) else False,
          f"preparar: dos caras con vista previa {'' if st == 200 else prep}")
zonas = []
if st == 200:
    por_cara = [sorted({z["tipo"] for z in p["zonas"]}) for p in prep["paginas"]]
    print("  INFO  zonas propuestas por cara:", por_cara)
    comprueba(prep["paginas"][0]["imagen"].startswith("data:image/jpeg;base64,"), "la vista previa es una imagen")
    comprueba({"soporte", "firma"} <= set(por_cara[0]), "anverso: propone tapar soporte y firma")
    comprueba({"soporte", "equipo", "padres"} <= set(por_cara[1]),
              "reverso: propone tapar equipo, padres y el soporte de la zona de códigos")
    zonas = [{**z, "pagina": i} for i, p in enumerate(prep["paginas"]) for z in p["zonas"]
             if z["tipo"] in prep["modos"]["recomendado"]]
campos_dni = {"destinatario": "Inmobiliaria Ejemplo SL", "finalidad": "Contrato de alquiler", "fecha": "2026-12-20",
              "intensidad": "suave", "formato": "auto", "zonas": json.dumps(zonas), "registrar": "true", "plazo": "3m",
              "contacto": "Ana Ejemplo", "medio": "correo", "notas": "Piso de prueba"}
cuerpo, tipo = multipart_varios(caras, campos_dni)
req = urllib.request.Request(BASE + "/api/marca", data=cuerpo, method="POST",
                             headers={"Authorization": AUTH, "Content-Type": tipo})
ref, copia = None, b""
try:
    with urllib.request.urlopen(req, timeout=600) as r:
        copia, ref = r.read(), r.headers.get("X-Copia-Ref")
except urllib.error.HTTPError as e:
    print("  INFO ", e.code, e.read()[:300])
comprueba(copia[:3] == b"\xff\xd8\xff" and bool(ref), f"copia de las dos caras en un JPG, con referencia {ref}")
if copia:
    if SALIDA:
        (SALIDA / "dni_tapado_suave.jpg").write_bytes(copia)
    # Se pasa la copia por el OCR del propio anonimizador: lo tapado no debe poder leerse
    tmp = Path("/tmp/copia_dni.jpg")
    tmp.write_bytes(copia)
    cuerpo, tipo = multipart(tmp, {"terminos": "", "idioma": "es", "nombre_conversacion": "Prueba CI",
                                   "conversacion": conv1 if "conv1" in globals() else ""})
    st, leido = peticion("POST", "/api/analizar", cuerpo, tipo)
    texto = leido.get("texto", "") if isinstance(leido, dict) else ""
    plano = texto.upper().replace(" ", "")
    comprueba(st == 200 and "EJEMPLO" in plano, "la copia se sigue leyendo (OCR)")
    comprueba("ABC123456" not in plano and "08001X1" not in plano, "soporte y equipo tapados: el OCR no los lee")
    comprueba("JOSE" not in plano and "MARIA" not in plano, "nombre de los padres tapado")
    comprueba("00000000T" in plano, "el número de DNI sigue visible")
st, reg = peticion("GET", "/api/registro")
entrada = next((c for c in reg.get("copias", []) if c["ref"] == ref), None) if isinstance(reg, dict) else None
comprueba(entrada is not None and entrada["destinatario"] == "Inmobiliaria Ejemplo SL" and entrada["caras"] == 2
          and "soporte" in entrada["tapado"] and entrada["revisar"] == "2027-03-20" and entrada["estado"] == "entregada"
          and entrada["contacto"] == "Ana Ejemplo" and entrada["medio"] == "correo" and entrada["notas"] == "Piso de prueba"
          and entrada["marca"] is True,
          "la entrega queda en el registro (sin la imagen) con recordatorio a 3 meses")
if ref:
    st, c = peticion("PATCH", f"/api/registro/{ref}", json.dumps({"estado": "borrado_solicitado"}).encode(),
                     "application/json")
    comprueba(st == 200 and c["estado"] == "borrado_solicitado", "marcar «borrado solicitado»")
    st, csv = peticion("GET", "/api/registro.csv", crudo=True)
    comprueba(st == 200 and ref.encode() in csv and "Borrado solicitado".encode() in csv, "exportar el registro en CSV")
    st, _ = peticion("DELETE", f"/api/registro/{ref}")
    st2, _ = peticion("DELETE", f"/api/registro/{ref}")
    comprueba(st == 200 and st2 == 404, "quitar del registro")
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_anverso.png"}, {**campos_dni, "registrar": "false", "zonas": ""})
req = urllib.request.Request(BASE + "/api/marca", data=cuerpo, method="POST",
                             headers={"Authorization": AUTH, "Content-Type": tipo})
with urllib.request.urlopen(req, timeout=600) as r:
    comprueba(r.status == 200 and r.headers.get("X-Copia-Ref") is None, "sin «registrar» no se anota ni lleva referencia")


def tamano_jpeg(datos: bytes):
    """(ancho, alto) leyendo el marcador SOF del JPEG."""
    i = 2
    while i < len(datos) - 9:
        marcador, largo = datos[i + 1], int.from_bytes(datos[i + 2:i + 4], "big")
        if marcador in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(datos[i + 7:i + 9], "big"), int.from_bytes(datos[i + 5:i + 7], "big")
        i += 2 + largo
    return None


def genera_copia(campos):
    cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_anverso.png"}, campos)
    req = urllib.request.Request(BASE + "/api/marca", data=cuerpo, method="POST",
                                 headers={"Authorization": AUTH, "Content-Type": tipo})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status, r.read(), r.headers.get("X-Copia-Ref")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), None


zonas_anverso = json.dumps([{**z, "pagina": 0} for z in prep["paginas"][0]["zonas"]]) if zonas else "[]"
st, _, _ = genera_copia({**campos_dni, "tapar": "false", "con_marca": "false"})
comprueba(st == 422, "sin tapar ni marca de agua → 422")
st, solo_tapado, ref2 = genera_copia({**campos_dni, "con_marca": "false", "zonas": zonas_anverso})
comprueba(st == 200 and tamano_jpeg(solo_tapado) == (1600, 1010) and bool(ref2),
          f"solo tapar: sin franja ni marca (tamaño {tamano_jpeg(solo_tapado) if st == 200 else st}) y anotada")
st, solo_marca, _ = genera_copia({**campos_dni, "tapar": "false", "zonas": zonas_anverso, "registrar": "false"})
dim = tamano_jpeg(solo_marca) if st == 200 else None
comprueba(st == 200 and dim and dim[0] == 1600 and dim[1] > 1010, f"solo marca de agua: con franja debajo ({dim})")
if SALIDA and st == 200:
    (SALIDA / "dni_solo_marca.jpg").write_bytes(solo_marca)
st, reg = peticion("GET", "/api/registro")
e2 = next((c for c in reg.get("copias", []) if c["ref"] == ref2), None) if isinstance(reg, dict) else None
comprueba(e2 is not None and e2["marca"] is False and e2["tapado"], "el registro anota que la copia va sin marca de agua")
# Vista previa sin OCR (paso 1) y giro de una cara
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_anverso.png"}, {"ocr": "false"})
st, p0 = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 200 and p0["paginas"][0]["zonas"] == [] and p0["paginas"][0]["ancho"] == 1600,
          "vista previa sin OCR: rápida y sin zonas propuestas")
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_anverso.png"}, {"ocr": "true", "giros": "[90]"})
st, p90 = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 200 and (p90["paginas"][0]["ancho"], p90["paginas"][0]["alto"]) == (1010, 1600),
          "girar 90°: la vista previa cambia de orientación")
st, girada, _ = genera_copia({**campos_dni, "con_marca": "false", "giros": "[90]", "registrar": "false",
                              "zonas": json.dumps([{"pagina": 0, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}])})
comprueba(st == 200 and tamano_jpeg(girada) == (1010, 1600), f"la copia sale girada ({tamano_jpeg(girada) if st == 200 else st})")
st, _, _ = genera_copia({**campos_dni, "giros": "[45]"})
comprueba(st == 422, "giro no válido → 422")
# Encuadre: contorno, recorte enderezado, foto de lado y esquinas mal puestas
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto.jpg"}, {"ocr": "false", "detectar": "true"})
st, foto = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
puntas = json.loads((FIX / "dni_foto.json").read_text())
halladas = foto["paginas"][0].get("esquinas") if st == 200 else None
error = max(abs(a - b) for p, q in zip(halladas, puntas) for a, b in zip(p, q)) if halladas else 1
comprueba(error < 0.015, f"foto torcida sobre una mesa: contorno encontrado (error máx. {error:.1%})")
esq = json.dumps([halladas])
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto.jpg"}, {"ocr": "true", "esquinas": esq, "pagina": "0"})
st, recta = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
r0 = recta["paginas"][0] if st == 200 else {}
comprueba(st == 200 and abs(r0["ancho"] / r0["alto"] - 1.586) < 0.02
          and {"soporte", "firma"} <= {z["tipo"] for z in r0["zonas"]} and not r0["agotado"],
          "recortada y enderezada: propone soporte y firma")
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto_lado.jpg"}, {"ocr": "false", "detectar": "true"})
lado = peticion("POST", "/api/marca/preparar", cuerpo, tipo)[1]["paginas"][0]["esquinas"]
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto_lado.jpg"},
                                {"ocr": "true", "esquinas": json.dumps([lado]), "auto_giro": "true"})
st, girado = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
g0 = girado["paginas"][0] if st == 200 else {}
comprueba(st == 200 and g0["giro_extra"] == 270 and "soporte" in {z["tipo"] for z in g0["zonas"]},
          f"foto de lado: se endereza sola ({g0.get('giro_extra')}°)")
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto.jpg"},
                                {**campos_dni, "con_marca": "false", "registrar": "false", "esquinas": esq,
                                 "zonas": json.dumps([{**z, "pagina": 0} for z in r0.get("zonas", [])])})
st, copia_recta = peticion("POST", "/api/marca", cuerpo, tipo, crudo=True)
dim = tamano_jpeg(copia_recta) if st == 200 else None
comprueba(dim == (r0.get("ancho"), r0.get("alto")), f"la copia sale recortada igual que la vista previa ({dim})")
if SALIDA and st == 200:
    (SALIDA / "dni_recortado.jpg").write_bytes(copia_recta)
cuerpo, tipo = multipart_varios({"archivo": FIX / "dni_foto.jpg"}, {"esquinas": "[[[0,0],[1,1],[1,0],[0,1]]]"})
st, _ = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 422, "esquinas cruzadas → 422")
# Pasaporte: modos propios, número personal en los dos sitios y aviso si se elige mal el documento
cuerpo, tipo = multipart_varios({"archivo": FIX / "pasaporte.png"}, {"documento": "pasaporte"})
st, pas = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
p0 = pas["paginas"][0] if st == 200 else {"zonas": []}
cuenta = [z["tipo"] for z in p0["zonas"]]
comprueba(st == 200 and p0["leido"] == "pasaporte" and {"oficina", "firma"} <= set(cuenta) and cuenta.count("personal") == 2
          and cuenta.count("numero") == 2 and not p0["avisos"], f"pasaporte: propone lo suyo {sorted(cuenta)} {p0.get('avisos')}")
comprueba(st == 200 and pas["modos"]["recomendado"] == ["firma", "oficina", "personal"], "pasaporte: modos propios")
zonas_pas = [{**z, "pagina": 0} for z in p0["zonas"] if z["tipo"] in ("oficina", "firma", "personal")]
cuerpo, tipo = multipart_varios({"archivo": FIX / "pasaporte.png"},
                                {**campos_dni, "documento": "pasaporte", "con_marca": "false", "registrar": "false",
                                 "zonas": json.dumps(zonas_pas)})
st, copia_pas = peticion("POST", "/api/marca", cuerpo, tipo, crudo=True)
if SALIDA and st == 200:
    (SALIDA / "pasaporte_tapado.jpg").write_bytes(copia_pas)
tmp = Path("/tmp/copia_pas.jpg")
tmp.write_bytes(copia_pas if st == 200 else b"")
cuerpo, tipo = multipart_varios({"archivo": tmp}, {"documento": "pasaporte"})
st, otra = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
quedan = [z["tipo"] for z in otra["paginas"][0]["zonas"]] if st == 200 else ["personal"]
arriba = [z for z in (otra["paginas"][0]["zonas"] if st == 200 else []) if z["tipo"] == "personal" and z["y"] < 0.8]
comprueba(st == 200 and "numero" in quedan and not arriba,
          f"copia del pasaporte: el número de pasaporte se lee; el personal, no ({sorted(quedan)})")
cuerpo, tipo = multipart_varios({"archivo": FIX / "pasaporte.png"}, {"documento": "dni"})
st, mal = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 200 and mal["paginas"][0]["leido"] == "pasaporte", "pasaporte subido como DNI: lo detecta")
cuerpo, tipo = multipart_varios({"archivo": FIX / "pasaporte.png"}, {"documento": "carnet"})
st, _ = peticion("POST", "/api/marca/preparar", cuerpo, tipo)
comprueba(st == 422, "tipo de documento no válido → 422")
# Exportar, vaciar e importar el registro
st, csv_export = peticion("GET", "/api/registro.csv", crudo=True)
refs_antes = sorted(c["ref"] for c in peticion("GET", "/api/registro")[1]["copias"])
for r_ in refs_antes:
    peticion("DELETE", f"/api/registro/{r_}")
tmp_csv = Path("/tmp/registro.csv")
tmp_csv.write_bytes(csv_export)
cuerpo, tipo = multipart(tmp_csv, {})
st, imp = peticion("POST", "/api/registro/importar", cuerpo, tipo)
refs_despues = sorted(c["ref"] for c in peticion("GET", "/api/registro")[1]["copias"])
comprueba(st == 200 and imp["importadas"] == len(refs_antes) > 0 and refs_despues == refs_antes,
          f"importar el CSV exportado restaura el registro ({imp})")
st, imp2 = peticion("POST", "/api/registro/importar", cuerpo, tipo)
comprueba(st == 200 and imp2["importadas"] == 0 and imp2["ya_estaban"] == len(refs_antes), "importar dos veces no duplica")
st, reg = peticion("GET", "/api/registro")
# Las pruebas de marca de agua de arriba también se anotan (registrar es lo predeterminado): se quitan
for c in reg.get("copias", []):
    peticion("DELETE", f"/api/registro/{c['ref']}")
st, reg = peticion("GET", "/api/registro")
comprueba(st == 200 and reg["copias"] == [], "registro vacío al terminar")
st, _ = peticion("GET", "/api/registro", auth=False)
comprueba(st == 401, "registro sin credenciales → 401")

print("\n[Análisis en segundo plano, recientes y reabrir]")
cuerpo, tipo = multipart(FIX / "contrato_con_firma.pdf", {})
st, t = peticion("POST", "/api/documentos", cuerpo, tipo)
comprueba(st == 202 and t["estado"] in ("en_cola", "en_curso"), f"responde al momento ({st})")
doc, fases = t["id"] if st == 202 else "0" * 32, set()
for _ in range(600):
    st, t = peticion("GET", f"/api/tareas/{doc}")
    fases.add(t["fase"]) if st == 200 and t.get("fase") else None
    if st != 200 or t["estado"] not in ("en_cola", "en_curso"):
        break
    time.sleep(0.2)
comprueba(st == 200 and t["estado"] == "listo" and "datos" in fases, f"termina y cuenta por dónde va {sorted(fases)}")
st, d = peticion("GET", f"/api/documentos/{doc}")
comprueba(st == 200 and d["imagenes"] == [2] and "resultado" not in d, f"detecta la imagen de la página 2 {d.get('imagenes') if st == 200 else d}")
dni = next(e["id"] for e in d["entidades"] if e["valor"] == "38291746N")
todos = [e["id"] for e in d["entidades"] if e["marcado"]]


def oculta(seleccion):
    return peticion("POST", f"/api/generar/{doc}", json.dumps({"seleccion": seleccion}).encode(), "application/json")[1]["texto"]


comprueba("38291746N" not in oculta(todos) and "38291746N" in oculta([i for i in todos if i != dni]),
          "desmarcar un dato y repetir lo deja visible")
st, d = peticion("GET", f"/api/documentos/{doc}")
comprueba(st == 200 and "38291746N" in d["resultado"]["texto"] and not next(e for e in d["entidades"] if e["id"] == dni)["marcado"],
          "al reabrirlo están el resultado y lo que se marcó")
st, r = peticion("GET", "/api/documentos")
este = next((x for x in r["documentos"] if x["id"] == doc), {}) if st == 200 else {}
comprueba(este.get("estado") == "listo" and este["caduca"] > time.time(), "sale en recientes con su caducidad")
st, _ = peticion("DELETE", f"/api/documentos/{doc}")
st2, _ = peticion("GET", f"/api/documentos/{doc}")
comprueba((st, st2) == (200, 404), "se borra")
cuerpo, tipo = multipart(FIX / "escaneado_4_paginas.pdf", {})
st, t = peticion("POST", "/api/documentos", cuerpo, tipo)
time.sleep(3)
st, c = peticion("POST", f"/api/tareas/{t['id']}/cancelar")
for _ in range(100):
    _, t2 = peticion("GET", f"/api/tareas/{t['id']}")
    if t2["estado"] not in ("en_cola", "en_curso"):
        break
    time.sleep(0.2)
_, r = peticion("GET", "/api/documentos")
comprueba(c == {"cancelada": True} and t2["estado"] == "cancelada" and not any(x["id"] == t["id"] for x in r["documentos"]),
          "cancelar en pleno OCR no deja nada")
st, _ = peticion("GET", "/api/documentos/" + "0" * 32)
st2, _ = peticion("GET", "/api/documentos/no-valido")
comprueba((st, st2) == (404, 400), "identificadores desconocidos o no válidos")
_, l1 = peticion("GET", "/api/listas")
termino("anadir", "terminos", "Otra Persona", "PERSONA")
st, _ = peticion("PUT", "/api/listas", json.dumps(l1).encode(), "application/json")
_, l2 = peticion("GET", "/api/listas")
comprueba(st == 409 and "Otra Persona" in l2["terminos"], "guardar listas desfasadas no pisa los cambios de otro (409)")
termino("quitar", "terminos", "Otra Persona")

print("\n[Limpieza]")
st, t = peticion("GET", "/api/conversaciones")
comprueba(st == 200 and len(t) == 1 and len(t[0]["documentos"]) == 4, "una conversación con 4 documentos")
for c in t:
    st, _ = peticion("DELETE", f"/api/conversaciones/{c['id']}")
comprueba(st == 200, "borrar conversación")
st, t = peticion("GET", "/api/conversaciones")
comprueba(st == 200 and t == [], "no queda nada")
st, t = peticion("GET", "/api/documentos")
comprueba(st == 200 and t["documentos"] == [] and t["en_marcha"] == [], "tampoco en recientes")

print("\n[Protecciones]")
with urllib.request.urlopen(BASE + "/", timeout=30) as resp:
    cab = resp.headers
comprueba("connect-src 'self'" in cab.get("Content-Security-Policy", "") and cab.get("X-Frame-Options") == "DENY"
          and cab.get("X-Content-Type-Options") == "nosniff" and cab.get("Cache-Control") == "no-store", "cabeceras de seguridad")
# Va lo último: deja bloqueada la dirección de esta prueba durante 15 minutos
codigos = [acceso(USER, "mala" * 4, False)[0] for _ in range(11)]
comprueba(codigos[-1] == 429 and acceso(USER, CLAVE, False)[0] == 429, f"tras 10 fallos no entra ni la contraseña correcta {codigos}")
comprueba(con_cookie("/api/listas", cookie)[0] == 200, "las sesiones ya abiertas siguen funcionando")

print(f"\n{'TODO CORRECTO' if not fallos else f'{len(fallos)} FALLO(S)'}")
sys.exit(1 if fallos else 0)
