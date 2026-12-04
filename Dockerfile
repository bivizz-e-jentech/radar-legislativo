FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=America/Sao_Paulo
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY radar/ radar/
COPY sql/ sql/

RUN useradd --create-home radar && mkdir -p /app/data /app/reports && chown -R radar /app
USER radar

EXPOSE 8300
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8300/api/saude')"
CMD ["uvicorn", "radar.web:app", "--host", "0.0.0.0", "--port", "8300", "--proxy-headers"]
