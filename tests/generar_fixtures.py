"""Genera los documentos ficticios de prueba (tests/fixtures). Datos inventados."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

DIR = Path(__file__).parent / "fixtures"
DIR.mkdir(exist_ok=True)
FUENTE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
pdfmetrics.registerFont(TTFont("DejaVu", FUENTE))

PAGINAS = {
    "es": [
        "CONTRATO DE ARRENDAMIENTO DE VIVIENDA",
        "",
        "En Madrid, a 3 de marzo de 2025.",
        "De una parte, D. Jordi Puig Ferrer, mayor de edad, con DNI 45127839E",
        "y domicilio en Calle Mayor 12, 3º B, 28013 Madrid.",
        "De otra parte, Dña. Laura Martínez Soto, con DNI 38291746N,",
        "teléfono 612 345 678 y correo laura.martinez@correo-ejemplo.es.",
        "La renta se abonará en la cuenta ES91 2100 0418 4502 0005 1332.",
        "Referencia catastral 9872023VH5797S0001WX, CUPS ES0031408123456789HH.",
        "Seguro de hogar, nº de póliza POL2024-0098765.",
        "Firmado: Laura Martínez Soto.",
    ],
    "factura": [
        "FACTURA DE SUMINISTRO ELÉCTRICO",
        "",
        "TITULAR: MARÍA LÓPEZ GARCÍA",
        "DIRECCIÓN DE SUMINISTRO: CL MAYOR 12 2 B",
        "28013 MADRID",
        "En el periodo facturado es importante revisar el consumo.",
        "IMPORTE TOTAL: 54,30 EUROS",
    ],
    "ca": [
        "CONTRACTE DE PRESTACIÓ DE SERVEIS",
        "",
        "A Girona, la senyora Montserrat Vilaró Casals, amb NIE X1234567L,",
        "amb domicili al Carrer de Balmes, 45, 2n 1a, i el senyor",
        "Pere Soler Bosch acorden les condicions següents per a la reforma",
        "de l'habitatge. El pagament es farà per transferència bancària.",
    ],
    "en": [
        "SERVICE AGREEMENT",
        "",
        "This agreement is made between Mr. John Smith, residing at",
        "221B Baker Street, London, and Mrs. Emily Clarke, who can be",
        "reached at emily.clarke@example.co.uk or on +44 20 7946 0958.",
        "Both parties agree to the terms and conditions below.",
    ],
}


def pdf_digital():
    c = canvas.Canvas(str(DIR / "contrato_digital.pdf"), pagesize=A4)
    for lineas in PAGINAS.values():
        y = 780
        for linea in lineas:
            c.setFont("DejaVu", 12)
            c.drawString(60, y, linea)
            y -= 22
        c.showPage()
    c.setAuthor("Laura Martínez Soto")  # metadato con dato personal: debe desaparecer
    c.save()


def pdf_con_firma():
    """PDF digital de dos páginas; la segunda lleva una firma y un sello como imagen, que no se pueden leer."""
    firma = Image.new("RGB", (600, 240), (255, 255, 255))
    d = ImageDraw.Draw(firma)
    d.line([(30, 160), (120, 60), (200, 190), (300, 80), (420, 170), (560, 90)], fill=(20, 20, 120), width=8)
    d.text((60, 195), "Laura Martínez Soto", font=ImageFont.truetype(FUENTE, 32), fill=(20, 20, 120))
    firma.save(DIR / "_firma.png")
    c = canvas.Canvas(str(DIR / "contrato_con_firma.pdf"), pagesize=A4)
    for n, lineas in enumerate((PAGINAS["es"], PAGINAS["en"])):
        y = 780
        for linea in lineas:
            c.setFont("DejaVu", 12)
            c.drawString(60, y, linea)
            y -= 22
        if n:
            c.drawImage(str(DIR / "_firma.png"), 60, 400, 180, 72)
        c.showPage()
    c.save()
    (DIR / "_firma.png").unlink()


def pdf_escaneado():
    """Escaneado de cuatro páginas (solo imágenes): para ver el progreso del OCR y cancelarlo."""
    hojas = []
    f = ImageFont.truetype(FUENTE, 34)
    for lineas in PAGINAS.values():
        img = Image.new("L", (1654, 2339), 255)
        d = ImageDraw.Draw(img)
        for i in range(3):
            for k, linea in enumerate(lineas):
                d.text((130, 150 + (i * 14 + k) * 50), linea, font=f, fill=0)
        hojas.append(img)
    hojas[0].save(DIR / "escaneado_4_paginas.pdf", save_all=True, append_images=hojas[1:], resolution=200)


def escaneado():
    w, h = 2480, 3508  # A4 a 300 ppp
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FUENTE, 46)
    y = 300
    for linea in PAGINAS["es"]:
        d.text((220, y), linea, font=f, fill=0)
        y += 90
    img = img.rotate(0.6, fillcolor=255)  # ligera inclinación, como un escáner real
    img.save(DIR / "contrato_escaneado.png", dpi=(300, 300))


def foto_movil():
    """Foto JPEG con EXIF (autor, descripción, móvil). El texto no tiene datos personales:
    así ninguna página se tacha y se comprueba que el EXIF se quita aunque no se toque la imagen."""
    img = Image.new("RGB", (1240, 900), (250, 250, 245))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FUENTE, 40)
    for i, linea in enumerate(["NOTA DE MANTENIMIENTO", "Revisar la caldera el mes que viene.",
                               "Cambiar el filtro del aire acondicionado."]):
        d.text((80, 120 + i * 90), linea, font=f, fill=(20, 20, 20))
    exif = Image.Exif()
    exif[0x013B] = "Autor_Secreto_EXIF"          # Artist
    exif[0x010E] = "Descripcion_Secreta_EXIF"    # ImageDescription
    exif[0x0110] = "Movil_Secreto_EXIF"          # Model
    img.save(DIR / "foto_movil.jpg", quality=90, dpi=(150, 150), exif=exif.tobytes(),
             comment=b"Comentario_Secreto_EXIF")


def foto_documento():
    """El anverso ficticio, fotografiado torcido sobre una mesa, y la misma foto puesta de lado."""
    import json

    a = Image.open(DIR / "dni_anverso.png").convert("RGB")
    m = Image.new("L", a.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, a.width - 1, a.height - 1), 60, fill=255)
    mesa = Image.new("RGB", (2600, 2000), (96, 74, 58))
    d = ImageDraw.Draw(mesa)
    for y in range(0, 2000, 9):
        d.line([(0, y), (2600, y + 40)], fill=(96 + y % 23, 74 + y % 17, 58 + y % 13), width=5)
    g = 11
    a, m = a.rotate(g, expand=True, resample=Image.BICUBIC), m.rotate(g, expand=True, resample=Image.BICUBIC)
    x, y = (2600 - a.width) // 2, (2000 - a.height) // 2
    mesa.paste(a, (x, y), m)
    mesa.save(DIR / "dni_foto.jpg", quality=90)
    mesa.rotate(-90, expand=True).save(DIR / "dni_foto_lado.jpg", quality=90)
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    puntas = [((1300 + px * c + py * s) / 2600, (1000 - px * s + py * c) / 2000)
              for px, py in ((-800, -505), (800, -505), (800, 505), (-800, 505))]
    (DIR / "dni_foto.json").write_text(json.dumps(puntas))


def documento_identidad():
    """Tarjeta de identidad FICTICIA y genérica (anverso y reverso) para probar qué se tapa.
    No imita el diseño de ningún documento oficial: solo lleva las etiquetas y los datos."""
    mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    negrita = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

    def tarjeta():
        img = Image.new("RGB", (1600, 1010), (250, 250, 247))
        return img, ImageDraw.Draw(img)

    def campo(d, x, y, etiqueta, valor, t=46):
        d.text((x, y), etiqueta, font=ImageFont.truetype(FUENTE, 30), fill=(90, 90, 90))
        d.text((x, y + 40), valor, font=ImageFont.truetype(negrita, t), fill=(20, 20, 20))

    a, d = tarjeta()
    d.rectangle([60, 150, 420, 640], fill=(200, 205, 210))
    campo(d, 480, 150, "APELLIDOS", "PEREZ EJEMPLO")
    campo(d, 480, 270, "NOMBRE", "JUAN")
    campo(d, 480, 390, "FECHA DE NACIMIENTO", "01 01 1980")
    campo(d, 1100, 150, "SOPORTE", "ABC123456")
    campo(d, 60, 700, "DNI", "00000000T", 60)
    d.text((60, 860), "FIRMA", font=ImageFont.truetype(FUENTE, 30), fill=(90, 90, 90))
    d.line([(200, 930), (330, 880), (420, 940), (520, 890)], fill=(30, 30, 110), width=6)
    a.save(DIR / "dni_anverso.png")

    r, d = tarjeta()
    campo(d, 60, 100, "DOMICILIO", "CALLE EJEMPLO 1")
    campo(d, 60, 260, "LUGAR DE NACIMIENTO", "BARCELONA")
    d.text((60, 430), "HIJO/A DE: JOSE / MARIA", font=ImageFont.truetype(negrita, 44), fill=(20, 20, 20))
    campo(d, 1100, 100, "EQUIPO", "08001X1")
    f = ImageFont.truetype(mono, 46)
    for i, linea in enumerate(["IDESPABC1234561000000000T<<<<<", "8001014M3001017ESP<<<<<<<<<<<<",
                               "PEREZ<EJEMPLO<<JUAN<<<<<<<<<<<"]):
        d.text((60, 640 + i * 95), linea, font=f, fill=(30, 30, 30))
    r.save(DIR / "dni_reverso.png")


def pasaporte():
    """Página de datos de un pasaporte FICTICIO y genérica: solo las etiquetas y los datos, sin imitar el diseño."""
    mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    img = Image.new("RGB", (1712, 1205), (248, 246, 240))
    d = ImageDraw.Draw(img)
    d.rectangle([60, 180, 500, 760], fill=(200, 205, 210))
    d.text((60, 40), "PASAPORTE DE EJEMPLO", font=ImageFont.truetype(FUENTE, 44), fill=(60, 60, 60))
    for x, y, etiqueta, valor in [
            (1180, 130, "PASAPORTE NUM", "XYZ123456"), (580, 240, "APELLIDOS / SURNAME", "PEREZ EJEMPLO"),
            (580, 350, "NOMBRE / GIVEN NAMES", "JUAN"), (1180, 460, "NUM PERSONAL", "00000000T"),
            (580, 570, "FECHA DE NACIMIENTO", "01 01 1980"), (1180, 680, "AUTORIDAD / AUTHORITY", "08001X1Z1"),
            (1180, 790, "FIRMA DEL TITULAR", "")]:
        d.text((x, y), etiqueta, font=ImageFont.truetype(FUENTE, 26), fill=(90, 90, 90))
        d.text((x, y + 34), valor, font=ImageFont.truetype(FUENTE, 44), fill=(0, 0, 0))
    d.line([(1200, 900), (1280, 850), (1340, 920), (1480, 860)], fill=(30, 30, 110), width=6)
    for i, linea in enumerate(["P<ESPPEREZ<EJEMPLO<<JUAN".ljust(44, "<"),
                               "XYZ1234560ESP8001010M3001010" + "00000000T".ljust(14, "<") + "00"]):
        for k, letra in enumerate(linea):
            d.text((84 + k * 35, 990 + i * 95), letra, font=ImageFont.truetype(mono, 60), fill=(0, 0, 0))
    img.save(DIR / "pasaporte.png")


if __name__ == "__main__":
    pdf_digital()
    escaneado()
    pdf_con_firma()
    pdf_escaneado()
    foto_movil()
    documento_identidad()
    foto_documento()
    pasaporte()
    print("fixtures generados en", DIR)
