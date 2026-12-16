from shared.factory import create_service, require_key

from .api.routes import OPERATIONS
from .models import MODELS


def create_app(config=None):
    app = create_service("review-service", "review", MODELS, OPERATIONS, config)
    require_key(app, "INTERNAL_JWT_SECRET")
    return app
