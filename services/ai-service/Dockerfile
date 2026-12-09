FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/services
WORKDIR /app/services/ai-service
COPY services/requirements.txt ../requirements.txt
COPY services/ai-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/shared/ ../shared/
COPY docs/contracts/events/*.schema.json ../shared/event_schemas/
COPY services/ai-service/app/ ./app/
COPY services/ai-service/wsgi.py .
COPY services/ai-service/worker.py .
COPY docs/data-design/places_seed.json ./app/data/places_seed.json
USER 10001:10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "wsgi:app"]
