from email_validator import EmailNotValidError, validate_email
from flask import current_app, g, jsonify
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from shared.security import ACCESS_TOKEN_SECONDS, issue_jwt
from shared.validation import InputError, body_fields


# Use the same password verification work for unknown accounts.
DUMMY_HASH = generate_password_hash("dummy-password-for-unknown-accounts")


def credentials(body, registering=False):
    raw_email, password = body["email"], body["password"]
    if not isinstance(raw_email, str) or not isinstance(password, str):
        raise InputError()
    status = 422 if registering else 400
    try:
        email = validate_email(raw_email.strip().lower(), check_deliverability=False).normalized
    except (EmailNotValidError, UnicodeError):
        raise InputError(status, "INVALID_EMAIL", "Email address is invalid") from None
    if len(email) > 255:
        raise InputError(status, "INVALID_EMAIL", "Email address is too long")
    if len(password) > 1024 or (registering and len(password) < 8):
        raise InputError(status, "INVALID_PASSWORD", "Password length is outside the allowed range")
    try:
        password.encode("utf-8")
    except UnicodeError:
        raise InputError(status, "INVALID_PASSWORD", "Password must be valid UTF-8") from None
    return email, password


def public_user(user):
    return jsonify(id=str(user.id), email=user.email, full_name=user.full_name, role=user.role)


def register():
    body = body_fields("email", "password", "full_name")
    email, password = credentials(body, registering=True)
    name = body["full_name"]
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or
            "\x00" in name or any("\ud800" <= char <= "\udfff" for char in name)):
        raise InputError(422, "INVALID_NAME", "Full name must contain 1 to 120 characters")
    db = current_app.extensions["data"]
    user = db.orm["User"](email=email, full_name=name.strip(), password_hash=generate_password_hash(password))
    try:
        with db.session.begin() as session:
            session.add(user)
            session.flush()
            response = public_user(user)
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "uq_auth_users_email_ci":
            raise InputError(409, "EMAIL_ALREADY_EXISTS", "Email is already registered") from None
        raise
    return response, 201


def login():
    email, password = credentials(body_fields("email", "password"))
    db = current_app.extensions["data"]
    user_type = db.orm["User"]
    with db.session() as session:
        user = session.scalar(select(user_type).where(func.lower(user_type.email) == email.lower()))
        if (not check_password_hash(user.password_hash if user else DUMMY_HASH, password)
                or user is None or not user.active or user.role != "customer"):
            raise InputError(401, "INVALID_CREDENTIALS", "Invalid email or password")
        token = issue_jwt(user.id)
    response = jsonify(access_token=token, token_type="Bearer", expires_in=ACCESS_TOKEN_SECONDS)
    response.headers["Cache-Control"] = "no-store"
    return response


def me():
    db = current_app.extensions["data"]
    with db.session() as session:
        user = session.get(db.orm["User"], g.user_id)
        if user is None or not user.active or user.role != "customer":
            raise InputError(401, "UNAUTHORIZED", "Account is unavailable")
        return public_user(user)


OPERATIONS = (
    ("registerUser", "POST", "/api/v1/auth/register", None, register),
    ("issueToken", "POST", "/api/v1/auth/token", None, login),
    ("getCurrentUser", "GET", "/api/v1/users/me", "user", me),
)
