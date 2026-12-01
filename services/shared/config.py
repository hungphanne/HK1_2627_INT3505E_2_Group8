import os

from sqlalchemy import URL


def environment():
    return {
        "DATABASE_URL": URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            host=os.getenv("DB_HOST", "postgres"),
            port=int(os.getenv("DB_PORT", "5432")),
            database=os.getenv("DB_NAME", "hotelgenie"),
        ),
        "REDIS_URL": os.getenv("REDIS_URL", "redis://redis:6379/0"),
        "JWT_SECRET": os.getenv("JWT_SECRET"),
        "INTERNAL_JWT_SECRET": os.getenv("INTERNAL_JWT_SECRET"),
        "MAX_CONTENT_LENGTH": 64 * 1024,
        "DEBUG": False,
    }
