FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

COPY services/_common/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY Server/module4.py ./module4.py
COPY Server/dimensions ./dimensions
COPY Server/policies ./policies
COPY Server/epvl_client.py ./epvl_client.py

COPY services/_common/jobs.py ./jobs.py
COPY services/_common/stream.py ./stream.py
COPY services/m4/app.py ./app.py

# Outputs dir for saved images + JSON narrative bundles; mount a volume to
# make these persist across rebuilds.
RUN mkdir -p ./outputs/module_4

EXPOSE 7014

RUN useradd --create-home --shell /bin/bash svc \
    && chown -R svc:svc /app
USER svc

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; \
urllib.request.urlopen('http://127.0.0.1:7014/health', timeout=2); sys.exit(0)" \
    || exit 1

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7014"]
