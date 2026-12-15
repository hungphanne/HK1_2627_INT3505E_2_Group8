FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY infra/db/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY infra/db/migrate.py .
COPY docs/data-design/001_initial.sql docs/data-design/002_demo_seed.sql docs/data-design/003_booking_creation_response.sql docs/data-design/004_booking_event_audit.sql docs/data-design/005_booking_stream_retry.sql docs/data-design/006_moderation_stream_retry.sql docs/data-design/007_review_booking.sql ./sql/
USER 10001:10001
CMD ["python", "migrate.py"]
