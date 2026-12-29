"""Trabajos y conversaciones en el volumen de datos: leer, listar, borrar y caducar.

Un trabajo es una carpeta (`trabajos/<id>`) con el PDF de trabajo, lo detectado y el resultado.
Una conversación (`conversaciones/<id>.json`) agrupa los documentos que comparten marcadores y
guarda la tabla marcador → dato real, que hace falta para volver a poner los nombres.
"""
import json
import re
import shutil
import threading
import time
from pathlib import Path

RE_ID = re.compile(r"^[0-9a-f]{32}$")


class IdNoValido(Exception):
    pass


class NoEncontrado(Exception):
    pass


class ErrorBorrado(Exception):
    pass


def escribe_json(ruta: Path, datos) -> None:
    """Escritura atómica: si se corta a medias, queda la versión anterior."""
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


class Almacen:
    def __init__(self, base: Path, retencion_dias: float):
        self.trabajos = base / "trabajos"
        self.conversaciones = base / "conversaciones"
        self.trabajos.mkdir(parents=True, exist_ok=True)
        self.conversaciones.mkdir(parents=True, exist_ok=True)
        self.retencion_s = retencion_dias * 86400
        self.lock = threading.RLock()      # protege las conversaciones (se leen, cambian y guardan)

    # ----- Conversaciones -----
    def _ruta_conv(self, cid: str) -> Path:
        if not RE_ID.match(cid):
            raise IdNoValido
        f = self.conversaciones / f"{cid}.json"
        if not f.is_file():
            raise NoEncontrado("Conversación no encontrada (puede haber caducado)")
        return f

    def lee_conv(self, cid: str) -> dict:
        return json.loads(self._ruta_conv(cid).read_text(encoding="utf-8"))

    def guarda_conv(self, conv: dict) -> None:
        conv["actualizado"] = time.time()
        escribe_json(self.conversaciones / f"{conv['id']}.json", conv)

    def lista_conversaciones(self) -> list[dict]:
        salida = []
        for f in self.conversaciones.glob("*.json"):
            c = json.loads(f.read_text(encoding="utf-8"))
            salida.append({"id": c["id"], "nombre": c["nombre"], "actualizado": c["actualizado"],
                           "documentos": [x["nombre"] for x in c["documentos"]], "marcadores": len(c["mapa"])})
        return sorted(salida, key=lambda c: c["actualizado"], reverse=True)

    # ----- Trabajos -----
    def nuevo(self, job: str) -> Path:
        d = self.trabajos / job
        d.mkdir(mode=0o700)
        return d

    def dir(self, job: str) -> Path:
        if not RE_ID.match(job):
            raise IdNoValido
        d = self.trabajos / job
        if not (d / "info.json").is_file():
            raise NoEncontrado("Documento no encontrado (puede haber caducado)")
        return d

    def lee(self, job: str, nombre: str, defecto=None):
        f = self.dir(job) / nombre
        if defecto is not None and not f.is_file():
            return defecto
        return json.loads(f.read_text(encoding="utf-8"))

    def caduca(self, job: str) -> float:
        return self.dir(job).stat().st_mtime + self.retencion_s

    def documentos(self) -> list[dict]:
        """Documentos analizados que siguen en el NAS, los más recientes primero."""
        salida = []
        for d in self.trabajos.iterdir():
            try:
                info = json.loads((d / "info.json").read_text(encoding="utf-8"))
                salida.append({"id": info["id"], "nombre": info["nombre"], "creado": info["creado"],
                               "paginas": info["paginas"], "conversacion": info["conversacion"],
                               "estado": "listo" if (d / "texto.txt").is_file() else "revisar",
                               "caduca": d.stat().st_mtime + self.retencion_s})
            except (OSError, ValueError, KeyError):
                continue      # a medio analizar, o borrado mientras se listaba
        return sorted(salida, key=lambda x: x["creado"], reverse=True)

    # ----- Borrado: o se borra de verdad o se dice que no -----
    @staticmethod
    def borra_carpeta(d: Path) -> None:
        try:
            shutil.rmtree(d)
        except FileNotFoundError:
            pass
        except OSError as e:
            raise ErrorBorrado(f"No se ha podido borrar el documento del NAS ({e.strerror or e}).") from e
        if d.exists():
            raise ErrorBorrado("No se ha podido borrar el documento del NAS.")

    def borra_documento(self, job: str) -> None:
        """Borra un documento y, si era el último de su conversación, también la tabla de marcadores."""
        with self.lock:
            cid = self.lee(job, "info.json")["conversacion"]
            self.borra_carpeta(self.trabajos / job)
            try:
                conv = self.lee_conv(cid)
            except NoEncontrado:
                return
            conv["documentos"] = [x for x in conv["documentos"] if x["id"] != job
                                  and (self.trabajos / x["id"]).is_dir()]
            if conv["documentos"]:
                self.guarda_conv(conv)
            else:
                self._quita_conv(cid)

    def borra_conversacion(self, cid: str) -> None:
        with self.lock:
            for doc in self.lee_conv(cid)["documentos"]:
                if RE_ID.match(doc["id"]):
                    self.borra_carpeta(self.trabajos / doc["id"])
            self._quita_conv(cid)

    def _quita_conv(self, cid: str) -> None:
        try:
            self._ruta_conv(cid).unlink()
        except OSError as e:
            raise ErrorBorrado(f"No se ha podido borrar la tabla de marcadores ({e.strerror or e}).") from e

    # ----- Caducidad -----
    def limpia(self, activos: set[str] = frozenset(), ahora: float | None = None) -> int:
        """Borra lo que ha pasado del plazo. Devuelve cuántos documentos ha borrado."""
        limite = (ahora or time.time()) - self.retencion_s
        n = 0
        with self.lock:
            for d in list(self.trabajos.iterdir()):
                try:
                    if d.is_dir() and d.name not in activos and d.stat().st_mtime < limite:
                        self.borra_carpeta(d)
                        n += 1
                except (OSError, ErrorBorrado) as e:
                    print(f"Limpieza: no se ha podido borrar un documento caducado ({e})", flush=True)
            for f in list(self.conversaciones.glob("*.json")):
                try:
                    docs = json.loads(f.read_text(encoding="utf-8"))["documentos"]
                    if f.stat().st_mtime < limite and not any((self.trabajos / x["id"]).is_dir() for x in docs):
                        f.unlink()
                except (OSError, ValueError, KeyError) as e:
                    print(f"Limpieza: conversación ilegible ({e})", flush=True)
        return n

    def limpia_interrumpidos(self) -> int:
        """Al arrancar: carpetas sin `info.json`, de un análisis que se cortó (contienen el original)."""
        n = 0
        for d in list(self.trabajos.iterdir()):
            if d.is_dir() and not (d / "info.json").is_file():
                try:
                    self.borra_carpeta(d)
                    n += 1
                except ErrorBorrado as e:
                    print(f"Limpieza: {e}", flush=True)
        return n


def trae_listas(nueva: Path, antigua: Path, nombres: tuple[str, ...]) -> list[str]:
    """Pasa las listas a su carpeta nueva (la que entra en la copia de seguridad). Devuelve las copiadas.

    La carpeta antigua se deja como está, para poder volver a la versión anterior; si después de volver
    se editan allí, al actualizar de nuevo gana la más reciente (la fecha se conserva al copiar).
    """
    nueva.mkdir(parents=True, exist_ok=True)
    copiadas = []
    if nueva == antigua:
        return copiadas
    for n in nombres:
        vieja, destino = antigua / f"{n}.txt", nueva / f"{n}.txt"
        if vieja.is_file() and (not destino.exists() or vieja.stat().st_mtime > destino.stat().st_mtime + 1):
            tmp = destino.with_name(destino.name + ".tmp")
            shutil.copy2(vieja, tmp)
            tmp.replace(destino)
            copiadas.append(n)
    return copiadas
