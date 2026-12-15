FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY aircraft_watch/ ./aircraft_watch/

VOLUME ["/app/data"]

CMD ["python", "-m", "aircraft_watch.ingest"]
