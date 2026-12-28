"""Encuadre de la foto de un documento: buscar su contorno, recortarlo y enderezarlo.

Las esquinas van siempre en fracciones (0-1) de la imagen y en el orden: arriba-izquierda,
arriba-derecha, abajo-derecha, abajo-izquierda. La app las propone y el usuario las ajusta.
OpenCV y numpy se importan al usarse (las pruebas de lógica pura no los necesitan).
"""
import json
import math

PROPORCION_TARJETA = 85.6 / 53.98      # DNI, NIE (TIE) y cualquier tarjeta ID-1
PROPORCION = {"dni": PROPORCION_TARJETA, "pasaporte": 125 / 88}   # página de datos (ID-3)
AREA_MINIMA = 0.02                     # un recorte menor que esto es un error


class ErrorEncuadre(Exception):
    pass


def _cruz(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def valida_esquinas(texto_json: str, max_paginas: int) -> list:
    """'[[[x,y]×4] | null, …]' (una entrada por página) → lista de cuadriláteros o None."""
    if not (texto_json or "").strip():
        return []
    try:
        entradas = json.loads(texto_json)
    except ValueError:
        raise ErrorEncuadre("Esquinas no válidas.")
    if not isinstance(entradas, list) or len(entradas) > max_paginas:
        raise ErrorEncuadre("Esquinas no válidas.")
    salida = []
    for e in entradas:
        if e is None:
            salida.append(None)
            continue
        try:
            q = [(float(x), float(y)) for x, y in e]
        except (TypeError, ValueError):
            raise ErrorEncuadre("Esquinas no válidas.")
        if len(q) != 4 or not all(math.isfinite(v) and -0.001 <= v <= 1.001 for p in q for v in p):
            raise ErrorEncuadre("Esquinas no válidas.")
        q = [(min(1.0, max(0.0, x)), min(1.0, max(0.0, y))) for x, y in q]
        # Convexo y sin cruces: los cuatro giros van en el mismo sentido (horario en la imagen)
        if not all(_cruz(q[i], q[(i + 1) % 4], q[(i + 2) % 4]) > 0 for i in range(4)):
            raise ErrorEncuadre("Las esquinas se cruzan: colócalas en las cuatro puntas del documento.")
        area = abs(sum(q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1] for i in range(4))) / 2
        if area < AREA_MINIMA:
            raise ErrorEncuadre("El recorte es demasiado pequeño: separa más las esquinas.")
        salida.append(q)
    return salida


def tamano_salida(q_px: list, lado_max: int, documento: str = "dni") -> tuple[int, int]:
    """Tamaño (ancho, alto) del documento enderezado a partir de sus esquinas en píxeles."""
    d = [math.dist(q_px[i], q_px[(i + 1) % 4]) for i in range(4)]
    ancho, alto = max(d[0], d[2]), max(d[1], d[3])
    # Si se parece al documento elegido, se usa su proporción exacta (la perspectiva la deforma)
    prop, exacta = max(ancho, alto) / max(1.0, min(ancho, alto)), PROPORCION[documento]
    if 0.91 * exacta <= prop <= 1.09 * exacta:
        if ancho >= alto:
            alto = ancho / exacta
        else:
            ancho = alto / exacta
    k = min(1.0, lado_max / max(ancho, alto))
    return max(16, round(ancho * k)), max(16, round(alto * k))


def endereza(im, q: list, lado_max: int, documento: str = "dni"):
    """Imagen de Pillow (RGB) → recorte enderezado (RGB)."""
    import cv2
    import numpy as np
    from PIL import Image

    a = np.asarray(im)
    px = [(x * (im.width - 1), y * (im.height - 1)) for x, y in q]
    w, h = tamano_salida(px, lado_max, documento)
    m = cv2.getPerspectiveTransform(np.float32(px), np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]))
    reduce = max(math.dist(px[0], px[1]), math.dist(px[1], px[2])) > 1.5 * max(w, h)
    return Image.fromarray(cv2.warpPerspective(a, m, (w, h), flags=cv2.INTER_AREA if reduce else cv2.INTER_CUBIC,
                                               borderMode=cv2.BORDER_REPLICATE))


def _ordena(p):
    """Cuatro puntos → horario empezando por la esquina superior izquierda."""
    import numpy as np

    c = p.mean(0)
    p = p[np.argsort(np.arctan2(p[:, 1] - c[1], p[:, 0] - c[0]))]
    return np.roll(p, -int(p.sum(1).argmin()), axis=0)


def _lados(contorno, vertices):
    """Afina las esquinas: ajusta una recta a cada lado y las cruza (las tarjetas tienen las puntas redondas)."""
    import cv2
    import numpy as np

    pts = contorno.reshape(-1, 2).astype(np.float32)
    rectas = []
    for i in range(4):
        a, b = vertices[i], vertices[(i + 1) % 4]
        v = b - a
        largo = float(np.linalg.norm(v))
        if largo < 10:
            return vertices
        v = v / largo
        t = (pts - a) @ v
        dist = np.abs((pts - a) @ np.array([-v[1], v[0]], np.float32))
        cerca = pts[(t > 0.15 * largo) & (t < 0.85 * largo) & (dist < 0.03 * largo)]
        if len(cerca) < 8:
            rectas.append((a, v))
            continue
        vx, vy, x0, y0 = cv2.fitLine(cerca, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        rectas.append((np.array([x0, y0]), np.array([vx, vy])))
    nuevas = []
    for i in range(4):
        (p, u), (r, s) = rectas[i - 1], rectas[i]
        det = u[0] * s[1] - u[1] * s[0]
        if abs(det) < 0.2:
            return vertices
        k = ((r[0] - p[0]) * s[1] - (r[1] - p[1]) * s[0]) / det
        nuevas.append(p + k * u)
    nuevas = np.array(nuevas, np.float32)
    limite = 0.06 * float(np.linalg.norm(vertices[0] - vertices[2]))
    return nuevas if np.abs(nuevas - vertices).max() < limite else vertices


def busca_contorno(im, documento: str = "dni") -> list | None:
    """Esquinas del documento en una imagen de Pillow (RGB), o None si no se ve claro."""
    import cv2
    import numpy as np

    k = min(1.0, 900 / max(im.size))
    a = np.asarray(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))))
    alto, ancho = a.shape[:2]
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
    bordes = []
    for canal in cv2.split(lab):
        suave = cv2.bilateralFilter(cv2.medianBlur(canal, 7), 7, 40, 7)
        for bajo, alto_c in ((12, 36), (30, 90), (60, 180)):
            bordes.append(cv2.dilate(cv2.Canny(suave, bajo, alto_c), np.ones((5, 5), np.uint8)))
        _, otsu = cv2.threshold(suave, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        nucleo = np.ones((9, 9), np.uint8)
        for m in (otsu, 255 - otsu):
            bordes.append(cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_CLOSE, nucleo), cv2.MORPH_OPEN, nucleo))

    # Gradiente por canal, para medir si bajo cada lado propuesto hay de verdad un borde
    grad = np.zeros((alto, ancho), np.float32)
    for canal in cv2.split(cv2.GaussianBlur(lab, (5, 5), 0)):
        gx, gy = cv2.Sobel(canal, cv2.CV_32F, 1, 0), cv2.Sobel(canal, cv2.CV_32F, 0, 1)
        grad = np.maximum(grad, cv2.magnitude(gx, gy))
    grad = cv2.dilate(grad, np.ones((5, 5), np.uint8))
    fuerte = max(12.0, float(np.percentile(grad, 70)))

    mejor, mejor_nota = None, 0.0
    for m in bordes:
        for c in cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]:
            casco = cv2.convexHull(c)
            area = cv2.contourArea(casco) / (ancho * alto)
            if not 0.06 <= area <= 0.97:
                continue
            per = cv2.arcLength(casco, True)
            q = next((x for x in (cv2.approxPolyDP(casco, e * per, True) for e in (0.02, 0.03, 0.045, 0.06))
                      if len(x) == 4), None)
            if q is None:
                continue
            v = _ordena(_lados(c, _ordena(q.reshape(4, 2).astype(np.float32))))
            d = [float(np.linalg.norm(v[i] - v[(i + 1) % 4])) for i in range(4)]
            if min(d) < 30:
                continue
            w, h = (d[0] + d[2]) / 2, (d[1] + d[3]) / 2
            prop = max(w, h) / min(w, h)
            if not 1.2 <= prop <= 2.0 or max(d[0], d[2]) > 1.6 * min(d[0], d[2]) or max(d[1], d[3]) > 1.6 * min(d[1], d[3]):
                continue
            # Un lado que coincide con el borde de la foto no es un borde del documento
            marco = sum(1 for i in range(4) for eje, lim in ((0, ancho), (1, alto)) for b in (0, lim - 1)
                        if abs(v[i][eje] - b) < 6 and abs(v[(i + 1) % 4][eje] - b) < 6)
            if marco > 1:
                continue
            apoyo = []
            for i in range(4):
                t = np.linspace(0.08, 0.92, 60)[:, None]
                p = np.rint(v[i] * (1 - t) + v[(i + 1) % 4] * t).astype(int)
                p[:, 0] = p[:, 0].clip(0, ancho - 1)
                p[:, 1] = p[:, 1].clip(0, alto - 1)
                apoyo.append(float((grad[p[:, 1], p[:, 0]] > fuerte).mean()))
            if min(apoyo) < 0.35:
                continue
            forma = math.exp(-abs(math.log(prop / PROPORCION[documento])) * 4)
            # Entre candidatos parecidos gana el mayor: así no se queda con un recuadro interior
            nota = (sum(apoyo) / 4) ** 2 * forma * math.sqrt(area) * (0.6 if marco else 1.0)
            if nota > mejor_nota:
                mejor, mejor_nota = v, nota
    if mejor is None or mejor_nota < 0.08:
        return None
    return [[round(min(1.0, max(0.0, float(x) / (ancho - 1))), 5), round(min(1.0, max(0.0, float(y) / (alto - 1))), 5)]
            for x, y in mejor]


def busca_foto(im) -> tuple[float, float, float, float] | None:
    """Foto de la persona en un documento ya derecho: (x, y, w, h) en fracciones, o None."""
    import cv2
    import numpy as np

    k = min(1.0, 1000 / max(im.size))
    g = cv2.cvtColor(np.asarray(im.resize((round(im.width * k), round(im.height * k)))), cv2.COLOR_RGB2GRAY)
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if detector.empty():
        return None
    caras = detector.detectMultiScale(cv2.equalizeHist(g), 1.1, 6, minSize=(round(g.shape[1] * 0.08),) * 2)
    if not len(caras):
        return None
    x, y, w, h = max(caras, key=lambda c: c[2] * c[3])   # la foto principal, no la pequeña
    x0, x1 = max(0, x - 0.35 * w), min(g.shape[1], x + 1.35 * w)
    y0, y1 = max(0, y - 0.55 * h), min(g.shape[0], y + 1.6 * h)
    return x0 / g.shape[1], y0 / g.shape[0], (x1 - x0) / g.shape[1], (y1 - y0) / g.shape[0]
