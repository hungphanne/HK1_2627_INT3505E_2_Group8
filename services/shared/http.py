import json
from http import HTTPStatus
from uuid import uuid4

from flask import g, jsonify, request
from werkzeug.exceptions import HTTPException


def problem(status, code, detail):
    response = jsonify(type="about:blank", title=HTTPStatus(status).phrase, status=status,
                       code=code, detail=detail, request_id=g.request_id)
    response.status_code = status
    response.content_type = "application/problem+json"
    if status == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    return response


def configure_http(app, service):
    @app.before_request
    def get_request_id():
        # Generate an ID locally rather than logging arbitrary caller input.
        g.request_id = str(uuid4())

    @app.after_request
    def log_response(response):
        response.headers["X-Request-ID"] = g.request_id
        if request.endpoint not in {"infrastructure.health", "infrastructure.ready"}:
            app.logger.info(json.dumps({
                "event": "request_completed", "service": service,
                "operation": request.endpoint, "status": response.status_code,
                "request_id": g.request_id,
            }))
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = problem(error.code, error.name.upper().replace(" ", "_"), error.name)
        if error.code == 405:
            response.headers["Allow"] = error.get_response().headers["Allow"]
        return response

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.error(json.dumps({"event": "request_failed", "service": service,
                                     "request_id": g.request_id, "kind": type(error).__name__}))
        return problem(500, "INTERNAL_ERROR", "An unexpected error occurred")
