"""Freno a los intentos de acceso: tras varios fallos seguidos desde una dirección, no se comprueba nada más.

Durante el bloqueo se rechaza también la contraseña correcta: si no, quien va probando sabría que ha
acertado. Las sesiones ya abiertas («Recordarme») no se ven afectadas, y reiniciar el contenedor lo quita.
"""
import math
import threading
import time
from collections.abc import Callable


class Bloqueado(Exception):
    def __init__(self, segundos: float):
        self.segundos = max(1, math.ceil(segundos))
        super().__init__(f"Demasiados intentos fallidos. Espera {math.ceil(self.segundos / 60)} min y vuelve a probar.")


class Freno:
    def __init__(self, maximo: int = 10, ventana_s: float = 900):
        self.maximo, self.ventana = maximo, ventana_s
        self._fallos: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def intenta(self, origen: str, comprueba: Callable[[], bool], ahora: float | None = None) -> bool:
        """Ejecuta `comprueba` si el origen no está bloqueado. Lanza `Bloqueado` si lo está."""
        t = time.time() if ahora is None else ahora
        with self._lock:         # comprobar y anotar van juntos: no se pueden colar intentos en paralelo
            for k in [k for k, v in self._fallos.items() if v[-1] < t - self.ventana]:
                del self._fallos[k]
            fallos = [f for f in self._fallos.get(origen, []) if f >= t - self.ventana]
            if len(fallos) >= self.maximo:
                raise Bloqueado(fallos[-self.maximo] + self.ventana - t)
            if comprueba():
                return True
            self._fallos[origen] = [*fallos, t]
            return False
