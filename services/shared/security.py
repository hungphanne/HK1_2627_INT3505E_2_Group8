from uuid import UUID

import jwt
from flask import current_app, request


def bearer_is_valid(audience, policy):
    auth = request.authorization
    if auth is None or auth.type != "bearer" or not auth.token or len(auth.token) > 4096:
        return False
    internal = policy != "user"
    key = current_app.config["INTERNAL_JWT_SECRET" if internal else "JWT_SECRET"]
    issuer = "hotelgenie-internal" if internal else "hotelgenie"
    try:
        claims = jwt.decode(auth.token, key, algorithms=["HS256"], issuer=issuer,
                            audience=audience if internal else "hotelgenie-api",
                            options={"require": ["iss", "aud", "sub", "exp"]})
        if internal:
            return claims["sub"] == policy
        UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return False
    return True
