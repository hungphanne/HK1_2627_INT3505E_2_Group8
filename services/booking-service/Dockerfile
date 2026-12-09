FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/services
WORKDIR /app/services/booking-service
COPY services/requirements.txt ../requirements.txt
COPY services/booking-service/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/shared/ ../shared/
COPY services/booking-service/app/ ./app/
COPY services/booking-service/wsgi.py .
COPY docs/contracts/events/booking.*.schema.json ./event_schemas/
COPY docs/contracts/events/*.schema.json ../shared/event_schemas/
USER 10001:10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "wsgi:app"]
