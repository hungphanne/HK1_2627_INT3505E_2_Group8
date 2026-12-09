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
USER 10001:10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "wsgi:app"]
