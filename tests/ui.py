"""Prueba de pantalla: recorre la app en un móvil simulado, con gestos táctiles y documentos ficticios.

Uso: python3 tests/ui.py http://127.0.0.1:8010 usuario contraseña [carpeta para las capturas]
Necesita playwright (con chromium) y pillow. La ejecuta GitHub Actions contra la imagen antes de publicarla.
"""
import io
import json
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

BASE, USUARIO, CLAVE = sys.argv[1:4]
SALIDA = Path(sys.argv[4]) if len(sys.argv) > 4 else None
FIX = Path(__file__).parent / "fixtures"
fallos: list[str] = []


def comprueba(cond, texto):
    print(("  OK   " if cond else "  FALLO ") + texto, flush=True)
    if not cond:
        fallos.append(texto)
        print(f"::error title=pantallas::{texto[:900]}")


class Movil:
    def __init__(self, navegador, contexto=None):
        self.cx = contexto or navegador.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                                    has_touch=True, is_mobile=True, locale="es-ES", accept_downloads=True)
        self.pg = self.cx.new_page()
        self.pg.set_default_timeout(30_000)
        self.pg.on("pageerror", lambda e: comprueba(False, f"error de JavaScript: {e}"))
        self.pg.on("console", lambda m: comprueba(False, f"bloqueado por la política de seguridad: {m.text}")
                   if "Content Security Policy" in m.text else None)
        self.preguntas, self.responde = [], True
        self.pg.on("dialog", self._dialogo)
        self.cdp = self.cx.new_cdp_session(self.pg)

    def _dialogo(self, d):
        self.preguntas.append((d.type, d.message))
        d.accept() if self.responde else d.dismiss()

    def js(self, codigo):
        return self.pg.evaluate(codigo)

    def espera(self, condicion, timeout=30_000):
        """Como wait_for_function, que no se puede usar: evalúa código y la política de seguridad de la app lo impide."""
        fin = time.time() + timeout / 1000
        while time.time() < fin:
            try:
                if self.pg.evaluate(f"!!({condicion})"):
                    return
            except Exception as e:      # la página se está recargando
                if "context" not in str(e) and "navigat" not in str(e):
                    raise
            time.sleep(0.05)
        raise TimeoutError(f"no se ha cumplido a tiempo: {condicion}")

    def foto(self, nombre, **k):
        if SALIDA:
            self.pg.screenshot(path=str(SALIDA / f"pantalla_{nombre}.png"), **k)

    def toca(self, tipo, puntos):
        self.cdp.send("Input.dispatchTouchEvent", {"type": tipo, "touchPoints": [
            {"x": x, "y": y, "id": i} for i, (x, y) in enumerate(puntos)]})

    def arrastra(self, a, b, captura=None):
        self.toca("touchStart", [a])
        for k in range(1, 9):
            self.toca("touchMove", [(a[0] + (b[0] - a[0]) * k / 8, a[1] + (b[1] - a[1]) * k / 8)])
            self.pg.wait_for_timeout(15)
        if captura:
            self.foto(captura)
        self.toca("touchEnd", [])
        self.pg.wait_for_timeout(80)

    def visible(self, sel):
        self.pg.wait_for_selector(f"{sel}:not(.oculto)", timeout=60_000)

    def en_pantalla(self, sel):
        c = self.pg.locator(sel).bounding_box()
        return bool(c) and c["y"] < 844 and c["y"] + c["height"] > 0

    def entra(self):
        self.pg.goto(BASE + "/")
        self.pg.fill("#u", USUARIO)
        self.pg.fill("#c", CLAVE)
        self.pg.click("#b")
        self.visible("#p-doc")

    def sube(self, nombre):
        self.pg.set_input_files("#archivo", str(FIX / nombre))
        self.pg.click("#b-analizar")


def prueba_documento(m: Movil):
    pg, js = m.pg, m.js
    print("\n[Documento: progreso, revisión y resultado]")
    m.foto("01_documento")
    m.sube("contrato_con_firma.pdf")
    m.visible("#progreso")
    comprueba(True, "muestra el progreso y se puede cancelar")
    m.espera("job !== null", timeout=300_000)
    m.visible("#s-revisar")
    comprueba(js("location.hash") == "#doc-" + js("job"), "la dirección recuerda el documento abierto")
    dni = js("entidades.find(e => e.valor === '38291746N')?.id ?? null")
    comprueba(dni is not None and js("entidades.length") >= 3, f"datos encontrados: {js('entidades.length')}")

    js(f"cambiar({dni}, false)")
    js("anadidos.push({valor: 'Baker Street', tipo: 'LUGAR'}); pintarPrevia(); guardaRevision()")
    pg.wait_for_timeout(1300)
    pg.reload()
    m.espera("job !== null")
    comprueba(js(f"entidades.find(e => e.id === {dni}).marcado") is False and js("anadidos[0]?.valor") == "Baker Street",
              "al recargar se conserva lo que habías marcado y añadido")
    js(f"cambiar({dni}, true)")

    ruta = "**/api/generar/*"
    pg.route(ruta, lambda r: r.fulfill(status=500, body='{"detail":"fallo simulado"}'))
    pg.locator("#b-generar").scroll_into_view_if_needed()
    pg.click("#b-generar")
    pg.wait_for_selector("#m-revisar .msg")
    comprueba(m.en_pantalla("#m-revisar") and "fallo simulado" in pg.inner_text("#m-revisar"),
              "si falla «Ocultar datos», el error se ve junto al botón")
    pg.unroute(ruta)

    pg.click("#b-generar")
    m.visible("#s-resultado")
    texto = js("textoSalida")
    comprueba("38291746N" not in texto and "Baker Street" not in texto and "[DNI_" in texto, "texto con los datos ocultos")
    aviso = pg.inner_text("#m-imagenes")
    comprueba("la página 2" in aviso and "imágenes" in aviso, f"avisa de la firma escaneada de la página 2 («{aviso[:60]}…»)")
    m.foto("02_resultado", full_page=True)

    print("\n[Volver más tarde: poner los nombres en la respuesta]")
    marcador = js("docAbierto && textoSalida.match(/\\[DNI_\\d+\\]/)[0]")
    pg.reload()
    m.visible("#s-resultado")
    pg.click("#restaurar summary")
    pg.fill("#respuesta", f"El titular es {marcador}.")
    pg.get_by_role("button", name="Poner los nombres").click()
    m.visible("#restaurado")
    comprueba(marcador not in pg.inner_text("#restaurado") and pg.inner_text("#restaurado").startswith("El titular es "),
              "tras recargar, todavía se pueden volver a poner los nombres")

    js(f"cambiar({dni}, false)")
    pg.locator("#b-generar").scroll_into_view_if_needed()
    pg.click("#b-generar")
    m.espera("textoSalida.includes('38291746N')")
    comprueba(True, "desmarcar un dato y repetir lo deja visible")

    print("\n[Documentos recientes y borrado]")
    pg.get_by_role("button", name="Anonimizar otro documento").click()
    m.visible("#s-recientes")
    comprueba(js("location.hash") == "" and "contrato_con_firma.pdf" in pg.inner_text("#recientes")
              and "listo para copiar" in pg.inner_text("#recientes") and "se borra en" in pg.inner_text("#recientes"),
              "el documento sale en «Documentos recientes», con su caducidad")
    m.foto("03_recientes", full_page=True)
    pg.locator(".reciente", has_text="contrato_con_firma.pdf").first.get_by_text("Abrir").click()
    m.visible("#s-resultado")
    comprueba(js("docAbierto.nombre") == "contrato_con_firma.pdf", "se vuelve a abrir desde la lista")

    ruta = "**/api/conversaciones/*"
    pg.route(ruta, lambda r: r.fulfill(status=500, body='{"detail":"disco en solo lectura"}'))
    pg.locator("#b-terminar").scroll_into_view_if_needed()
    pg.click("#b-terminar")
    pg.wait_for_selector("#m-terminar .msg")
    comprueba("No se ha borrado" in pg.inner_text("#m-terminar") and js("job !== null"),
              "si el borrado falla, lo dice (y no «Borrado del NAS»)")
    pg.unroute(ruta)
    este = js("job")
    pg.click("#b-terminar")
    m.espera("job === null")
    m.espera(f"!recientes.documentos.some(d => d.id === '{este}')")
    comprueba("Borrado del NAS" in pg.inner_text("#m-analizar"), "«Terminar y borrar» lo quita del NAS y de la lista")


def prueba_segundo_plano(m: Movil):
    pg, js = m.pg, m.js
    print("\n[Escaneado largo: segundo plano, cola y cancelar]")
    m.sube("escaneado_4_paginas.pdf")
    m.espera("siguiendo !== null")
    m.espera("/\\(\\d de 4\\)/.test($('pr-titulo').textContent)", timeout=120_000)
    comprueba(True, f"progreso por páginas: «{pg.inner_text('#pr-titulo')}»")
    m.foto("04_progreso")
    primero = js("siguiendo")
    pg.reload()
    m.espera("siguiendo !== null || job !== null")
    comprueba(js("siguiendo || job") == primero, "recargar a medias no pierde el análisis")

    otro = Movil(None, m.cx)          # la misma cuenta en otra pestaña, como haría tu pareja
    otro.pg.goto(BASE + "/")
    otro.espera("recientes.en_marcha.length + recientes.documentos.length > 0")
    comprueba("escaneado_4_paginas.pdf" in otro.pg.inner_text("#recientes"), "desde otro dispositivo se ve en marcha")
    otro.sube("contrato_digital.pdf")
    otro.espera("siguiendo !== null || job !== null")
    segundo = otro.js("siguiendo || job")
    if js("siguiendo"):
        otro.espera("/^En cola/.test($('pr-titulo').textContent) || job !== null")
        comprueba(True, f"el segundo espera su turno: «{otro.pg.inner_text('#pr-titulo')}»")
        pg.click("#b-cancelar")
        m.espera("siguiendo === null", timeout=60_000)
        comprueba("Cancelado" in pg.inner_text("#m-analizar"), "se puede cancelar")
    otro.espera("job !== null", timeout=300_000)
    comprueba(otro.js("job") == segundo, "y después se analiza el que esperaba")
    ids = js("api('/api/documentos').then(d => d.documentos.map(x => x.id))")
    comprueba(primero not in ids and segundo in ids, "del cancelado no queda nada en el NAS")
    otro.js("reiniciar()")
    otro.responde = False
    esta = f"recientes.documentos.some(d => d.id === '{segundo}')"
    otro.espera(esta)
    borrar = otro.pg.locator(f".reciente .btn[onclick*=\"borrarDocumento('{segundo}')\"]")
    borrar.click()
    otro.pg.wait_for_timeout(300)
    comprueba(len(otro.preguntas) == 1 and otro.js(esta), "antes de borrar, pregunta")
    otro.responde = True
    borrar.click()
    otro.espera(f"!{esta}")
    comprueba(True, "borrar desde la lista")
    otro.pg.close()


def prueba_listas(m: Movil):
    pg, js = m.pg, m.js
    print("\n[Listas]")
    pg.click("#t-list")
    m.espera("listasBase !== null")
    original = js("({...listasBase})")
    pg.fill("#l-terminos", original["terminos"] + "Persona Mía;PERSONA\n")
    comprueba("sin guardar" in pg.inner_text("#e-listas") and pg.locator("#punto-listas").is_visible(), "avisa de los cambios sin guardar")
    pg.click("#t-doc")
    pg.click("#t-list")
    pg.wait_for_timeout(400)
    comprueba("Persona Mía" in js("$('l-terminos').value"), "cambiar de pestaña no pierde lo escrito")
    js("guardaTermino('terminos', 'Persona Suya', 'PERSONA')")      # mientras tanto, desde otro dispositivo
    pg.wait_for_timeout(300)
    pg.click("#b-listas")
    pg.wait_for_selector("#m-list .msg")
    guardado = js("api('/api/listas')")["terminos"]
    comprueba("Persona Mía;PERSONA" in guardado and "Persona Suya;PERSONA" in guardado and "juntado" in pg.inner_text("#m-list"),
              "si otra persona las cambió a la vez, se juntan los dos cambios")
    comprueba(not js("listasSucias()") and not pg.locator("#punto-listas").is_visible(), "tras guardar, sin cambios pendientes")
    m.foto("05_listas")
    js(f"api('/api/listas', {{method: 'PUT', headers: {{'Content-Type': 'application/json'}}, body: {json.dumps(json.dumps(original))}.replace(/\"version\":\\s*\"[^\"]*\"/, '\"version\":\"\"')}})")


def zonas(m, i=0):
    return m.js(f"caras[{i}].zonas.map(z => ({{t: z.tipo, a: !!z.auto, x: z.x, y: z.y, w: z.w, h: z.h}}))")


def cerca(a, b, tol=0.004):
    return all(abs(a[k] - b[k]) < tol for k in "xywh")


def prueba_dni(m: Movil):
    pg, js = m.pg, m.js
    termina = lambda: m.espera("!buscando()", timeout=90_000)  # noqa: E731
    print("\n[Copia DNI: encuadrar]")
    pg.click("#t-marca")
    pg.set_input_files("#archivo-marca", str(FIX / "dni_foto.jpg"))
    pg.set_input_files("#archivo-reverso", str(FIX / "dni_reverso.png"))
    pg.click("#b-preparar")
    m.visible("#ms-encuadre")
    pg.wait_for_timeout(300)
    comprueba(js("!!caras[0].contorno"), "encuentra el contorno de la foto")
    antes = js("JSON.stringify(caras[0].esquinas)")
    c = pg.locator('.enc-punta[data-punta="2"]').bounding_box()
    centro = (c["x"] + 24, c["y"] + 24)
    m.arrastra(centro, (centro[0] - 40, centro[1] - 30), captura="06_encuadre")
    comprueba(js("JSON.stringify(caras[0].esquinas)") != antes, "las esquinas se arrastran con el dedo")
    pg.click("#b-redetectar")
    comprueba(js("JSON.stringify(caras[0].esquinas)") == antes, "se puede volver al contorno detectado")
    pg.click("#b-recortar")
    m.espera("caraEnc === 1")
    pg.wait_for_timeout(300)
    pg.click("#b-sin-recorte")
    m.visible("#ms-entrega")
    pg.fill("#m-dest", "Inmobiliaria Prueba")
    pg.fill("#m-fin", "Alquiler")
    pg.click("#b-entrega")
    m.visible("#ms-tapar")

    print("\n[Copia DNI: tapar]")
    if js("buscando()"):
        comprueba(pg.locator("#b-marca").is_disabled(), "mientras busca no deja generar la copia")
    termina()
    pg.wait_for_timeout(200)
    comprueba({z["t"] for z in zonas(m)} == {"soporte", "firma"}
              and {z["t"] for z in zonas(m, 1)} == {"soporte", "equipo", "padres"}, "propone todo lo de «Recomendado»")
    m.foto("07_tapar", full_page=True)
    js("document.querySelector('#visor').scrollIntoView({block: 'center'})")
    c = pg.locator("#ed-zonas .zona-tapar").first.bounding_box()
    a = (c["x"] + c["width"] / 2, c["y"] + c["height"] / 2)
    m.arrastra(a, (a[0] - 30, a[1] + 12))
    movida = [z for z in zonas(m) if not z["a"]]
    comprueba(len(movida) == 1, "un recuadro se mueve con el dedo")
    js("eligeModo('minimo'); eligeModo('recomendado')")
    comprueba(len([z for z in zonas(m) if z["t"] == movida[0]["t"]]) == 1, "cambiar de modo no duplica el que has movido")
    n1 = len(zonas(m, 1))
    js("girarCara(1)")
    m.espera("caras[0].giro === 90")
    comprueba(pg.locator("#b-marca").is_disabled(), "al girar vuelve a buscar, y mientras tanto no deja generar")
    js("girarCara(-1)")
    m.espera("caras[0].giro === 0")
    termina()
    ahora = [z for z in zonas(m) if not z["a"]]
    comprueba(len(ahora) == 1 and cerca(ahora[0], movida[0]) and len(zonas(m, 1)) == n1,
              "girar y volver no pierde ni duplica recuadros")
    pg.click("#at-domicilio")
    comprueba(any(z["t"] == "domicilio" for z in zonas(m, 1)), "atajo «Domicilio»")
    pg.click("#b-deshacer")
    comprueba(not any(z["t"] == "domicilio" for z in zonas(m, 1)), "«Deshacer»")

    js("verCara(0)")
    n = len(zonas(m))
    pg.get_by_text("Tapar otra parte", exact=True).click()
    pg.wait_for_timeout(250)
    c = pg.locator("#lienzo").bounding_box()
    x, y = c["x"] + c["width"] / 2, c["y"] + c["height"] / 2
    m.toca("touchStart", [(x - 30, y)])
    m.toca("touchMove", [(x - 38, y)])
    m.toca("touchStart", [(x - 38, y), (x + 38, y)])
    for k in range(1, 9):
        m.toca("touchMove", [(x - 38 - k * 8, y), (x + 38 + k * 8, y)])
        pg.wait_for_timeout(15)
    m.toca("touchEnd", [])
    pg.wait_for_timeout(100)
    comprueba(js("enfoque.z") > 2 and len(zonas(m)) == n, f"dos dedos amplían ({js('enfoque.z'):.1f}×) sin dejar recuadros sueltos")
    m.arrastra((x - 90, y - 60), (x + 80, y + 50), captura="08_dibujar")
    comprueba(len(zonas(m)) == n + 1, "se dibuja un recuadro con el dedo")
    pg.get_by_text("Listo", exact=True).click()

    print("\n[Copia DNI: resultado y registro]")
    tapadas = zonas(m)
    js("$('m-con-marca').click()")
    pg.click("#b-marca")
    m.visible("#ms-resultado")
    with pg.expect_download() as bajada:
        pg.click("#d-marca")
    im = Image.open(io.BytesIO(Path(bajada.value.path()).read_bytes())).convert("L")
    alto = round(im.width * js("caras[0].h / caras[0].w"))
    negro = all(im.crop((int((z["x"] + .006) * im.width), int((z["y"] + .009) * alto),
                         int((z["x"] + z["w"] - .006) * im.width), int((z["y"] + z["h"] - .009) * alto))).getextrema()[1] < 40
                for z in tapadas)
    comprueba(negro, "la copia sale en negro justo donde se veía")
    pg.get_by_text("Ver el registro").click()
    m.espera("copias.some(c => c.destinatario === 'Inmobiliaria Prueba')")
    m.foto("09_registro")
    comprueba(True, "la entrega queda en el registro")
    js("Promise.all(copias.filter(c => c.destinatario === 'Inmobiliaria Prueba').map(c => api('/api/registro/' + c.ref, {method: 'DELETE'})))")
    pg.click("#v-nueva")
    js("otraMarca()")


def prueba_pasaporte(m: Movil):
    pg, js = m.pg, m.js
    print("\n[Pasaporte]")
    pg.set_input_files("#archivo-marca", str(FIX / "pasaporte.png"))
    pg.click("#b-preparar")
    m.visible("#ms-encuadre")
    pg.click("#b-sin-recorte")
    m.visible("#ms-entrega")
    pg.fill("#m-dest", "Aerolínea Prueba")
    pg.fill("#m-fin", "Viaje")
    pg.click("#b-entrega")
    m.espera("!buscando()", timeout=90_000)
    pg.get_by_text("Cambiar a pasaporte").click()
    m.espera("tipoDoc === 'pasaporte' && caras.length > 0")
    m.visible("#ms-encuadre")
    comprueba(js("$('m-dest').value") == "Aerolínea Prueba", "avisa de que es un pasaporte y cambia sin perder la entrega")
    pg.click("#b-sin-recorte")
    m.visible("#ms-entrega")
    pg.click("#b-entrega")
    m.espera("!buscando()", timeout=90_000)
    pg.wait_for_timeout(200)
    t = sorted(z["t"] for z in zonas(m))
    comprueba(t == ["firma", "oficina", "personal", "personal"], f"tapa la oficina, la firma y el número personal en los dos sitios {t}")
    m.foto("10_pasaporte", full_page=True)
    js("otraMarca(); eligeDocumento('dni')")


t0 = time.time()
if SALIDA:
    SALIDA.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    nav = p.chromium.launch()
    movil = Movil(nav)
    print("[Acceso]")
    movil.entra()
    comprueba(movil.pg.locator("h1").count() == 1 and movil.pg.locator("main").count() == 1, "entra con usuario y contraseña")
    for prueba in (prueba_documento, prueba_segundo_plano, prueba_listas, prueba_dni, prueba_pasaporte):
        try:
            prueba(movil)
        except Exception as e:
            movil.foto(f"error_{prueba.__name__}", full_page=True)
            comprueba(False, f"{prueba.__name__}: {str(e).splitlines()[0]}")
            movil.pg.goto(BASE + "/")
    nav.close()
print(f"\n{'TODO CORRECTO' if not fallos else f'{len(fallos)} FALLO(S)'} en {time.time() - t0:.0f} s")
sys.exit(bool(fallos))
