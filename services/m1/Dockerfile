# M1 service — Age-Based Text Simplification.
# Build context is the repo root so we can pull Server/ + services/_common/.

FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

COPY services/_common/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# EPVL client + dimensions (for the fallback path) + the module itself.
# Dimensions are copied so CrossDimensionalValidator is importable even
# when EPVL_SERVICE_URL is unset (dev fallback).
COPY Server/module1.py ./module1.py
COPY Server/dimensions ./dimensions
COPY Server/policies ./policies
COPY Server/epvl_client.py ./epvl_client.py

# Shared service infra.
COPY services/_common/jobs.py ./jobs.py
COPY services/_common/stream.py ./stream.py
COPY services/m1/app.py ./app.py

EXPOSE 7011

RUN useradd --create-home --shell /bin/bash svc \
    && chown -R svc:svc /app
USER svc

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; \
urllib.request.urlopen('http://127.0.0.1:7011/health', timeout=2); sys.exit(0)" \
    || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7011"]
