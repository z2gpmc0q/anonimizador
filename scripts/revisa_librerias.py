"""Revisa si las librerías fijadas tienen avisos de seguridad conocidos (lo ejecuta GitHub cada lunes).

Uso: python3 scripts/revisa_librerias.py [informe.md]
Lee constraints.txt y la versión de torch del Dockerfile, y consulta la base de datos de PyPI con pip-audit.
Los avisos de scripts/avisos-aceptados.txt no cuentan. Sale con 1 si queda alguno que tenga arreglo.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def aceptados(texto: str) -> set[str]:
    return {t for linea in texto.splitlines() if (t := linea.partition("#")[0].strip())}


def resume(datos: dict, ignora: set[str]) -> tuple[list[dict], list[dict]]:
    """(con arreglo, sin arreglo todavía): [{nombre, version, arreglo, avisos}]"""
    con, sin = [], []
    for d in datos.get("dependencies", []):
        vistos, arreglos, pendientes = [], [], False
        for v in d.get("vulns", []):
            if ignora & {v["id"], *v.get("aliases", [])} or v["id"] in vistos:
                continue
            vistos.append(v["id"])
            arreglos += v.get("fix_versions", [])
            pendientes = pendientes or bool(v.get("fix_versions"))
        if vistos:
            mejor = max(arreglos, key=lambda x: [int(n) for n in re.findall(r"\d+", x)], default="")
            (con if pendientes else sin).append(
                {"nombre": d["name"], "version": d["version"], "arreglo": mejor, "avisos": vistos})
    return con, sin


def informe(con: list[dict], sin: list[dict]) -> str:
    lineas = ["Revisión automática de las librerías que lleva dentro el Anonimizador.", ""]
    if con:
        lineas += ["**Hay que actualizar:**", "", "| Librería | Ahora | Corregido en | Avisos |", "|---|---|---|---|"]
        lineas += [f"| {d['nombre']} | {d['version']} | {d['arreglo']} | {', '.join(d['avisos'])} |" for d in con]
        lineas += ["", "**Qué hacer:** pídele a Claude «actualiza las librerías del Anonimizador y publica una versión nueva». "
                   "No es urgente por sí solo: la app no es accesible desde Internet.", ""]
    if sin:
        lineas += ["Con aviso pero sin versión corregida todavía: "
                   + ", ".join(f"{d['nombre']} {d['version']} ({', '.join(d['avisos'])})" for d in sin) + ".", ""]
    if not con and not sin:
        lineas += ["Sin avisos pendientes.", ""]
    return "\n".join(lineas)


if __name__ == "__main__":
    torch = re.search(r"TORCH_VERSION=([\d.]+)", (RAIZ / "Dockerfile").read_text())
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write((RAIZ / "constraints.txt").read_text() + f"\ntorch=={torch.group(1)}\n")
        f.flush()
        r = subprocess.run(["pip-audit", "-r", f.name, "--no-deps", "--disable-pip", "-f", "json", "--progress-spinner", "off"],
                           capture_output=True, text=True)
    if not r.stdout.strip():
        sys.exit(f"pip-audit no ha respondido:\n{r.stderr[-1500:]}")
    con, sin = resume(json.loads(r.stdout), aceptados((RAIZ / "scripts/avisos-aceptados.txt").read_text()))
    texto = informe(con, sin)
    print(texto)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(texto, encoding="utf-8")
    sys.exit(bool(con))
