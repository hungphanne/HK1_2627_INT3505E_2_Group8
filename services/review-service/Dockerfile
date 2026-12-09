FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/services
WORKDIR /app/services/review-service
COPY services/requirements.txt ../requirements.txt
COPY services/review-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/shared/ ../shared/
COPY docs/contracts/events/*.schema.json ../shared/event_schemas/
COPY services/review-service/app/ ./app/
COPY services/review-service/wsgi.py services/review-service/worker.py ./
COPY docs/contracts/events/review.*.schema.json ./event_schemas/
USER 10001:10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "wsgi:app"]
