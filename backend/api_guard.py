"""The outer walls of the API: the size of a request body, the pace of the clients' writes, and one shape for every error.

1. BODY LIMIT. Any request body over BODY_MAX (1 MB) is refused with 413 {"code": "payload_too_large"}, from the Content-Length header or,
   when the body comes in chunks without it, as soon as the bytes read pass the limit. The upload routes have their own, bigger, limits
   (images.py: 15 MB, the video route: 300 MB) and are left out of this one.
2. CLIENT WRITES. Every write of a signed-in person (a pack request, a change of date, the profile, the photo, the account, the language,
   the deletion request, the inbox...) is limited per account AND per address (a second barrier), in the database (rate_limit_hits:
   shared by every instance, kept across restarts, old rows cleaned by the daily job). Over the limit: 429 {"code": "rate_limited"} with
   Retry-After. The account is read from the login token only to count (its signature is checked by the route itself, never trusted here).
3. ERROR SHAPE. Every error answers {"detail": {"code": "...", "message": "..."}}. A route that raises a plain text keeps its HTTP status;
   the text becomes the message and the code comes from the status (CODES). error() builds one directly.
"""
import base64
import hashlib
import json
import re

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import web_safety

BODY_MAX = 1024 * 1024
# the routes that carry files: they have their own limit (and are read in chunks by their own code)
UPLOADS = [re.compile(path) for path in (r"/landing-page/upload-image", r"/landing-page/upload-video", r"/profile/\d+/photo")]

WINDOW = 600                                         # 10 minutes
USER_LIMIT = web_safety.env_int("CLIENT_WRITE_LIMIT", 60)
IP_LIMIT = web_safety.env_int("CLIENT_WRITE_IP_LIMIT", 150)
INBOX_USER_LIMIT = web_safety.env_int("INBOX_WRITE_LIMIT", 120)
CLIENT_WRITES = re.compile(r"/(client-requests|users|profile/\d+(/photo)?|me/.+)")
INBOX_WRITES = re.compile(r"/inbox(/.*)?")
user_limit = web_safety.SharedRateLimit("client_write_user", USER_LIMIT, WINDOW)
ip_limit = web_safety.SharedRateLimit("client_write_ip", IP_LIMIT, WINDOW)
inbox_limit = web_safety.SharedRateLimit("inbox_write_user", INBOX_USER_LIMIT, WINDOW)

# the code of an error raised with a plain text, by its status (a 404 of a route is "missing": "not_found" is only the path that does not
# exist, which the admin panel reads as an expired login)
CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "missing", 405: "method_not_allowed", 409: "conflict",
         410: "gone", 413: "payload_too_large", 415: "unsupported_media_type", 422: "invalid", 429: "rate_limited",
         500: "internal_error", 502: "unavailable", 503: "unavailable", 504: "unavailable"}
TOO_LARGE = "El contenido enviado es demasiado grande. / The request is too large."
TOO_MANY = "Demasiadas peticiones. Inténtalo de nuevo en unos minutos. / Too many requests. Please try again in a few minutes."


def error(status, code, message, headers=None, **extra):
    """An HTTPException in the one shape of the API."""
    return HTTPException(status_code=status, detail={"code": code, "message": message, **extra}, headers=headers)


def common_shape(status, detail):
    """The detail of any error in the shape {"code", "message", ...}: a text becomes the message, a dict without a code gets one."""
    code = CODES.get(status, "error")
    if isinstance(detail, dict):
        return detail if detail.get("code") else {"code": code, **detail, "message": str(detail.get("message") or "")}
    if isinstance(detail, str):
        return {"code": code, "message": detail}
    return {"code": code, "message": ""}


def validation_detail(errors):
    """A 422 of a body that does not match its model: the field and the kind of problem, never the value that was sent."""
    return {"code": "validation_error", "message": "Datos no válidos. / Invalid data.",
            "fields": [{"loc": list(item.get("loc", [])), "msg": item.get("msg"), "type": item.get("type")} for item in errors]}


class BodyLimit:
    """ASGI middleware: the body of any request over BODY_MAX is refused with 413 (the upload routes are left to their own limits)."""

    def __init__(self, app, max_bytes=BODY_MAX):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS") or any(p.fullmatch(scope.get("path", "")) for p in UPLOADS):
            return await self.app(scope, receive, send)
        declared = dict(scope.get("headers") or []).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            # refused before reading anything; the CORS middleware around this one still adds its headers
            response = JSONResponse({"detail": {"code": "payload_too_large", "message": TOO_LARGE}}, status_code=413, headers=web_safety.SECURITY_HEADERS)
            return await response(scope, receive, send)
        received = 0

        async def limited():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise error(413, "payload_too_large", TOO_LARGE)
            return message

        return await self.app(scope, limited, send)


def account_of(authorization):
    """The account a login token names, to COUNT its requests (not to trust it: the route checks the signature). None without a token."""
    scheme, _, token = str(authorization or "").partition(" ")
    if scheme.lower() != "bearer" or token.count(".") != 2:
        return None
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        subject = str(claims.get("sub") or claims.get("user_id") or "")
    except (ValueError, TypeError, AttributeError):
        return None
    return hashlib.sha256(subject.encode()).hexdigest()[:32] if subject else None       # never the id itself in the table


async def write_limited(request):
    """None, or the 429 answer for a client write over its limit (per account, then per address)."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    path = request.url.path
    inbox = bool(INBOX_WRITES.fullmatch(path))
    if not inbox and not CLIENT_WRITES.fullmatch(path):
        return None
    account = account_of(request.headers.get("authorization"))
    limiter = inbox_limit if inbox else user_limit
    over = (account and await run_in_threadpool(limiter.too_many, account)) or \
        (not inbox and await run_in_threadpool(ip_limit.too_many, web_safety.get_client_ip(request)))
    if not over:
        return None
    return JSONResponse({"detail": {"code": "rate_limited", "message": TOO_MANY}}, status_code=429,
                        headers={"Retry-After": str(WINDOW), **web_safety.SECURITY_HEADERS})
