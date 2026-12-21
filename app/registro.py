"""Registro de copias entregadas: a quién, para qué y cuándo diste una copia de tu DNI.

No guarda la imagen: solo los datos de la entrega y su referencia (la que va impresa en la
franja de la copia), para saber de dónde salió una copia si aparece donde no debe y para
recordar pedir que la borren cuando ya no la necesiten (art. 17 RGPD).

Se guarda en el volumen de datos (/data/registro/copias.json), escrito de forma atómica.
"""
import csv
import io
import json
import re
import shutil
import threading
import time
from datetime import date
from pathlib import Path

ESTADOS = {
    "entregada": "Entregada",
    "borrado_solicitado": "Borrado solicitado",
    "borrado_confirmado": "Borrado confirmado",
}
MEDIOS = {"": "", "correo": "Correo electrónico", "whatsapp": "WhatsApp", "en_mano": "En mano",
          "web_app": "Web o app de la empresa", "otro": "Otro"}
PLAZOS_MESES = {"1m": 1, "3m": 3, "6m": 6, "12m": 12, "no": None}


def suma_meses(d: date, meses: int) -> date:
    """Mismo día n meses después; si no existe (31 → febrero), el último día de ese mes."""
    total = d.month - 1 + meses
    a, m = d.year + total // 12, total % 12 + 1
    for dia in (d.day, 30, 29, 28):
        try:
            return date(a, m, dia)
        except ValueError:
            continue
    raise ValueError("fecha imposible")


def fecha_revision(entrega: date, plazo: str) -> str | None:
    if plazo not in PLAZOS_MESES:
        raise ValueError("Plazo no válido")
    meses = PLAZOS_MESES[plazo]
    return suma_meses(entrega, meses).isoformat() if meses else None


def elige_carpeta(nueva: Path, antigua: Path) -> tuple[Path, str]:
    """Carpeta del registro: `nueva` (volumen propio, para incluirlo en las copias de seguridad) si se
    puede escribir en ella; si no, `antigua` (dentro del volumen de datos, como en la v1.6-v1.7).

    Si el registro está todavía en la antigua y la nueva está vacía, lo copia a la nueva y deja la
    antigua renombrada a `copias.json.migrado`. Devuelve (carpeta, aviso para el registro de la app).
    """
    try:
        nueva.mkdir(parents=True, exist_ok=True)
        prueba = nueva / ".escritura"
        prueba.write_text("ok")
        prueba.unlink()
    except OSError:
        return antigua, f"Registro en {antigua}: {nueva} no está montada o no se puede escribir"
    vieja, destino = antigua / "copias.json", nueva / "copias.json"
    if vieja.is_file() and not destino.exists():
        shutil.copy2(vieja, destino)
        vieja.replace(antigua / "copias.json.migrado")
        return nueva, f"Registro migrado de {antigua} a {nueva}"
    return nueva, ""


RE_REF_CSV = re.compile(r"^[A-Z2-9]{6}$")
RE_FECHA_CSV = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Registro:
    def __init__(self, carpeta: Path):
        carpeta.mkdir(parents=True, exist_ok=True)
        self.ruta = carpeta / "copias.json"
        self._lock = threading.Lock()

    def _lee(self) -> list[dict]:
        if not self.ruta.is_file():
            return []
        return json.loads(self.ruta.read_text(encoding="utf-8"))

    def _escribe(self, copias: list[dict]) -> None:
        tmp = self.ruta.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(copias, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.ruta)

    def lista(self, hoy: date | None = None) -> list[dict]:
        hoy = (hoy or date.today()).isoformat()
        copias = self._lee()
        for c in copias:
            for k, v in (("contacto", ""), ("medio", ""), ("notas", ""), ("marca", True)):   # entradas de la v1.6
                c.setdefault(k, v)
            c["toca_pedir_borrado"] = bool(c["estado"] == "entregada" and c.get("revisar") and c["revisar"] <= hoy)
        return sorted(copias, key=lambda c: (c["fecha"], c["creado"]), reverse=True)

    def anade(self, *, ref: str, destinatario: str, finalidad: str, fecha: str, revisar: str | None,
              intensidad: str, tapado: list[str], caras: int, formato: str, contacto: str = "",
              medio: str = "", notas: str = "", marca: bool = True) -> dict:
        entrada = {"ref": ref, "destinatario": destinatario, "finalidad": finalidad, "fecha": fecha,
                   "revisar": revisar, "contacto": contacto, "medio": medio, "notas": notas[:500],
                   "marca": marca, "intensidad": intensidad if marca else "", "tapado": sorted(set(tapado)),
                   "caras": caras, "formato": formato, "estado": "entregada", "fecha_estado": fecha,
                   "creado": time.time()}
        with self._lock:
            copias = self._lee()
            if any(c["ref"] == ref for c in copias):
                raise ValueError("Referencia repetida")
            copias.append(entrada)
            self._escribe(copias)
        return entrada

    def actualiza(self, ref: str, *, estado: str | None = None, notas: str | None = None,
                  revisar: str | None = "", hoy: date | None = None) -> dict:
        """`revisar=""` deja la fecha como está; None la quita."""
        with self._lock:
            copias = self._lee()
            c = next((c for c in copias if c["ref"] == ref), None)
            if c is None:
                raise KeyError(ref)
            if estado is not None:
                if estado not in ESTADOS:
                    raise ValueError("Estado no válido")
                if estado != c["estado"]:
                    c["estado"], c["fecha_estado"] = estado, (hoy or date.today()).isoformat()
            if notas is not None:
                c["notas"] = notas[:500]
            if revisar != "":
                c["revisar"] = revisar
            self._escribe(copias)
        return c

    def borra(self, ref: str) -> bool:
        with self._lock:
            copias = self._lee()
            quedan = [c for c in copias if c["ref"] != ref]
            if len(quedan) != len(copias):
                self._escribe(quedan)
            return len(quedan) != len(copias)

    def importa_csv(self, texto: str) -> dict:
        """Añade las copias de un CSV exportado por la app (v1.6 o posterior). No sobrescribe:
        las referencias que ya existen se saltan."""
        texto = texto.lstrip("\ufeff")
        filas = list(csv.DictReader(io.StringIO(texto), delimiter=";"))
        if not filas or "Referencia" not in filas[0] or "Destinatario" not in filas[0]:
            raise ValueError("No es un CSV exportado del registro de copias")
        estado_de = {v: k for k, v in ESTADOS.items()}
        medio_de = {v: k for k, v in MEDIOS.items()}
        nuevas, omitidas, errores = 0, 0, []
        with self._lock:
            copias = self._lee()
            existentes = {c["ref"] for c in copias}
            for n, f in enumerate(filas, start=2):
                ref = (f.get("Referencia") or "").strip()
                fecha = (f.get("Fecha de entrega") or "").strip()
                dest, fin = (f.get("Destinatario") or "").strip(), (f.get("Finalidad") or "").strip()
                estado = estado_de.get((f.get("Estado") or "").strip())
                if not RE_REF_CSV.match(ref) or not RE_FECHA_CSV.match(fecha) or not dest or not fin or not estado:
                    errores.append(n)
                    continue
                if ref in existentes:
                    omitidas += 1
                    continue
                marca_col = (f.get("Marca de agua") or f.get("Intensidad") or "").strip()
                revisar = (f.get("Pedir borrado desde") or "").strip()
                fecha_estado = (f.get("Fecha del estado") or "").strip()
                copias.append({
                    "ref": ref, "destinatario": dest[:60], "finalidad": fin[:80], "fecha": fecha,
                    "revisar": revisar if RE_FECHA_CSV.match(revisar) else None,
                    "contacto": (f.get("Persona de contacto") or "").strip()[:80],
                    "medio": medio_de.get((f.get("Medio") or "").strip(), ""),
                    "notas": (f.get("Notas") or "").strip()[:500],
                    "marca": marca_col != "no", "intensidad": marca_col if marca_col in ("fuerte", "suave") else "",
                    "tapado": sorted({t.strip() for t in (f.get("Datos tapados") or "").split(",") if t.strip()}),
                    "caras": int(f["Caras"]) if (f.get("Caras") or "").strip().isdigit() else 1,
                    "formato": "", "estado": estado,
                    "fecha_estado": fecha_estado if RE_FECHA_CSV.match(fecha_estado) else fecha,
                    "creado": time.time(),
                })
                existentes.add(ref)
                nuevas += 1
            if nuevas:
                self._escribe(copias)
        return {"importadas": nuevas, "ya_estaban": omitidas, "filas_con_error": errores}

    def csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Referencia", "Fecha de entrega", "Destinatario", "Persona de contacto", "Medio", "Finalidad",
                    "Estado", "Fecha del estado", "Pedir borrado desde", "Datos tapados", "Marca de agua", "Caras",
                    "Notas"])
        for c in self.lista():
            w.writerow([c["ref"], c["fecha"], c["destinatario"], c["contacto"], MEDIOS.get(c["medio"], c["medio"]),
                        c["finalidad"], ESTADOS[c["estado"]], c["fecha_estado"], c.get("revisar") or "",
                        ", ".join(c["tapado"]), c["intensidad"] if c["marca"] else "no", c["caras"], c["notas"]])
        return "\ufeff" + buf.getvalue()   # BOM: Excel abre bien los acentos
