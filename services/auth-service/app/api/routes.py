"""Phase 1 routes copied from the public and internal contracts."""

OPERATIONS = (
    ("registerUser", "POST", "/api/v1/auth/register", None),
    ("issueToken", "POST", "/api/v1/auth/token", None),
    ("getCurrentUser", "GET", "/api/v1/users/me", "user"),
)
