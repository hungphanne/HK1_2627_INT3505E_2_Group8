from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from flask import current_app, g, request

ACCESS_TOKEN_SECONDS = 900


def token_settings(internal):
    key_name = "INTERNAL_JWT_SECRET" if internal else "JWT_SECRET"
    issuer = "hotelgenie-internal" if internal else "hotelgenie"
    return current_app.config[key_name], issuer


def issue_jwt(subject, audience="hotelgenie-api", lifetime=ACCESS_TOKEN_SECONDS, internal=False):
    key, issuer = token_settings(internal)
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "iss": issuer, "aud": audience, "sub": str(subject), "iat": now,
        "exp": now + timedelta(seconds=lifetime),
    }, key, algorithm="HS256")


def bearer_is_valid(audience, policy):
    auth = request.authorization
    if auth is None or auth.type != "bearer" or not auth.token or len(auth.token) > 4096:
        return False
    internal = policy != "user"
    key, issuer = token_settings(internal)
    try:
        claims = jwt.decode(auth.token, key, algorithms=["HS256"], issuer=issuer,
                            audience=audience if internal else "hotelgenie-api",
                            options={"require": ["iss", "aud", "sub", "exp"]})
        if internal:
            return claims["sub"] == policy
        g.user_id = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return False
    return True
