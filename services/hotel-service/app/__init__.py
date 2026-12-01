from shared.factory import create_service

from .api.routes import OPERATIONS
from .models import MODELS


def create_app(config=None):
    return create_service("hotel-service", "hotel", MODELS, OPERATIONS, config)
