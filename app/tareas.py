"""Análisis en segundo plano: de uno en uno, con progreso y cancelable.

El análisis de un documento largo tarda minutos. Aquí se hace en un hilo aparte: la web pregunta cómo
va, se puede cerrar la página sin perder el trabajo y, si llegan dos documentos a la vez, el segundo
espera su turno (los modelos ya usan todos los hilos que tiene asignados el contenedor).
"""
import queue
import threading
import time
import traceback
from collections.abc import Callable

GUARDA_S = 3600      # cuánto se recuerda cómo acabó una tarea que falló o se canceló


class Cancelada(Exception):
    pass


class Tarea:
    def __init__(self, id_: str, nombre: str, trabajo: Callable[["Tarea"], None]):
        self.id, self.nombre, self.creado = id_, nombre, time.time()
        self.estado = "en_cola"            # en_cola → en_curso → listo | error | cancelada
        self.fase, self.hecho, self.total = "", 0, 0
        self.error, self.fin = "", 0.0
        self._trabajo = trabajo
        self._cancelar = threading.Event()

    def avanza(self, fase: str, hecho: int = 0, total: int = 0) -> None:
        """La llama el propio trabajo; aquí es donde una cancelación surte efecto."""
        self.comprueba()
        self.fase, self.hecho, self.total = fase, hecho, total

    def comprueba(self) -> None:
        if self._cancelar.is_set():
            raise Cancelada

    @property
    def activa(self) -> bool:
        return self.estado == "en_curso" or (self.estado == "en_cola" and not self._cancelar.is_set())


class Cola:
    def __init__(self, errores_previstos: tuple[type[Exception], ...] = ()):
        self._tareas: dict[str, Tarea] = {}
        self._cola: queue.Queue[Tarea] = queue.Queue()
        self._lock = threading.Lock()
        self._previstos = errores_previstos
        threading.Thread(target=self._bucle, daemon=True, name="analisis").start()

    def lanza(self, tarea: Tarea) -> None:
        with self._lock:
            limite = time.time() - GUARDA_S
            for k in [k for k, t in self._tareas.items() if t.fin and t.fin < limite]:
                del self._tareas[k]
            self._tareas[tarea.id] = tarea
        self._cola.put(tarea)

    def cancela(self, id_: str) -> bool:
        """True si estaba pendiente o en marcha."""
        with self._lock:
            t = self._tareas.get(id_)
            if t is None or not t.activa:
                return False
            t._cancelar.set()
            return True

    def activas(self) -> set[str]:
        with self._lock:
            return {k for k, t in self._tareas.items() if t.activa}

    def estado(self, id_: str) -> dict | None:
        with self._lock:
            t = self._tareas.get(id_)
            if t is None:
                return None
            delante = sum(1 for o in self._tareas.values() if o.activa and o.creado < t.creado) if t.estado == "en_cola" else 0
        estado = "cancelada" if t.estado == "en_cola" and not t.activa else t.estado
        return {"id": t.id, "nombre": t.nombre, "estado": estado, "fase": t.fase, "hecho": t.hecho, "total": t.total,
                "error": t.error, "segundos": round((t.fin or time.time()) - t.creado), "creado": t.creado,
                "delante": delante}

    def pendientes(self) -> list[dict]:
        return [e for e in (self.estado(i) for i in sorted(self.activas())) if e]

    def _bucle(self) -> None:
        while True:
            t = self._cola.get()
            try:
                if not t._cancelar.is_set():
                    t.estado = "en_curso"
                t._trabajo(t)        # también si ya está cancelada: es quien borra el archivo subido
                t.estado = "listo"
            except Cancelada:
                t.estado = "cancelada"
            except self._previstos as e:
                t.error, t.estado = str(e), "error"
            except Exception:
                traceback.print_exc()
                t.error, t.estado = "Ha fallado el análisis. El detalle está en el registro del contenedor.", "error"
            finally:
                t.fin = time.time()
                t._trabajo = None        # suelta lo que tuviera capturado
