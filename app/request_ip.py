"""Safe client IP for audit logging — ASGI scope may omit `client` (some proxies / adapters)."""

from typing import Optional

from starlette.requests import Request


def client_ip(request: Request) -> Optional[str]:
    """Return ``request.client.host`` when the client tuple is present; otherwise ``None``."""
    c = request.client
    if c is None:
        return None
    return c.host
