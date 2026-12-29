# Debian 13 (trixie) explícito: un cambio de Debian no entra sin querer.
# Sin fijar el digest: la reconstrucción semanal recoge los parches de seguridad de la base.
FROM python:3.12-slim-trixie

LABEL org.opencontainers.image.title="anonimizador" \
      org.opencontainers.image.description="Anonimizador local de documentos (es/ca/en) previo a enviar a un LLM"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    HF_HOME=/srv/hf

# OCR: Tesseract (español + catalán + inglés + detección de orientación) y Ghostscript para OCRmyPDF
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-spa tesseract-ocr-cat tesseract-ocr-eng tesseract-ocr-osd \
      ghostscript pngquant \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt constraints.txt ./
# Versiones fijas (compilación reproducible): constraints.txt fija todos los paquetes de Python;
# aquí se fijan torch, los modelos de spaCy y la revisión del modelo GLiNER.
ARG TORCH_VERSION=2.15.0+cpu
ARG SPACY_MODELOS="es_core_news_lg-3.8.0 ca_core_news_md-3.8.0 en_core_web_md-3.8.0"
ARG GLINER_REVISION=1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d
# La app carga GLiNER con esta misma revisión (sin conexión, desde la imagen)
ENV GLINER_REVISION=${GLINER_REVISION}
# Los modelos (spaCy es/ca/en y GLiNER) se descargan AHORA, al construir; en ejecución no se conecta a nada
# PyTorch solo CPU (mucho más ligero que la versión con CUDA) para GLiNER
# (el índice de PyTorch no tiene las últimas versiones de setuptools y filelock: esas dos, antes, de PyPI)
RUN pip install -c constraints.txt setuptools filelock \
 && pip install --index-url https://download.pytorch.org/whl/cpu -c constraints.txt "torch==${TORCH_VERSION}" \
 && pip install -r requirements.txt -c constraints.txt \
 && for m in ${SPACY_MODELOS}; do python -m spacy download "$m" --direct || exit 1; done \
 && python -c "import os; from gliner import GLiNER; GLiNER.from_pretrained('urchade/gliner_multi_pii-v1', revision=os.environ['GLINER_REVISION'])" \
 && pip check \
 && chmod -R a+rX /srv/hf

# En ejecución, nada de descargas: todo debe estar ya en la imagen
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin anon \
 && mkdir -p /data /registro && chown 10001:10001 /data /registro && chmod 700 /data /registro
COPY --chown=root:root app ./app
COPY --chown=root:root VERSION ./VERSION

USER 10001
EXPOSE 8010
HEALTHCHECK --interval=60s --timeout=5s --start-period=90s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8010/salud',timeout=4).status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "1", "--no-server-header"]
