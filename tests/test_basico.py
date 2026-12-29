"""Tests de la lógica pura (no requieren Presidio, spaCy ni PyMuPDF).

Ejecutar:  python3 -m pytest tests   (o)   python3 tests/test_basico.py
"""
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import almacen, encuadre, freno, jpeg, marca, registro, reglas, seudo, tareas  # noqa: E402
from scripts import revisa_librerias  # noqa: E402


def _busca(entidad, texto):
    out = []
    for _, rx, _, flags in reglas.PATRONES[entidad]:
        f = flags if flags is not None else (re.IGNORECASE | re.MULTILINE)
        out += [m.group(0) for m in re.finditer(rx, texto, f)]
    return out


def test_dni():
    assert reglas.valida_dni("12345678Z")
    assert reglas.valida_dni("12.345.678-Z")
    assert reglas.valida_dni("12345678z")
    assert not reglas.valida_dni("12345678A")
    assert _busca("ES_DNI", "DNI: 12.345.678-Z, tel") == ["12.345.678-Z"]


def test_nie():
    assert reglas.valida_nie("X1234567L")
    assert reglas.valida_nie("Y-1234567-X")
    assert not reglas.valida_nie("X1234567A")


def test_nss():
    # 28/12345678/xx -> 2812345678 % 97
    dc = 2812345678 % 97
    assert reglas.valida_nss(f"28/12345678/{dc:02d}")
    assert not reglas.valida_nss(f"28/12345678/{(dc + 1) % 97:02d}")
    # número < 10^7: regla especial
    dc2 = (8 * 10_000_000 + 1234567) % 97
    assert reglas.valida_nss(f"08 01234567 {dc2:02d}")


def test_matricula_y_direccion():
    assert _busca("ES_MATRICULA", "Vehículo 1234 BCD y año 2024 del") == ["1234 BCD"]
    d = _busca("ES_DIRECCION", "Domicilio: C/ Mayor 12, 3º B\n28001 Madrid")
    assert d and d[0].startswith("C/ Mayor 12"), d
    d = _busca("ES_DIRECCION", "vive en Avenida de la Constitución, nº 45")
    assert d and "45" in d[0], d
    d = _busca("ES_DIRECCION", "Adreça: Carrer de Balmes, 45, 2n 1a, Barcelona")
    assert d and d[0].startswith("Carrer de Balmes, 45"), d
    d = _busca("ES_DIRECCION", "a la Plaça Major s/n de Vic")
    assert d and d[0].endswith("s/n"), d
    d = _busca("ES_DIRECCION", "He lives at 221B Baker Street, London")
    assert d == ["221B Baker Street"], d
    assert _busca("ES_DIRECCION", "The meeting is on 12 March") == []


def test_cups_catastro_referencias():
    assert _busca("ES_CUPS", "CUPS: ES0031408123456789HH.") == ["ES0031408123456789HH"]
    assert _busca("ES_CUPS", "CUPS ES 0031 4081 2345 6789 HH 0F") == ["ES 0031 4081 2345 6789 HH 0F"]
    assert _busca("ES_CATASTRO", "Ref. catastral 9872023VH5797S0001WX") == ["9872023VH5797S0001WX"]
    assert _busca("ES_CATASTRO", "rústica 13077A018000390000FP") == ["13077A018000390000FP"]
    assert "01/04/2025" not in _busca("ES_REFERENCIA", "contrato desde el 01/04/2025")
    assert "POL2024-0098765" in _busca("ES_REFERENCIA", "Nº de póliza: POL2024-0098765")
    assert "PUFE0123456789" in _busca("ES_SANITARIO", "CIP: PUFE0123456789")
    try:
        import stdnum  # noqa: F401  (en la CI se instala; en local puede no estar)
    except ImportError:
        print("   (python-stdnum no instalado: se omite la validación de CUPS/catastro)")
        return
    assert reglas.valida_cups("ES0031408123456789HH") is True
    assert reglas.valida_cups("ES0031408123456789HA") is False
    # Ejemplos oficiales de la web del Catastro
    assert reglas.valida_catastro("9872023VH5797S0001WX") is True
    assert reglas.valida_catastro("13077A018000390000FP") in (True, None)   # rústica: no se descarta
    assert reglas.valida_catastro("9872023VH5797S0001WA") is None          # depende del contexto


def test_email():
    assert _busca("EMAIL_ADDRESS", "Escribe a ana.ruiz+nas@correo.ejemplo.es.") == ["ana.ruiz+nas@correo.ejemplo.es"]


def test_quita_tratamiento():
    assert reglas.quita_tratamiento("D. Jordi Puig Ferrer") == "Jordi Puig Ferrer"
    assert reglas.quita_tratamiento("Dña. Laura Martínez") == "Laura Martínez"
    assert reglas.quita_tratamiento("Sr. D. Juan Gil") == "Juan Gil"
    assert reglas.quita_tratamiento("Mrs. Emily Clarke") == "Emily Clarke"
    assert reglas.quita_tratamiento("la senyora Montserrat Vilaró") == "Montserrat Vilaró"
    assert reglas.quita_tratamiento("Daniel Ruiz") == "Daniel Ruiz"      # «D» sin punto + palabra no
    assert reglas.quita_tratamiento("Dolores Fuertes") == "Dolores Fuertes"
    assert reglas.es_solo_tratamiento("Dña") and reglas.es_solo_tratamiento("Mr.")
    assert not reglas.es_solo_tratamiento("Dolores")


def test_limpia_valor_evita_sobredeteccion():
    lv = reglas.limpia_valor
    assert lv("ES", "LOCATION") is None and lv("En", "PERSON") is None and lv("es", "DATO") is None
    assert lv("Total", "ORGANIZATION") is None and lv("Al", "PERSON") is None
    assert lv("En Barcelona", "LOCATION") == "Barcelona"
    assert lv("de Madrid", "LOCATION") == "Madrid"
    assert lv("la Generalitat", "ORGANIZATION") == "Generalitat"
    assert lv("D. Jordi Puig", "PERSON") == "Jordi Puig"
    assert lv("Ana", "PERSON") == "Ana"
    assert lv("12345678Z", "ES_DNI") == "12345678Z"


def test_mayusculas_y_nombres_por_etiqueta():
    t = "TITULAR: MARÍA LÓPEZ DE LA FUENTE\nImporte total 12,00"
    n = reglas.normaliza_mayusculas(t)
    assert n.startswith("Titular: María López de la Fuente") and len(n) == len(t)
    assert n.split("\n")[1] == "Importe total 12,00"          # líneas normales intactas
    p = reglas.personas_por_etiqueta("TITULAR: MARÍA LÓPEZ GARCÍA\nCliente: Jordi Puig Ferrer, DNI 1\n"
                                     "Fdo.: Laura Martínez\nel cliente debe pagar a tiempo")
    assert p == ["MARÍA LÓPEZ GARCÍA", "Jordi Puig Ferrer", "Laura Martínez"], p


def test_direcciones_de_factura():
    d = _busca("ES_DIRECCION", "Dirección: CL MAYOR 12 2 B\n28013 MADRID\nMide 30 cm de ancho 12\n"
                               "C/ Pez 3, Esc. A, Pta 2\nImporte 12000 Euros")
    assert "CL MAYOR 12 2 B" in d and "28013 MADRID" in d and "C/ Pez 3, Esc. A, Pta 2" in d, d
    assert not any("cm" in x or "Euros" in x for x in d), d


def test_direccion_con_poblacion_y_cp():
    for texto, esperado in [
        ("Vive en calle del prado 13, Madrid 04123. Teléfono", "calle del prado 13, Madrid 04123"),
        ("Domicilio: C/ Mayor 5, 2º B, 08001 Barcelona.", "C/ Mayor 5, 2º B, 08001 Barcelona"),
        ("Carrer de Balmes 45, Sant Cugat del Vallès, 08173", "Carrer de Balmes 45, Sant Cugat del Vallès, 08173"),
    ]:
        d = _busca("ES_DIRECCION", texto)
        assert esperado in d, (texto, d)
    # No se come lo que sigue si no hay código postal, ni importes
    d = _busca("ES_DIRECCION", "Calle Mayor 3, Juan Pérez firmó. Avda. Diagonal 100, Total 28000")
    assert "Calle Mayor 3" in d and "Avda. Diagonal 100" in d, d
    assert not any("Juan" in x or "Total" in x for x in d), d


def test_tipo_desde():
    assert reglas.tipo_desde("PERSONA") == "PERSON"
    assert reglas.tipo_desde("person") == "PERSON"
    assert reglas.tipo_desde("") == "DATO"
    assert reglas.tipo_desde("XYZ") == "DATO"


def test_seudonimizacion_ida_y_vuelta():
    texto = ("Contrato entre Juan Pérez García (DNI 12345678Z) y JUAN PÉREZ\nGARCÍA.\n"
             "Contacto: juan@ejemplo.es. Testigo: Ana Ruiz.")
    items = [
        {"valor": "Ana Ruiz", "tipo": "PERSON"},
        {"valor": "Juan Pérez García", "tipo": "PERSON"},
        {"valor": "12345678Z", "tipo": "ES_DNI"},
        {"valor": "juan@ejemplo.es", "tipo": "EMAIL_ADDRESS"},
        {"valor": "no aparece", "tipo": "PERSON"},
    ]
    mapa = seudo.construye_mapa(texto, items)
    marc = {e["valor"]: e["marcador"] for e in mapa}
    assert marc["Juan Pérez García"] == "PERSONA_1"  # primera aparición
    assert marc["Ana Ruiz"] == "PERSONA_2"
    assert "no aparece" not in marc
    assert next(e for e in mapa if e["marcador"] == "PERSONA_1")["apariciones"] == 2

    anon = seudo.aplica(texto, mapa)
    assert "Pérez" not in anon and "PÉREZ" not in anon and "12345678Z" not in anon
    assert anon.count("[PERSONA_1]") == 2
    assert seudo.residuales(anon, mapa) == []

    respuesta = "El firmante [PERSONA_1] (DNI_1) y PERSONA_2 acuerdan… [PERSONA_9]"
    rest, desconocidos = seudo.restaura(respuesta, mapa)
    assert "Juan Pérez García" in rest and "12345678Z" in rest and "Ana Ruiz" in rest
    assert desconocidos == ["PERSONA_9"]


def test_conversacion_comparte_marcadores():
    doc1 = "Contrato de Ana Ruiz con Pedro Gil, DNI 12345678Z."
    mapa1 = seudo.construye_mapa(doc1, [
        {"valor": "Ana Ruiz", "tipo": "PERSON"}, {"valor": "Pedro Gil", "tipo": "PERSON"},
        {"valor": "12345678Z", "tipo": "ES_DNI"}])
    doc2 = "Factura a nombre de Luis Mora. Pagador: Pedro Gil."
    mapa2 = seudo.construye_mapa(doc2, [{"valor": "Luis Mora", "tipo": "PERSON"},
                                        {"valor": "Pedro Gil", "tipo": "PERSON"}], previo=mapa1)
    m = {e["valor"]: e["marcador"] for e in mapa2}
    assert m["Ana Ruiz"] == "PERSONA_1" and m["Pedro Gil"] == "PERSONA_2"   # se conservan
    assert m["Luis Mora"] == "PERSONA_3"                                     # continúa la numeración
    assert m["12345678Z"] == "DNI_1"
    anon2 = seudo.aplica(doc2, mapa2)
    assert anon2 == "Factura a nombre de [PERSONA_3]. Pagador: [PERSONA_2]."
    rest, _ = seudo.restaura("[PERSONA_1] y [PERSONA_3]", mapa2)
    assert rest == "Ana Ruiz y Luis Mora"


def test_no_toca_palabras_parciales():
    mapa = seudo.construye_mapa("Ana y Anabel", [{"valor": "Ana", "tipo": "PERSON"}])
    assert seudo.aplica("Ana y Anabel", mapa) == "[PERSONA_1] y Anabel"


POLIZA = """4 . 11 ASISTENCIA EN EL HOGAR A. Definiciones A.1. Asegurado. Las definiciones aplicables.
ROBO A. Robo A.1. Robo y daños por robo. D. Duración El seguro se estipula por un período; la duración es anual.
E. Formas de seguro y otras formas. E. Ámbito temporal y territorial: el ámbito es España. E. Solicitud Todos los servicios. Tras la solicitud, con confidencialidad.
el cónyuge, ascendientes o descendientes del Asegurado, un abogado. El Asegurador pagará.
B.6. Hotel, Restaurante, Lavandería. Daños en conducciones privativas. - Televisores y vídeos.
SITUACIÓN DE LA VIVIENDA: la vivienda asegurada y su situación. Sustitución de cerraduras; la sustitución.
Tapicería y la tapicería. El seguro de hotel y restaurante. Televisor y televisores.
Tomador: Pilar Vega Ruiz, calle Mayor 3, Madrid. Atención: Sr. Guerra. Actos de guerra.
Firmado en Barcelona por Juan García López."""


def _limpio_y_comun(valor, tipo="PERSON"):
    v = reglas.limpia_valor(valor, tipo)
    return v is None or reglas.parece_nombre_comun(v, reglas.palabras_en_minuscula(POLIZA))


def test_descarta_titulos_funciones_y_palabras_comunes():
    for falso in ["A. Definiciones", "A. Robo", "Duración El", "E. Formas", "E. Ámbito", "E. Solicitud Todos",
                  "el Asegurado", "El Asegurador", "abogado", "ascendientes o descendientes",
                  "E. Confidencialidad El Asegurador"]:
        assert _limpio_y_comun(falso), falso
    for falso in ["Restaurante", "privativas", "Televisores", "SITUACIÓN DE LA VIVIENDA", "Sustitución", "Tapicería"]:
        assert _limpio_y_comun(falso, "LOCATION"), falso


def test_conserva_nombres_y_lugares_reales():
    for real in ["Pilar Vega Ruiz", "Juan García López", "J. García", "Pilar"]:
        assert not _limpio_y_comun(real), real
    for real in ["Madrid", "Barcelona"]:
        assert not _limpio_y_comun(real, "LOCATION"), real
    # Sin tratamiento, «Guerra» suelto se confundiría con «actos de guerra»; está en NOMBRES_AMBIGUOS
    assert not _limpio_y_comun("Guerra")


def test_quita_funcionales_al_final():
    assert reglas.limpia_valor("Duración El", "PERSON") == "Duración"
    assert reglas.limpia_valor("Ana Ruiz y", "PERSON") == "Ana Ruiz"


def _seg(marca, cuerpo):
    return bytes((0xFF, marca)) + (len(cuerpo) + 2).to_bytes(2, "big") + cuerpo


def test_jpeg_sin_metadatos():
    exif = _seg(0xE1, b"Exif\x00\x00GPS 40.4168N Laura")
    xmp = _seg(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>Laura</x:xmpmeta>")
    iptc = _seg(0xED, b"Photoshop 3.0\x00Laura")
    com = _seg(0xFE, b"Laura")
    jfif = _seg(0xE0, b"JFIF\x00\x01\x01")
    icc = _seg(0xE2, b"ICC_PROFILE\x00\x01\x01perfil")
    adobe = _seg(0xEE, b"Adobe\x00\x64")
    dqt = _seg(0xDB, b"\x00" + bytes(64))
    datos_imagen = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x12\x34\xff\x00\x56\xff\xd9"
    original = b"\xff\xd8" + jfif + exif + icc + xmp + iptc + com + adobe + dqt + datos_imagen
    limpio = jpeg.sin_metadatos(original)
    assert b"Laura" not in limpio and b"GPS" not in limpio
    assert limpio == b"\xff\xd8" + jfif + icc + adobe + dqt + datos_imagen
    assert jpeg.sin_metadatos(limpio) == limpio
    # Lo que no es un JPEG bien formado se devuelve sin tocar
    assert jpeg.sin_metadatos(b"no es jpeg") == b"no es jpeg"
    roto = b"\xff\xd8" + exif[:6]
    assert jpeg.sin_metadatos(roto) == roto


def test_marca_texto():
    assert marca.fecha_es("2026-12-20") == "20/12/2026"
    assert marca.fecha_es("5/1/2027") == "05/01/2027"
    for mala in ("", "2026-02-30", "20-12-2026", "hoy"):
        try:
            marca.fecha_es(mala)
            raise AssertionError(f"fecha aceptada: {mala!r}")
        except marca.ErrorMarca:
            pass
    t = marca.texto_marca("  Inmobiliaria   Puig i Fills ", "Contrato de alquiler", "2026-12-20")
    assert t == "SOLO PARA: Inmobiliaria Puig i Fills · FINALIDAD: Contrato de alquiler · 20/12/2026"
    assert "Gestoría Núñez" in marca.texto_marca("Gestoría Núñez", "Renta 2026", "2026-12-20")
    for dest, fin in (("", "Alquiler"), ("X", "Alquiler"), ("Banco", "A" * 81), ("Banco 😀", "Alquiler"),
                      ("Ban\x00co", "Alquiler")):
        try:
            marca.texto_marca(dest, fin, "2026-12-20")
            raise AssertionError(f"aceptado: {dest!r}, {fin!r}")
        except marca.ErrorMarca:
            pass
    assert marca.nombre_salida("DNI Núñez (copia).JPG", "jpg") == "DNI_Nunez_copia_marca.jpg"
    assert marca.nombre_salida("😀.pdf", "pdf") == "documento_marca.pdf"


def _pal(texto, x, y, w, h, linea):
    return {"texto": texto, "x": x, "y": y, "w": w, "h": h, "linea": linea}


def test_marca_propone_zonas():
    # Anverso: soporte con etiqueta encima; firma con etiqueta
    anverso = [_pal("APELLIDOS", 300, 90, 120, 18, (1, 1, 1)), _pal("PÉREZ", 300, 115, 100, 26, (1, 1, 2)),
               _pal("Nº", 620, 90, 25, 18, (2, 1, 1)), _pal("SOPORTE", 650, 90, 90, 18, (2, 1, 1)),
               _pal("ABC123456", 620, 115, 150, 24, (2, 1, 2)),
               _pal("DNI", 40, 400, 40, 18, (3, 1, 1)), _pal("00000000T", 40, 425, 180, 34, (3, 1, 2)),
               _pal("FIRMA", 40, 470, 60, 18, (4, 1, 1))]
    z = marca.propone_zonas(anverso, 900, 570)
    tipos = sorted(x["tipo"] for x in z)
    assert tipos == ["firma", "soporte"], tipos
    sop = next(x for x in z if x["tipo"] == "soporte")
    # Tapa el valor (x 620-770, y 115-139) y no el número de DNI
    assert sop["x"] * 900 <= 620 and (sop["x"] + sop["w"]) * 900 >= 770
    assert sop["y"] * 570 <= 115 and (sop["y"] + sop["h"]) * 570 >= 139
    assert (sop["y"] + sop["h"]) * 570 < 400
    # Reverso: equipo, padres y soporte dentro de la zona de códigos
    reverso = [_pal("EQUIPO", 620, 90, 80, 18, (1, 1, 1)), _pal("08001X1", 620, 115, 120, 24, (1, 1, 2)),
               _pal("HIJO/A", 40, 300, 70, 18, (2, 1, 1)), _pal("DE:", 115, 300, 30, 18, (2, 1, 1)),
               _pal("JOSÉ", 150, 300, 60, 18, (2, 1, 1)), _pal("/", 215, 300, 8, 18, (2, 1, 1)),
               _pal("MARÍA", 228, 300, 70, 18, (2, 1, 1)),
               _pal("IDESPABC1234561000000000T<<<<<", 50, 400, 600, 30, (3, 1, 1)),
               _pal("8001014M3001017ESP<<<<<<<<<<<", 50, 448, 580, 30, (3, 1, 2))]
    z = marca.propone_zonas(reverso, 900, 570)
    por_tipo = {}
    for x in z:
        por_tipo.setdefault(x["tipo"], []).append(x)
    assert set(por_tipo) == {"equipo", "padres", "soporte"}, por_tipo
    eq = por_tipo["equipo"][0]
    assert eq["x"] * 900 <= 620 and (eq["x"] + eq["w"]) * 900 >= 740 and eq["y"] * 570 <= 115
    pa = por_tipo["padres"][0]
    assert pa["x"] * 900 <= 150 and (pa["x"] + pa["w"]) * 900 >= 298 and pa["x"] * 900 > 110   # no tapa «HIJO/A DE»
    mrz = por_tipo["soporte"][0]
    ancho_car = 600 / 30
    assert mrz["x"] * 900 <= 50 + 5 * ancho_car and (mrz["x"] + mrz["w"]) * 900 >= 50 + 15 * ancho_car
    assert (mrz["x"] + mrz["w"]) * 900 < 50 + 20 * ancho_car      # el número de DNI sigue visible
    # Sin nada que tapar
    assert marca.propone_zonas([_pal("NOMBRE", 10, 10, 80, 18, (1, 1, 1))], 900, 570) == []


def test_marca_lee_tsv_y_zonas():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "4\t1\t1\t1\t1\t0\t10\t10\t200\t20\t-1\t\n"
           "5\t1\t1\t1\t1\t1\t10\t10\t90\t20\t95.1\tSOPORTE\n"
           "5\t1\t1\t1\t1\t2\t110\t10\t100\t20\t90.0\tABC123456\n")
    p = marca.lee_tsv(tsv)
    assert [x["texto"] for x in p] == ["SOPORTE", "ABC123456"] and p[1]["x"] == 110 and p[1]["linea"] == (1, 1, 1)
    z = marca.valida_zonas('[{"pagina":0,"x":0.9,"y":-0.1,"w":0.3,"h":0.2,"tipo":"firma"},'
                           '{"pagina":1,"x":0.1,"y":0.1,"w":0.1,"h":0.1,"tipo":"raro"}]', 2)
    assert z[0] == {"pagina": 0, "x": 0.9, "y": 0.0, "w": 0.09999999999999998, "h": 0.1, "tipo": "firma"} or \
        (abs(z[0]["w"] - 0.1) < 1e-9 and z[0]["y"] == 0.0 and abs(z[0]["h"] - 0.1) < 1e-9)
    assert z[1]["tipo"] == "manual"
    assert marca.valida_zonas("", 1) == []
    for malo in ('{"a":1}', '[{"pagina":3,"x":0,"y":0,"w":1,"h":1}]', '[{"pagina":0,"x":"nan","y":0,"w":1,"h":1}]', "no"):
        try:
            marca.valida_zonas(malo, 2)
            raise AssertionError(f"aceptado: {malo}")
        except marca.ErrorMarca:
            pass
    ref = marca.nueva_ref()
    assert len(ref) == 6 and all(c in marca.ALFABETO_REF for c in ref)


def test_marca_valor_debajo_y_catalan():
    # Los nombres van debajo del rótulo, que es bilingüe
    p = [_pal("DOMICILIO", 40, 40, 100, 18, (1, 1, 1)), _pal("/", 145, 40, 6, 18, (1, 1, 1)),
         _pal("DOMICILI", 155, 40, 90, 18, (1, 1, 1)), _pal("CARRER", 40, 64, 90, 24, (1, 1, 2)),
         _pal("INVENTAT", 140, 64, 110, 24, (1, 1, 2)), _pal("12", 260, 64, 24, 24, (1, 1, 2)),
         _pal("CIUTAT", 40, 96, 90, 24, (1, 1, 3)), _pal("LUGAR", 40, 140, 60, 18, (1, 1, 4)),
         _pal("EQUIPO", 620, 40, 70, 18, (2, 1, 1)), _pal("/", 695, 40, 6, 18, (2, 1, 1)),
         _pal("EQUIP", 705, 40, 60, 18, (2, 1, 1)), _pal("08001X1", 620, 64, 120, 24, (2, 1, 2)),
         _pal("HIJO/A", 40, 250, 70, 18, (3, 1, 1)), _pal("DE", 115, 250, 25, 18, (3, 1, 1)),
         _pal("/", 145, 250, 6, 18, (3, 1, 1)), _pal("FILL/A", 155, 250, 60, 18, (3, 1, 1)),
         _pal("DE", 220, 250, 25, 18, (3, 1, 1)), _pal("JOAN", 40, 274, 70, 24, (3, 1, 2)),
         _pal("/", 116, 274, 8, 24, (3, 1, 2)), _pal("MARIA", 130, 274, 90, 24, (3, 1, 2))]
    z = {}
    for x in marca.propone_zonas(p, 900, 570):
        z.setdefault(x["tipo"], []).append(x)
    assert set(z) == {"domicilio", "equipo", "padres"}, z
    pa, eq, do = z["padres"][0], z["equipo"][0], z["domicilio"][0]
    assert len(z["padres"]) == 1 and pa["y"] * 570 > 262 and pa["x"] * 900 <= 40 and (pa["x"] + pa["w"]) * 900 >= 220
    assert eq["y"] * 570 > 55 and eq["x"] * 900 <= 620 and (eq["x"] + eq["w"]) * 900 >= 740
    assert do["y"] * 570 <= 64 and 120 <= (do["y"] + do["h"]) * 570 < 140 and (do["x"] + do["w"]) * 900 < 620
    assert marca.lectura(p) >= 4 and marca.lectura([_pal("xkcd", 0, 0, 9, 9, (1, 1, 1))]) == 0


def test_pasaporte():
    datos = [_pal("PASAPORTE", 1180, 130, 150, 22, (1, 1, 1)), _pal("XYZ123456", 1180, 164, 250, 36, (1, 1, 2)),
             _pal("PERSONAL", 1240, 460, 120, 22, (2, 1, 1)), _pal("00000000T", 1180, 494, 250, 36, (2, 1, 2)),
             _pal("AUTORIDAD", 1180, 680, 150, 22, (3, 1, 1)), _pal("/", 1335, 680, 8, 22, (3, 1, 1)),
             _pal("AUTHORITY", 1350, 680, 150, 22, (3, 1, 1)), _pal("08001X1Z1", 1180, 714, 250, 36, (3, 1, 2)),
             _pal("FIRMA", 1180, 790, 80, 22, (4, 1, 1))]
    # El OCR pierde los «<» del final de la segunda línea: la posición sale de la primera, que mide lo mismo
    mrz = [_pal("P<ESPEJEMPLO<FICTICIO<<PERSONA<<<<<<<<<<<<<<", 84, 1000, 1540, 50, (5, 1, 1)),
           _pal("XYZ1234560ESP8001010F300101000000000T", 84, 1095, 1295, 50, (6, 1, 1))]
    zonas, avisos = marca.propone_pasaporte(datos + mrz, 1712, 1205)
    tipos = sorted(z["tipo"] for z in zonas)
    assert tipos == ["firma", "numero", "numero", "oficina", "personal", "personal"] and avisos == [], (tipos, avisos)
    abajo = next(z for z in zonas if z["tipo"] == "personal" and z["y"] > 0.85)
    assert abajo["x"] * 1712 <= 84 + 28 * 35 and (abajo["x"] + abajo["w"]) * 1712 >= 84 + 37 * 35
    assert abajo["x"] * 1712 > 84 + 27 * 35                          # la caducidad sigue visible
    # Sin líneas de códigos legibles hay que decirlo: el número personal sigue ahí
    zonas, avisos = marca.propone_pasaporte(datos, 1712, 1205)
    assert len(avisos) == 1 and "códigos" in avisos[0] and "personal" in {z["tipo"] for z in zonas}
    _, avisos = marca.propone_pasaporte([p for p in datos if p["texto"] != "00000000T"] + mrz, 1712, 1205)
    assert len(avisos) == 1 and "impresos" in avisos[0]
    assert marca.tipo_documento(datos + mrz) == "pasaporte"
    assert marca.tipo_documento([_pal("IDESPABC1234561", 0, 0, 9, 9, (1, 1, 1))]) == "dni"
    assert marca.tipo_documento([]) == ""
    w, h = encuadre.tamano_salida([(0, 0), (1500, 0), (1500, 1000), (0, 1000)], 2400, "pasaporte")
    assert abs(w / h - 125 / 88) < 0.01


def test_encuadre_esquinas():
    ok = "[[[0.1,0.1],[0.9,0.12],[0.88,0.9],[0.12,0.88]], null]"
    q = marca.valida_esquinas(ok)
    assert q[0][1] == (0.9, 0.12) and q[1] is None and marca.valida_esquinas("") == []
    for malo in ("{}", "[[[0,0],[1,0],[1,1]]]", "[[[0,0],[1,1],[1,0],[0,1]]]", '[[["nan",0],[1,0],[1,1],[0,1]]]',
                 "[[[0,0],[2,0],[1,1],[0,1]]]", "[[[0.5,0.5],[0.55,0.5],[0.55,0.55],[0.5,0.55]]]",
                 "[" + ",".join(["null"] * 11) + "]"):
        try:
            marca.valida_esquinas(malo)
            raise AssertionError(f"aceptado: {malo}")
        except marca.ErrorMarca:
            pass
    # Una tarjeta algo deformada por la perspectiva sale con la proporción exacta; otra forma, con la suya
    w, h = encuadre.tamano_salida([(0, 0), (1500, 10), (1490, 960), (5, 950)], 2400)
    assert abs(w / h - encuadre.PROPORCION_TARJETA) < 0.01 and w >= 1490
    w, h = encuadre.tamano_salida([(0, 0), (6000, 0), (6000, 6000), (0, 6000)], 2400)
    assert (w, h) == (2400, 2400)


def test_registro_copias():
    import tempfile
    from datetime import date
    assert registro.suma_meses(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert registro.suma_meses(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert registro.fecha_revision(date(2026, 12, 20), "3m") == "2027-03-20"
    assert registro.fecha_revision(date(2026, 12, 20), "no") is None
    with tempfile.TemporaryDirectory() as d:
        r = registro.Registro(Path(d) / "registro")
        r.anade(ref="ABCDEF", destinatario="Inmobiliaria X", finalidad="Alquiler", fecha="2026-12-20",
                revisar="2027-03-20", intensidad="fuerte", tapado=["soporte", "soporte", "firma"], caras=2, formato="jpg")
        r.anade(ref="GHJKLM", destinatario="Gestoría Ñ", finalidad="Renta", fecha="2026-12-21",
                revisar=None, intensidad="suave", tapado=[], caras=1, formato="pdf")
        try:
            r.anade(ref="ABCDEF", destinatario="X", finalidad="Y", fecha="2026-12-20", revisar=None,
                    intensidad="fuerte", tapado=[], caras=1, formato="jpg")
            raise AssertionError("referencia repetida aceptada")
        except ValueError:
            pass
        l = r.lista(hoy=date(2027, 4, 1))
        assert [c["ref"] for c in l] == ["GHJKLM", "ABCDEF"]
        assert l[1]["toca_pedir_borrado"] and not l[0]["toca_pedir_borrado"] and l[1]["tapado"] == ["firma", "soporte"]
        c = r.actualiza("ABCDEF", estado="borrado_solicitado", hoy=date(2027, 4, 2))
        assert c["estado"] == "borrado_solicitado" and c["fecha_estado"] == "2027-04-02"
        assert not r.lista(hoy=date(2027, 5, 1))[1]["toca_pedir_borrado"]
        assert r.actualiza("ABCDEF", revisar=None)["revisar"] is None
        try:
            r.actualiza("ABCDEF", estado="perdida")
            raise AssertionError("estado raro aceptado")
        except ValueError:
            pass
        csv = r.csv()
        assert csv.startswith("\ufeffReferencia;") and "Gestoría Ñ" in csv and "Borrado solicitado" in csv
        assert r.borra("ABCDEF") and not r.borra("ABCDEF") and [c["ref"] for c in r.lista()] == ["GHJKLM"]
        r.anade(ref="NPQRST", destinatario="Banco Z", finalidad="Cuenta", fecha="2026-12-22", revisar=None,
                intensidad="fuerte", tapado=["soporte"], caras=1, formato="jpg", contacto="Ana Ruiz",
                medio="correo", notas="  Exp.   123 ", marca=False)
        n = next(c for c in r.lista() if c["ref"] == "NPQRST")
        assert n["contacto"] == "Ana Ruiz" and n["medio"] == "correo" and n["marca"] is False and n["intensidad"] == ""
        viejo = next(c for c in r.lista() if c["ref"] == "GHJKLM")     # entrada de la v1.6, sin campos nuevos
        assert viejo["contacto"] == "" and viejo["medio"] == "" and viejo["marca"] is True
        csv = r.csv()
        assert "Persona de contacto" in csv and "Ana Ruiz;Correo electrónico;Cuenta" in csv and ";no;1;" in csv


def test_registro_carpeta_e_importacion():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        antigua, nueva = d / "data" / "registro", d / "registro"
        antigua.mkdir(parents=True)
        (antigua / "copias.json").write_text('[{"ref": "ABCDEF"}]')
        carpeta, aviso = registro.elige_carpeta(nueva, antigua)
        assert carpeta == nueva and "migrado" in aviso
        assert (nueva / "copias.json").read_text() == '[{"ref": "ABCDEF"}]'
        assert not (antigua / "copias.json").exists() and (antigua / "copias.json.migrado").exists()
        assert registro.elige_carpeta(nueva, antigua) == (nueva, "")          # segunda vez: nada que migrar
        (d / "fichero").write_text("x")
        carpeta, aviso = registro.elige_carpeta(d / "fichero" / "registro", antigua)   # no se puede crear
        assert carpeta == antigua and "no se puede escribir" in aviso

        r1 = registro.Registro(d / "r1")
        r1.anade(ref="ABCDEF", destinatario="Inmobiliaria X", finalidad="Alquiler", fecha="2026-12-20",
                 revisar="2027-03-20", intensidad="fuerte", tapado=["soporte", "firma"], caras=2, formato="jpg",
                 contacto="Ana", medio="whatsapp", notas="Piso 2º")
        r1.anade(ref="GHJKLM", destinatario="Gestoría Ñ", finalidad="Renta", fecha="2026-12-21", revisar=None,
                 intensidad="suave", tapado=[], caras=1, formato="pdf", marca=False)
        r1.actualiza("GHJKLM", estado="borrado_solicitado", hoy=__import__("datetime").date(2026, 12, 22))
        csv = r1.csv()
        r2 = registro.Registro(d / "r2")
        r2.anade(ref="GHJKLM", destinatario="Ya estaba", finalidad="X", fecha="2026-12-01", revisar=None,
                 intensidad="fuerte", tapado=[], caras=1, formato="jpg")
        res = r2.importa_csv(csv + "MAL-01;2026-12-20;X;;;Y;Entregada;2026-12-20;;;;1;\n")
        assert res == {"importadas": 1, "ya_estaban": 1, "filas_con_error": [4]}, res
        c = next(c for c in r2.lista() if c["ref"] == "ABCDEF")
        assert (c["contacto"], c["medio"], c["notas"], c["marca"], c["intensidad"], c["tapado"], c["caras"],
                c["revisar"]) == ("Ana", "whatsapp", "Piso 2º", True, "fuerte", ["firma", "soporte"], 2, "2027-03-20")
        assert next(c for c in r2.lista() if c["ref"] == "GHJKLM")["destinatario"] == "Ya estaba"   # no se pisa
        try:
            r2.importa_csv("a;b\n1;2\n")
            raise AssertionError("CSV ajeno aceptado")
        except ValueError:
            pass
    assert marca.valida_giros("") == [] and marca.valida_giros("[0, 90, 270]") == [0, 90, 270]
    for malo in ("[45]", '"90"', "[90, 180, 0, 0, 0, 0, 0, 0, 0, 0, 0]", "x"):
        try:
            marca.valida_giros(malo)
            raise AssertionError(f"giros aceptados: {malo}")
        except marca.ErrorMarca:
            pass


def _documento_de_prueba(alm, n, conv, dias=0.0, info=True):
    import json
    import os

    job = f"{n:032x}"
    d = alm.nuevo(job)
    (d / "trabajo.pdf").write_text("x")
    if info:
        (d / "info.json").write_text(json.dumps({"id": job, "nombre": f"doc{n}.pdf", "creado": 1000 + n, "paginas": 1,
                                                 "conversacion": conv}))
    t = time.time() - dias * 86400
    os.utime(d, (t, t))
    return job


def test_almacen_caduca_sin_que_nadie_entre():
    with tempfile.TemporaryDirectory() as tmp:
        alm = almacen.Almacen(Path(tmp), retencion_dias=30)
        c1, c2 = "a" * 32, "b" * 32
        viejo, medio = _documento_de_prueba(alm, 1, c1, dias=31), _documento_de_prueba(alm, 2, c2, dias=40)
        nuevo, activo = _documento_de_prueba(alm, 3, c2, dias=29), _documento_de_prueba(alm, 4, c1, dias=50, info=False)
        alm.guarda_conv({"id": c1, "nombre": "", "mapa": [], "documentos": [{"id": viejo, "nombre": "doc1.pdf"}]})
        alm.guarda_conv({"id": c2, "nombre": "", "mapa": [], "documentos": [{"id": medio, "nombre": ""}, {"id": nuevo, "nombre": ""}]})
        import os
        for c in (c1, c2):
            os.utime(alm.conversaciones / f"{c}.json", (1, 1))
        assert alm.limpia({activo}) == 2
        assert [d["id"] for d in alm.documentos()] == [nuevo]
        assert (alm.trabajos / activo).is_dir()                       # el que se está analizando no se toca
        assert not (alm.conversaciones / f"{c1}.json").exists()       # sin documentos: fuera su tabla
        assert alm.lee_conv(c2)["documentos"]                         # le queda uno: la tabla sigue haciendo falta
        assert alm.limpia_interrumpidos() == 1 and not (alm.trabajos / activo).exists()


def test_almacen_borra_de_verdad_o_lo_dice():
    with tempfile.TemporaryDirectory() as tmp:
        alm = almacen.Almacen(Path(tmp), retencion_dias=30)
        c = "c" * 32
        uno, dos = _documento_de_prueba(alm, 1, c), _documento_de_prueba(alm, 2, c)
        alm.guarda_conv({"id": c, "nombre": "", "mapa": [], "documentos": [{"id": uno, "nombre": ""}, {"id": dos, "nombre": ""}]})
        original = almacen.shutil.rmtree
        try:
            def falla(*_a, **_k):
                raise PermissionError(13, "Permission denied")
            almacen.shutil.rmtree = falla
            for borra, que in ((alm.borra_documento, uno), (alm.borra_conversacion, c)):
                try:
                    borra(que)
                    raise AssertionError("no ha avisado de que no se ha borrado")
                except almacen.ErrorBorrado:
                    pass
        finally:
            almacen.shutil.rmtree = original
        assert len(alm.documentos()) == 2 and alm.lee_conv(c)
        alm.borra_documento(uno)
        assert [d["id"] for d in alm.lee_conv(c)["documentos"]] == [dos]
        alm.borra_documento(dos)
        assert not list(alm.conversaciones.iterdir()) and not list(alm.trabajos.iterdir())
        for malo, error in (("../../etc", almacen.IdNoValido), ("d" * 32, almacen.NoEncontrado)):
            for f in (alm.dir, alm.lee_conv):
                try:
                    f(malo)
                    raise AssertionError(malo)
                except error:
                    pass


def test_listas_pasan_al_volumen_con_copia():
    import os
    with tempfile.TemporaryDirectory() as tmp:
        vieja, nueva, n = Path(tmp) / "data/listas", Path(tmp) / "registro/listas", ("terminos", "permitidos")
        assert almacen.trae_listas(nueva, vieja, n) == [] and nueva.is_dir()        # instalación nueva
        vieja.mkdir(parents=True)
        (vieja / "terminos.txt").write_text("Ana;PERSONA\n")
        assert almacen.trae_listas(nueva, vieja, n) == ["terminos"] and (vieja / "terminos.txt").exists()
        (nueva / "terminos.txt").write_text("Ana;PERSONA\nEva;PERSONA\n")
        assert almacen.trae_listas(nueva, vieja, n) == []                           # no pisa lo editado después
        t = time.time() + 60
        (vieja / "terminos.txt").write_text("Editada al volver a la v1.10\n")
        os.utime(vieja / "terminos.txt", (t, t))
        assert almacen.trae_listas(nueva, vieja, n) == ["terminos"] and "v1.10" in (nueva / "terminos.txt").read_text()
        assert almacen.trae_listas(vieja, vieja, n) == []


def test_freno_de_acceso():
    f, bien, mal = freno.Freno(maximo=3, ventana_s=900), lambda: True, lambda: False
    assert not f.intenta("a", mal, 0) and not f.intenta("a", mal, 10) and f.intenta("a", bien, 20)
    assert not f.intenta("a", mal, 30)
    try:
        f.intenta("a", bien, 40)           # bloqueado: ni la contraseña correcta entra
        raise AssertionError("no bloquea")
    except freno.Bloqueado as e:
        assert e.segundos == 860 and "15 min" in str(e)
    assert f.intenta("b", bien, 40)        # las demás direcciones, sí
    assert f.intenta("a", bien, 901)       # y al pasar el plazo, también


def test_tareas_progreso_cola_y_cancelar():
    import threading
    cola, paso, fin, hechas = tareas.Cola((ValueError,)), threading.Event(), threading.Event(), []

    def larga(t):
        try:
            t.avanza("datos", 1, 3)
            paso.set()
            while True:
                t.comprueba()
                time.sleep(0.005)
        finally:
            hechas.append(t.id)            # aquí es donde la app borra el archivo subido

    def espera(id_, estado):
        for _ in range(600):
            if cola.estado(id_)["estado"] == estado:
                return
            time.sleep(0.005)
        raise AssertionError((id_, cola.estado(id_)))

    def previsto(_t):
        raise ValueError("El PDF está cifrado.")

    cola.lanza(tareas.Tarea("1", "uno.pdf", larga))
    paso.wait(3)
    cola.lanza(tareas.Tarea("2", "dos.pdf", larga))
    cola.lanza(tareas.Tarea("3", "tres.pdf", previsto))
    cola.lanza(tareas.Tarea("4", "cuatro.pdf", lambda _t: fin.set()))
    e = cola.estado("1")
    assert (e["estado"], e["fase"], e["hecho"], e["total"]) == ("en_curso", "datos", 1, 3)
    assert cola.estado("4")["delante"] == 3 and [t["id"] for t in cola.pendientes()] == ["1", "2", "3", "4"]
    assert cola.cancela("2") and cola.estado("2")["estado"] == "cancelada" and cola.activas() == {"1", "3", "4"}
    assert cola.cancela("1") and not cola.cancela("9")
    espera("1", "cancelada")
    espera("4", "listo")
    assert fin.is_set() and hechas == ["1", "2"]
    assert cola.estado("3")["estado"] == "error" and cola.estado("3")["error"] == "El PDF está cifrado."
    assert not cola.cancela("4") and cola.activas() == set() and cola.estado("9") is None


def test_desmarcar_un_dato_ya_oculto():
    texto = "Ana López llamó a Luis Gil. Consta Eva Ruiz."
    items = [{"valor": "Ana López", "tipo": "PERSON"}, {"valor": "Luis Gil", "tipo": "PERSON"}]
    previo = [{"marcador": "PERSONA_1", "valor": "Eva Ruiz", "tipo": "PERSON", "doc": "otro"}]

    def genera(items, previo):
        mapa = [{"doc": "este", **e} for e in seudo.construye_mapa(texto, items, previo=previo)]
        return mapa, seudo.aplica(texto, seudo.aplicables(mapa, "este", items))

    mapa, salida = genera(items, previo)
    assert salida == "[PERSONA_2] llamó a [PERSONA_3]. Consta [PERSONA_1]."
    mapa, salida = genera(items[1:], mapa)
    assert salida == "Ana López llamó a [PERSONA_3]. Consta [PERSONA_1]."      # la visible, visible; la del otro, no
    assert seudo.restaura("[PERSONA_2]", mapa)[0] == "Ana López"                # lo ya enviado se puede restaurar
    assert genera(items, mapa)[1].startswith("[PERSONA_2] llamó")               # y al volver a marcar, el mismo marcador


def test_revision_de_librerias():
    datos = {"dependencies": [
        {"name": "a", "version": "1.0", "vulns": [{"id": "X-1", "aliases": ["CVE-1"], "fix_versions": ["1.9", "1.10"]}]},
        {"name": "b", "version": "2", "vulns": [{"id": "X-2", "aliases": [], "fix_versions": []}]},
        {"name": "c", "version": "3", "vulns": [{"id": "X-3", "aliases": ["CVE-3"], "fix_versions": ["4"]}]},
        {"name": "d", "version": "4", "vulns": []}]}
    ignora = revisa_librerias.aceptados("# nota\nCVE-3   # revisado\n\n")
    con, sin = revisa_librerias.resume(datos, ignora)
    assert [(d["nombre"], d["arreglo"]) for d in con] == [("a", "1.10")] and [d["nombre"] for d in sin] == ["b"]
    assert "| a | 1.0 | 1.10 |" in revisa_librerias.informe(con, sin)
    assert "Sin avisos" in revisa_librerias.informe([], [])


if __name__ == "__main__":
    for nombre, f in list(globals().items()):
        if nombre.startswith("test_"):
            f()
            print("OK", nombre)
