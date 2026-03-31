"""Safe client IP for audit logging (proxy-aware with safe fallbacks)."""

from typing import Optional

from starlette.requests import Request


def client_ip(request: Request) -> Optional[str]:
    """
    Resolve client IP for audit logs.

    Priority:
    1) Proxy headers (X-Forwarded-For, X-Real-IP, CF-Connecting-IP)
    2) ASGI socket peer (request.client.host)
    """
    # Common reverse-proxy header: "client, proxy1, proxy2"
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first

    # Nginx / load balancer direct client hint
    xri = (request.headers.get("x-real-ip") or "").strip()
    if xri:
        return xri

    # Cloudflare
    cfi = (request.headers.get("cf-connecting-ip") or "").strip()
    if cfi:
        return cfi

    c = request.client
    if c is None:
        return None
    return c.host
