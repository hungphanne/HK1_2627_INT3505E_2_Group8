import logging

from flask import Blueprint, Flask, jsonify
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from .config import environment
from .database import Database
from .http import configure_http, problem
from .security import bearer_is_valid
from .validation import InputError


def create_service(service, schema, models, operations, overrides=None):
    app = Flask(service, static_folder=None)
    app.config.from_mapping(environment())
    app.config.update(overrides or {})
    app.logger.setLevel(logging.INFO)
    configure_http(app, service)
    policies = {policy for _, _, _, policy, *_ in operations}
    if "user" in policies:
        require_key(app, "JWT_SECRET")
    if policies - {None, "user"}:
        require_key(app, "INTERNAL_JWT_SECRET")

    data = Database(app.config["DATABASE_URL"], schema, models)
    cache = Redis.from_url(app.config["REDIS_URL"], socket_connect_timeout=1, socket_timeout=1)
    app.extensions["data"] = data
    app.extensions["redis"] = cache

    infrastructure = Blueprint("infrastructure", __name__)
    api = Blueprint("api", __name__)

    @infrastructure.get("/healthz")
    def health():
        return jsonify(status="ok", service=service)

    @infrastructure.get("/readyz")
    def ready():
        try:
            data.ping()
            cache.ping()
        except (SQLAlchemyError, RedisError):
            return problem(503, "NOT_READY", "A required dependency is unavailable")
        return jsonify(status="ready", service=service)

    def operation(policy, handler):
        def handle(**route_parameters):
            if policy and not bearer_is_valid(service, policy):
                return problem(401, "UNAUTHORIZED", "A valid bearer token is required")
            if handler is None:
                return problem(501, "NOT_IMPLEMENTED", "Business operation pending implementation")
            return handler(**route_parameters)
        return handle

    @app.errorhandler(InputError)
    def invalid_input(error):
        return problem(error.status, error.code, error.detail)

    for name, method, rule, policy, *handlers in operations:
        api.add_url_rule(rule, name, operation(policy, handlers[0] if handlers else None), methods=[method])
    app.register_blueprint(infrastructure)
    app.register_blueprint(api)
    return app


def require_key(app, name):
    key = app.config.get(name)
    if not key or len(key.encode()) < 32:
        raise RuntimeError(f"{name} must contain at least 32 bytes")
