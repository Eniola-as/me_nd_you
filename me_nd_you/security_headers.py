"""Content-Security-Policy and Permissions-Policy on every response.

Django 5.2 has no CSP support of its own (it arrives in 6.0), so this small
middleware sets both headers.

The CSP allows content only from this site. Inline <script> blocks run only
if they carry this response's nonce: every template writes
nonce="{{ request.csp_nonce }}" on its own inline scripts, so a script
injected into a page (which can't know the nonce) doesn't run. Inline event
handlers (onclick="...") can't carry a nonce, so the templates use none
(game.tests.test_security_headers checks both). style="" attributes are
still allowed.

It is sent as Report-Only (browsers log violations in the console but block
nothing) until CONTENT_SECURITY_POLICY_ENFORCE is turned on in the
environment.
"""

import secrets

from django.conf import settings

# Features the app never uses. Clipboard (invite links), notifications,
# vibration and autoplay (game sounds) are deliberately not listed.
PERMISSIONS_POLICY = ", ".join(
    f"{feature}=()"
    for feature in (
        "accelerometer",
        "camera",
        "display-capture",
        "geolocation",
        "gyroscope",
        "magnetometer",
        "microphone",
        "midi",
        "payment",
        "usb",
        "xr-spatial-tracking",
    )
)


def content_security_policy(request):
    # 'self' covers same-host WebSockets in current browsers; naming the host
    # keeps older Safari working.
    socket_origin = f"{'wss' if request.is_secure() else 'ws'}://{request.get_host()}"
    directives = {
        "default-src": "'self'",
        "script-src": f"'self' 'nonce-{request.csp_nonce}'",
        "style-src": "'self' 'unsafe-inline'",
        "img-src": "'self' data: blob:",
        "font-src": "'self' data:",
        "connect-src": f"'self' {socket_origin}",
        "media-src": "'self'",
        "worker-src": "'self'",
        "manifest-src": "'self'",
        "object-src": "'none'",
        "base-uri": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    return "; ".join(f"{name} {value}" for name, value in directives.items())


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # A fresh, unguessable value for each response.
        request.csp_nonce = secrets.token_urlsafe(18)
        response = self.get_response(request)
        header = (
            "Content-Security-Policy"
            if settings.CONTENT_SECURITY_POLICY_ENFORCE
            else "Content-Security-Policy-Report-Only"
        )
        response.headers.setdefault(header, content_security_policy(request))
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        return response
