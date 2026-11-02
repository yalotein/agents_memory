"""Validation helpers for document-engine connection settings."""


def require_explicit_password(config: dict, backend: str) -> str:
    password = config.get("password")
    if not isinstance(password, str) or not password.strip():
        raise ValueError(f"{backend} password must be explicitly configured")
    return password
