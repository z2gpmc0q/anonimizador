"""Reglas de detección españolas (puras, sin dependencias externas).

Se usan desde detector.py (envueltas en Presidio) y desde los tests.
"""
import re

LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"

# Tipo interno -> etiqueta del marcador que verá el LLM (ASCII, sin espacios)
ETIQUETAS = {
    "PERSON": "PERSONA",
    "LOCATION": "LUGAR",
    "ORGANIZATION": "ORGANIZACION",
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "TELEFONO",
    "IBAN_CODE": "IBAN",
    "CREDIT_CARD": "TARJETA",
    "IP_ADDRESS": "IP",
    "ES_DNI": "DNI",
    "ES_NIE": "NIE",
    "ES_NSS": "NSS",
    "ES_DIRECCION": "DIRECCION",
    "ES_CP": "CP",
    "ES_MATRICULA": "MATRICULA",
    "FECHA": "FECHA",
    "ES_CUPS": "CUPS",
    "ES_CATASTRO": "CATASTRO",
    "ES_SANITARIO": "SANITARIO",
    "ES_REFERENCIA": "REFERENCIA",
    "DATO": "DATO",
}

# Tipos que la interfaz deja SIN marcar por defecto (suelen ser contexto útil)
DESMARCADOS_POR_DEFECTO = {"ORGANIZATION", "FECHA"}


def _solo_alnum(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", s).upper()


def valida_dni(texto: str) -> bool:
    s = _solo_alnum(texto)
    if not re.fullmatch(r"\d{7,8}[A-Z]", s):
        return False
    return LETRAS_DNI[int(s[:-1]) % 23] == s[-1]


def valida_nie(texto: str) -> bool:
    s = _solo_alnum(texto)
    if not re.fullmatch(r"[XYZ]\d{7}[A-Z]", s):
        return False
    num = "XYZ".index(s[0]) * 10_000_000 + int(s[1:8])
    return LETRAS_DNI[num % 23] == s[-1]


def _stdnum(modulo: str, texto: str):
    """Valida con python-stdnum (librería de referencia). Sin ella: None = no decide."""
    try:
        import importlib
        return importlib.import_module(f"stdnum.es.{modulo}").is_valid(texto)
    except ImportError:
        return None


def valida_cups(texto: str):
    return _stdnum("cups", texto)


def valida_catastro(texto: str):
    """True si cuadran los caracteres de control. Si no, None (no se descarta): algunas
    referencias rústicas reales no siguen el control, así que dependen del contexto."""
    return True if _stdnum("referenciacatastral", texto.replace(" ", "")) else None


def valida_nss(texto: str) -> bool:
    s = re.sub(r"\D", "", texto)
    if len(s) != 12:
        return False
    prov, num, dc = int(s[:2]), int(s[2:10]), int(s[10:])
    if not 1 <= prov <= 53:
        return False
    base = prov * 10_000_000 + num if num < 10_000_000 else int(s[:10])
    return base % 97 == dc


# (nombre, regex, puntuación base, flags propios o None = IGNORECASE por defecto)
# Piezas para la cola de una dirección: código postal y población (con mayúscula, hasta 3 palabras)
_CP = r"(?:0[1-9]|[1-4]\d|5[0-2])\d{3}"
_POBLACION = (
    r"(?!(?:Total|TOTAL|Importe|IMPORTE|Tel|TEL|Tlf|Teléfono|TELÉFONO|Euros?|EUROS?|EUR)\b)"
    r"(?-i:[A-ZÁÉÍÓÚÑÀÈÒÇ][A-Za-zÁÉÍÓÚÑÀÈÒÇáéíóúñàèòç'·-]+"
    r"(?:[ \t]+(?:de|del|la|les|el|i|y|DE|DEL|LA|LES|EL)?[ \t]*[A-ZÁÉÍÓÚÑÀÈÒÇ][A-Za-zÁÉÍÓÚÑÀÈÒÇáéíóúñàèòç'·-]+){0,2})"
)

PATRONES = {
    # Regla propia: el EmailRecognizer de Presidio usa tldextract, que descarga
    # la lista de sufijos públicos de Internet. Así no sale ninguna conexión.
    "EMAIL_ADDRESS": [
        ("email", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}\b", 0.9, None),
    ],
    "ES_DNI": [
        ("dni", r"\b\d{1,2}\.?\d{3}\.?\d{3}[- ]?[A-Za-z]\b", 0.5, re.MULTILINE),
    ],
    "ES_NIE": [
        ("nie", r"\b[XYZxyz][- ]?\d{7}[- ]?[A-Za-z]\b", 0.5, re.MULTILINE),
    ],
    "ES_NSS": [
        ("nss", r"\b\d{2}[ /-]?\d{8}[ /-]?\d{2}\b", 0.4, re.MULTILINE),
    ],
    "ES_MATRICULA": [
        ("matricula", r"\b\d{4}[ -]?[BCDFGHJKLMNPRSTVWXYZ]{3}\b", 0.6, re.MULTILINE),
    ],
    "ES_CP": [
        # Solo puntúa por encima del umbral si hay contexto ("C.P.", "código postal"...)
        ("cp", r"\b(?:0[1-9]|[1-4]\d|5[0-2])\d{3}\b", 0.1, None),
    ],
    "ES_DIRECCION": [
        (
            # Vías en español y catalán: «C/ Mayor 12, 3º B», «Carrer de Balmes, 45», «Plaça Major s/n»
            "via",
            r"\b(?:C/|Calle|Carrer|Avda\.?|Av\.|Avenida|Avinguda|Plaza|Pza\.?|Pl\.|Pla[çc]a|"
            r"Paseo|Passeig|Pg\.|Pº|Passatge|Ptge\.|Camino|Cam[ií]|Ctra\.?|Carretera|Ronda|"
            r"Traves[ií]a|Travessera|Urb\.?|Urbanizaci[oó]n?|Urbanitzaci[oó]|Glorieta|Rambla|"
            # Abreviaturas de facturas, catastro y bancos: «CL MAYOR 12», «AV DIAGONAL 100»
            r"(?-i:CL|CR|AV|PZ|PS|PJ|RD|TR|UR|CM|GV|BO)|Bº|Barrio|Barri|Pol\.?|Pol[ií]gono)"
            r"[ \t]+[^\n,;]{2,50}?"
            r"(?:,?[ \t]*(?:(?:n[ºo°]\.?|n[uú]m\.?)?[ \t]*\d{1,4}[A-Za-z]?\b|s/n))"
            r"(?:,?[ \t]*\d{1,2}[ºª°]?[ \t]*[A-Za-z0-9]?[ªa]?\b)?"
            # Escalera, planta, puerta: «Esc. A, Pta 2», «Bajo Izda.», «Àtic 1a»
            r"(?:[,\- \t]*(?:Esc(?:alera)?\.?|Planta|Piso|Pta\.?|Puerta|Porta|Bajo|Bj\.?|Pral\.?|"
            r"Entlo\.?|Entresuelo|[ÀA]tico|[ÀA]tic|Dcha\.?|Izda\.?|Izq\.?)[ \t]*[0-9A-Za-zºª]{0,3}\b){0,3}"
            # Población y código postal en la misma línea: «…, 28013 Madrid» o «…, Madrid 28013»
            rf"(?:,?[ \t]*(?:{_CP}[ \t]+{_POBLACION}|{_POBLACION}[ \t]*,?[ \t]*{_CP})\b)?",
            0.6,
            None,
        ),
        (
            # Código postal + población: «28013 MADRID», «08007 Barcelona», «17001 Girona»
            "cp_poblacion",
            r"\b(?:0[1-9]|[1-4]\d|5[0-2])\d{3}[ \t]+"
            r"(?!(?:€|EUR|Euros?|EUROS?|kWh|KWH|Uds?\.?|Unidades|UNIDADES|Total|TOTAL)\b)"
            r"(?-i:[A-ZÁÉÍÓÚÑÀÈÒÇ][A-Za-zÁÉÍÓÚÑÀÈÒÇáéíóúñàèòç'·.-]+"
            r"(?:[ \t]+(?:de|del|la|les|el|i|y|DE|DEL|LA|LES|EL|I|Y)?[ \t]*[A-ZÁÉÍÓÚÑÀÈÒÇ][A-Za-zÁÉÍÓÚÑÀÈÒÇáéíóúñàèòç'·.-]+){0,3})"
            ,
            0.35,
            None,
        ),
        (
            # Inglés: «221B Baker Street», «10 Downing St.»
            "via_en",
            r"\b\d{1,5}[A-Za-z]?[ \t]+(?:[A-Z][\w'-]*[ \t]+){1,4}"
            r"(?:Street|St\.|Road|Rd\.|Avenue|Ave\.|Lane|Ln\.|Drive|Dr\.|Way|Close|Court|Ct\.|"
            r"Boulevard|Blvd\.|Place|Pl\.|Square|Sq\.|Crescent|Terrace|Gardens)(?=\W|$)",
            0.6,
            re.MULTILINE,
        ),
    ],
    # «28013 MADRID», «08007 Barcelona»: código postal + población (solo con contexto de dirección)
    # CUPS de luz/gas: ES + 16 dígitos + 2 letras de control (+ 2 opcionales de frontera)
    "ES_CUPS": [
        ("cups", r"\bES ?\d{4} ?\d{4} ?\d{4} ?\d{4} ?[A-Z]{2}(?: ?\d[A-Z])?\b", 0.5, re.MULTILINE),
    ],
    # Referencia catastral: 14 caracteres de finca/hoja + 4 de inmueble + 2 de control
    "ES_CATASTRO": [
        # 0.3: sin control válido solo pasa el umbral con contexto («catastral»…)
        ("catastro", r"\b[0-9A-Z]{7} ?[0-9A-Z]{7} ?\d{4} ?[A-Z]{2}\b", 0.3, re.MULTILINE),
    ],
    # Tarjeta sanitaria / historia clínica: formatos variados según comunidad,
    # así que solo cuenta si hay una palabra de contexto cerca («CIP», «NHC»…)
    "ES_SANITARIO": [
        ("cip", r"\b[A-Z]{4} ?\d{10}\b", 0.3, re.MULTILINE),
        ("generico", r"\b(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{5,19}\b", 0.05, re.MULTILINE),
    ],
    # Nº de póliza, cliente, contrato, expediente: solo con contexto
    "ES_REFERENCIA": [
        # (excluye fechas tipo 01/04/2025)
        ("referencia", r"\b(?!\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b)(?=[A-Z0-9/-]*\d{4})[A-Z0-9][A-Z0-9/-]{5,24}\b",
         0.05, re.MULTILINE),
    ],
    "FECHA": [
        (
            "fecha",
            r"\b(?:0?[1-9]|[12]\d|3[01])[/.-](?:0?[1-9]|1[0-2])[/.-](?:19|20)\d{2}\b",
            0.5,
            None,
        ),
    ],
}

# Palabras de contexto en español, catalán e inglés (suben la puntuación si están cerca)
CONTEXTO = {
    "ES_DNI": ["dni", "nif", "documento", "document", "identidad", "identitat", "id"],
    "ES_NIE": ["nie", "extranjero", "estranger", "identidad", "identitat"],
    "ES_NSS": ["seguridad", "seguretat", "social", "nss", "afiliación", "afiliacion", "afiliació", "naf"],
    "ES_MATRICULA": ["matrícula", "matricula", "vehículo", "vehiculo", "vehicle", "plate"],
    "ES_CP": ["cp", "c.p", "postal", "código", "codigo", "codi", "zip"],
    "ES_DIRECCION": ["domicilio", "dirección", "direccion", "adreça", "domicili", "calle", "carrer", "c/", "cl",
                     "localidad", "población", "poblacion", "municipio", "municipi", "provincia", "postal", "address"],
    "FECHA": ["nacimiento", "nacido", "nacida", "naixement", "nascut", "nascuda", "birth", "born", "dob"],
    "PHONE_NUMBER": ["teléfono", "telefono", "telèfon", "telefon", "tlf", "tel", "móvil", "movil", "mòbil",
                     "phone", "mobile", "fax"],
    "EMAIL_ADDRESS": ["correo", "correu", "email", "e-mail", "mail"],
    "IBAN_CODE": ["iban", "cuenta", "compte", "account", "banco", "banc", "bank"],
    "CREDIT_CARD": ["tarjeta", "targeta", "card", "visa", "mastercard"],
    "ES_CUPS": ["cups", "suministro", "subministrament"],
    "ES_CATASTRO": ["catastral", "catastro", "cadastral", "cadastre", "inmueble", "immoble"],
    "ES_SANITARIO": ["sanitaria", "sanitari", "cip", "cipa", "tsi", "sns", "nhc", "historia", "història",
                     "clínica", "clinica", "hc", "paciente", "pacient"],
    "ES_REFERENCIA": ["póliza", "poliza", "pòlissa", "polissa", "asegurado", "assegurat", "abonado",
                      "cliente", "client", "contrato", "contracte", "expediente", "expedient", "socio", "soci"],
}

VALIDADORES = {"ES_DNI": valida_dni, "ES_NIE": valida_nie, "ES_NSS": valida_nss,
               "ES_CUPS": valida_cups, "ES_CATASTRO": valida_catastro}


def tipo_desde(texto: str) -> str:
    """Acepta tipo interno (PERSON) o etiqueta (PERSONA); por defecto DATO."""
    t = texto.strip().upper()
    if t in ETIQUETAS:
        return t
    for interno, etiqueta in ETIQUETAS.items():
        if etiqueta == t:
            return interno
    return "DATO"


# Tratamientos que no forman parte del nombre: «D. Jordi Puig» -> «Jordi Puig»
_RE_TRATAMIENTO = re.compile(
    r"^(?:(?:D|Dª|Dña|Dn|Sr|Sra|Srta|Dr|Dra|Mr|Mrs|Ms|Miss|Sir|Prof)\.?|Don|Doña|Señor|Señora|"
    r"Senyor|Senyora|el\s+senyor|la\s+senyora|el\s+señor|la\s+señora)\s+",
    re.IGNORECASE,
)


def quita_tratamiento(valor: str) -> str:
    anterior = None
    while anterior != valor:  # «Sr. D. Juan» -> «Juan»
        anterior, valor = valor, _RE_TRATAMIENTO.sub("", valor, count=1)
    return valor


_SOLO_TRATAMIENTO = {"d", "dª", "dña", "dn", "don", "doña", "sr", "sra", "srta", "señor", "señora", "senyor",
                     "senyora", "dr", "dra", "mr", "mrs", "ms", "miss", "sir", "prof"}


def es_solo_tratamiento(valor: str) -> bool:
    return valor.strip().rstrip(".").casefold() in _SOLO_TRATAMIENTO


# ---------------------------------------------------------------------------
# Limpieza de valores detectados (evita tachar «es», «en», «ES», «Total»…)
# ---------------------------------------------------------------------------
# Palabras funcionales y de formulario en español, catalán e inglés
PALABRAS_VACIAS = set("""
a al ante bajo con contra de del desde durante e el ella ellas ellos en entre es esta este esto hacia hasta la las le
les lo los me mi mis nos o os para pero por que se segun según si sin sobre su sus te tras tu un una uno unos unas y ya
amb als dels els i na per pel pels uns unes al-la és
an and as at by for from in is it of on or the to with
sr sra srta d dª dña don doña en. na.
total importe subtotal base iva irpf factura recibo cliente titular fecha página pagina nº num número numero
ref referencia concepto cantidad precio euros eur nif cif dni nie cp tel telf fax email
""".split())
# Al principio de un nombre o lugar sobran: «En Barcelona», «de Madrid», «a la Generalitat»
_RE_FUNCIONAL_INICIAL = re.compile(
    r"^(?:(?:en|a|al|de|del|desde|para|por|hacia|y|e|i|la|el|los|las|lo|amb|per|a la|de la|in|at|of|the)\s+)+",
    re.IGNORECASE,
)
# Al final sobran: «Duración El», «Solicitud Todos»
_RE_FUNCIONAL_FINAL = re.compile(
    r"(?:\s+(?:el|la|los|las|lo|un|una|y|e|o|u|de|del|en|a|al|que|se|su|sus|todo|toda|todos|todas|cada|"
    r"i|els|les|amb|per|the|and|of|all))+$",
    re.IGNORECASE,
)
TIPOS_TEXTO = {"PERSON", "LOCATION", "ORGANIZATION", "DATO"}


def limpia_valor(valor: str, tipo: str) -> str | None:
    """Normaliza un valor detectado; None si no debe anonimizarse."""
    valor = " ".join(valor.split()).strip(" .,;:()[]\"'«»-")
    if tipo == "PERSON":
        valor = quita_tratamiento(valor)
        if es_solo_tratamiento(valor):
            return None
    if tipo in TIPOS_TEXTO:
        valor = _RE_FUNCIONAL_INICIAL.sub("", valor).strip(" .,;:")
        valor = _RE_FUNCIONAL_FINAL.sub("", valor).strip(" .,;:")
        letras = sum(c.isalpha() for c in valor)
        palabras = [p.casefold().strip(".,") for p in valor.split()]
        if letras < 3 or all(p in PALABRAS_VACIAS for p in palabras):
            return None
        if len(palabras) == 1 and valor.isupper() and len(valor) <= 3:   # «ES», «CL», «NIF»
            return None
    elif len(valor) < 3:
        return None
    return valor or None


# ---------------------------------------------------------------------------
# Texto en MAYÚSCULAS: copia en formato normal para que los modelos lo entiendan
# ---------------------------------------------------------------------------
_CONECTORES = {"de", "del", "la", "las", "los", "el", "y", "i", "e", "en", "a", "al"}


def normaliza_mayusculas(texto: str) -> str:
    """Pasa a «Formato Nombre» las líneas casi todo en mayúsculas, conservando la
    longitud exacta para que las posiciones coincidan con el original."""
    salida = []
    for linea in texto.split("\n"):
        letras = [c for c in linea if c.isalpha()]
        if len(letras) >= 4 and sum(c.isupper() for c in letras) / len(letras) > 0.8:
            nueva = re.sub(
                r"[^\W\d_]+",
                lambda m: m.group(0).lower() if m.group(0).lower() in _CONECTORES
                else m.group(0)[0] + m.group(0)[1:].lower(),
                linea,
            )
            salida.append(nueva if len(nueva) == len(linea) else linea)
        else:
            salida.append(linea)
    return "\n".join(salida)


# ---------------------------------------------------------------------------
# Nombres detrás de una etiqueta: «Titular: MARÍA LÓPEZ», «Fdo.: Jordi Puig»
# ---------------------------------------------------------------------------
_PALABRA_NOMBRE = r"(?!(?:DNI|NIF|NIE|CIF|NSS|CALLE|CL|AV|AVDA|C/|CON|AND)\b)[A-ZÁÉÍÓÚÜÑÇÀÈÒÏ][A-Za-zÁÉÍÓÚÜÑÇÀÈÒÏáéíóúüñçàèòï'·-]+"
_RE_ETIQUETA_PERSONA = re.compile(
    r"(?:^|[\s(])(?:titular|nombre(?:\s+y\s+apellidos)?|apellidos\s+y\s+nombre|nom(?:\s+i\s+cognoms)?|cliente?|"
    r"arrendador[a]?|arrendatari[oa]|propietari[oa]|inquilin[oa]|comprador[a]?|vendedor[a]?|paciente?|"
    r"asegurad[oa]|tomador[a]?|beneficiari[oa]|firmado|fdo\.?|signat|interesad[oa]|solicitante|"
    r"pagador[a]?|deudor[a]?|acreedor[a]?|name|customer|holder|patient)\s*[:.]?[ \t]*"
    rf"(?P<v>{_PALABRA_NOMBRE}(?:[ \t]+(?:(?:de|del|la|las|los|y|i|DE|DEL|LA|Y|I)[ \t]+)?{_PALABRA_NOMBRE}){{1,4}})",
    re.IGNORECASE | re.MULTILINE,
)


def personas_por_etiqueta(texto: str) -> list[str]:
    out = []
    for m in _RE_ETIQUETA_PERSONA.finditer(texto):
        v = m.group("v")
        # IGNORECASE afecta a la mayúscula inicial: exigirla aquí
        if all(p[0].isupper() for p in v.split() if p.casefold() not in _CONECTORES):
            out.append(v)
    return out


# ---------------------------------------------------------------------------
# Falsos nombres y lugares: títulos de apartado, funciones y palabras comunes
# («A. Definiciones», «el Asegurado», «abogado», «Restaurante», «SITUACIÓN DE LA VIVIENDA»)
# ---------------------------------------------------------------------------
# Funciones y roles: en contratos, pólizas y facturas aparecen con mayúscula, pero no son personas
ROLES = set("""
asegurado asegurada asegurados aseguradas asegurador aseguradora aseguradores aseguradoras tomador tomadora
tomadores beneficiario beneficiaria beneficiarios beneficiarias titular titulares cliente clientes usuario usuaria
usuarios abogado abogada abogados perito perita peritos mediador mediadora agente agentes corredor corredora
arrendador arrendadora arrendatario arrendataria propietario propietaria propietarios inquilino inquilina
inquilinos comprador compradora vendedor vendedora interesado interesada solicitante solicitantes deudor deudora
acreedor acreedora paciente pacientes médico médica facultativo trabajador trabajadora empleado empleada
defensor defensora prestador prestadora proveedor proveedora reclamante perjudicado perjudicada tercero terceros
cónyuge conyuge pareja hijo hija hijos hijas padre madre padres familiar familiares ascendiente ascendientes
descendiente descendientes heredero heredera herederos representante representantes entidad compañía compania
empresa sociedad contratante contratista firmante declarante
assegurat assegurada asseguradora prenedor prenedora beneficiari beneficiària advocat advocada client clienta
usuari usuària propietari propietària llogater llogatera arrendatari arrendatària venedor venedora pacient
treballador treballadora
insured insurer policyholder beneficiary lawyer attorney client customer tenant landlord owner buyer seller
patient employee employer spouse
""".split())

# Nombres de pila y apellidos que también son palabras comunes: nunca se descartan por ser comunes
NOMBRES_AMBIGUOS = set("""
pilar dolores luz paz mar rosa rosario rocío rocio victoria esperanza consuelo amparo soledad nieves concepción
concepcion asunción asuncion ángeles angeles mercedes aurora blanca clara flor gracia salud sol alba estrella
reyes cruz carmen remedios socorro milagros caridad fe inmaculada purificación purificacion visitación
león leon rey prado castillo iglesias molina herrero pastor guerra flores campos vega rubio moreno blanco delgado
cano calvo rico bravo caballero santos cuesta sierra montes cabello navarro marín marin serrano ramos peña pena
cortés cortes nieto lozano crespo duque merino soler vidal mata palacios carrasco cruz cordero rojo pardo romero
""".split())

_RE_MARCADOR_APARTADO = re.compile(r"^(?:[A-Z]|\d{1,3})(?:\.\d{1,3})*\.$")   # «A.», «4.», «A.1.»


def palabras_en_minuscula(texto: str) -> set[str]:
    """Palabras que aparecen escritas en minúscula en el documento: no son nombres propios."""
    return {p for p in re.findall(r"[^\W\d_]+", texto) if p.islower()}


def _variantes(p: str) -> set[str]:
    v = {p, p + "s", p + "es"}
    if p.endswith("es"):
        v.add(p[:-2])
    if p.endswith("s"):
        v.add(p[:-1])
    return v


def parece_nombre_comun(valor: str, minusculas: set[str]) -> bool:
    """True si un nombre o lugar detectado por los modelos es en realidad un título, una función o una
    palabra común. Se usa solo con lo detectado por spaCy y GLiNER (no con listas ni etiquetas)."""
    tokens = valor.split()
    if tokens and _RE_MARCADOR_APARTADO.match(tokens[0]):   # «A. Definiciones» -> «Definiciones»
        tokens = tokens[1:]
    palabras = [p for t in tokens for p in re.findall(r"[^\W\d_]+", t)]
    contenido = [p for p in palabras if len(p) > 1 and p.casefold() not in PALABRAS_VACIAS]
    if not contenido:
        return True
    if all(p.islower() for p in contenido):                 # «abogado», «ascendientes o descendientes»
        return True
    if len(contenido) == 1 and contenido[0].casefold() in NOMBRES_AMBIGUOS:
        return False
    def comun(p: str) -> bool:
        k = p.casefold()
        return k in ROLES or bool(_variantes(k) & minusculas)
    return all(comun(p) for p in contenido)
