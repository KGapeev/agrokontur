FROM python:3.15-slim-bookworm@sha256:96599df822d0e1c6bb700014a05c7f3c8cabc6e0f7ff3c4f9f69cee033b4b5d9

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AGRO_DATA_DIR=/var/lib/agrokontur \
    AGRO_PORT=8741 \
    AGRO_GEOCODER=off \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_PORT=8741 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import streamlit, geopandas, shapely, pyogrio, openpyxl, PIL, argon2, reportlab"

COPY src ./src
# Файл библиотеки содержит нулевые байты и при копировании с Windows обрезался.
# В образ он попадает сжатым и распаковывается уже внутри.
RUN python -c "import gzip, pathlib; root=pathlib.Path('/app/src/agrokontur/ui/map_component/frontend'); blob=gzip.decompress((root/'maplibre-gl.js.gz').read_bytes()); target=root/'maplibre-gl.js'; target.write_bytes(blob); (root/'maplibre-gl.js.gz').unlink(); assert len(blob)>900_000, len(blob)"
COPY data/contours/territories.gpkg data/contours/municipalities.gpkg data/contours/districts.csv data/contours/subject_district.csv data/contours/settlements.csv data/contours/
# xlsx — образование, выборка и запасная выгрузка. sqlite — состав компаний.
# db — бюллетень населения. csv остаётся запасным файлом численности.
COPY data/raw/*.xlsx data/raw/*.csv data/raw/*.sqlite data/raw/*.db data/raw/
COPY .streamlit ./.streamlit

RUN useradd --uid 10001 --create-home --home-dir /home/app app \
    && mkdir -p /var/lib/agrokontur \
    && chown -R app:app /var/lib/agrokontur /home/app /app

ENV HOME=/home/app
USER app

EXPOSE 8741

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8741/_stcore/health')"

CMD ["python", "-m", "streamlit", "run", "src/agrokontur/ui/app.py", "--server.address", "0.0.0.0", "--server.port", "8741", "--server.headless", "true", "--server.fileWatcherType", "none"]
