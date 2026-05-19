# EPVL validation service (Step 2).
#
# Build context is the repo root so we can COPY shared code from Server/
# into the service image without duplicating files in-repo.

FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

COPY services/epvl/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# Shared code (single source of truth lives under Server/).
COPY Server/dimensions ./dimensions
COPY Server/policies ./policies
COPY Server/storage.py ./storage.py

# Service-specific code.
COPY services/epvl/jobs.py ./jobs.py
COPY services/epvl/app.py ./app.py

# Calibration cache is writable at runtime — mount a named volume over this
# dir in compose so briefs generated once survive container restarts.
RUN mkdir -p ./calibration_cache ./segmentation_cache

EXPOSE 7001

# Run as non-root for defence-in-depth.
RUN useradd --create-home --shell /bin/bash epvl \
    && chown -R epvl:epvl /app
USER epvl

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; \
urllib.request.urlopen('http://127.0.0.1:7001/health', timeout=2); sys.exit(0)" \
    || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7001"]
