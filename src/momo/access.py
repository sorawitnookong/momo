"""Who may reach the panel at all, before any password is asked."""

import ipaddress
import socket
from urllib.parse import urlsplit

# Loopback and home networks. Radmin VPN is deliberately not here: only friends the admin added get in from it.
RADMIN = ipaddress.ip_network("26.0.0.0/8")
ALLOWED = [
    ipaddress.ip_network(n)
    for n in ("127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
]


def _ip(text: str):
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def ip_allowed(text: str) -> bool:
    ip = _ip(text)
    return ip is not None and any(ip.version == n.version and ip in n for n in ALLOWED)


def is_radmin(text: str) -> bool:
    ip = _ip(text)
    return ip is not None and ip.version == 4 and ip in RADMIN


def is_loopback(text: str) -> bool:
    ip = _ip(text)
    return ip is not None and ip.is_loopback


def host_allowed(host: str) -> bool:
    """Only addresses and this PC's own name, so another site's domain can't be pointed at us."""
    try:
        name = urlsplit("//" + host).hostname or ""
    except ValueError:
        return False
    return name in ("localhost", socket.gethostname().lower()) or _ip(name) is not None


class AccessMiddleware:
    def __init__(self, app, also=lambda ip: False):
        self.app, self.also = app, also

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        ip = (scope.get("client") or ("",))[0]
        ok = (ip_allowed(ip) or self.also(ip)) and host_allowed(host)
        if scope["type"] == "websocket" or scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            ok = ok and urlsplit(headers.get("origin", "")).netloc.lower() == host.lower()
        if ok:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 4403})
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b'{"detail":"not allowed from here"}'})
