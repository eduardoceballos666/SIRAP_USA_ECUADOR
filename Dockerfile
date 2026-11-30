# SIRAP · API FastAPI + interfaz Vue en una sola imagen.
# Compatible con Hugging Face Spaces (usuario 1000, puerto 7860), Render, Railway o un servidor propio.

# 1) Compilar el frontend Vue
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2) Runtime: recupera la semilla 2 privada al iniciar usando un secreto del Space.
# El mismo detector sirve a los tres perfiles; no se exporta un modelo alternativo.
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH HF_HOME=/home/user/.cache/huggingface \
    SIRAP_DATA_DIR=/home/user/app/data/processed \
    SIRAP_GITHUB_REQUIRED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /home/user/app
RUN chown user:user /home/user/app

COPY --chown=user requirements.txt ./
COPY --chown=user api/requirements.txt api/requirements.txt
RUN pip install --require-hashes -r api/requirements.txt
# Chromium lo usa la consulta de J.D. Power para EE. UU. (api/providers/usa_jdpower.py); SIRAP no lo usa para consultar EcuadorLegalOnline.
RUN PLAYWRIGHT_BROWSERS_PATH=/ms-playwright python -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/*
USER user
# Descarga el OCR (≈5 MB) durante la construcción para que el primer reconocimiento sea inmediato.
RUN python -c "from fast_plate_ocr import LicensePlateRecognizer as R; R('cct-s-v2-global-model')"

COPY --chown=user . .
COPY --chown=user --from=frontend /app/frontend/dist frontend/dist
RUN mkdir -p data/processed

EXPOSE 7860
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-7860}"]

