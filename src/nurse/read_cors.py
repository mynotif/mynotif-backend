from corsheaders.conf import conf
from corsheaders.middleware import CorsMiddleware
from django.urls import Resolver404, resolve
from django.utils.cache import patch_vary_headers

from nurse.read_privacy import read_route


def private_read_methods(path):
    """Return the methods exposed by a private v3 endpoint."""
    if path.startswith("/api/v4/expiry/"):
        if path.endswith(("/date-correction/", "/renewal-confirmation/")):
            return "PUT, OPTIONS"
        return {
            "/api/v4/expiry/commands/": "GET, HEAD, POST, OPTIONS",
            "/api/v4/expiry/reconciliation-fence/": "POST, OPTIONS",
        }.get(path, "GET, HEAD, OPTIONS")
    if not path.startswith("/api/v3/"):
        return "GET, HEAD, OPTIONS"
    if path == "/api/v3/patients/" or path.endswith("/prescriptions/"):
        return "GET, HEAD, OPTIONS"
    if path == "/api/v3/document-capabilities/":
        return "GET, HEAD, OPTIONS"
    if path.endswith("/confirmation/"):
        return "PUT, OPTIONS"
    if "/assets/" in path and path.endswith("/content/"):
        return "GET, HEAD, OPTIONS"
    if "/document-imports/" in path and path.endswith("/document-imports/"):
        return "GET, HEAD, POST, OPTIONS"
    if "/document-imports/" in path:
        return "GET, HEAD, PATCH, DELETE, OPTIONS"
    return "GET, HEAD, OPTIONS"


def is_document_import_route(request):
    if not request.headers.get("origin") or not request.path_info.startswith(
        "/api/v3/"
    ):
        return False
    try:
        match = resolve(request.path_info, urlconf=getattr(request, "urlconf", None))
    except Resolver404:
        return False
    return match.app_names == ["v3", "document_imports"]


def add_document_import_cors_headers(request, response):
    if not request._cors_enabled:
        return response

    patch_vary_headers(response, ("Origin",))
    origin = request.headers["origin"]
    if origin not in conf.CORS_ALLOWED_ORIGINS:
        return response

    if request.method == "OPTIONS":
        methods = private_read_methods(request.path_info)
        headers = tuple(
            dict.fromkeys(
                header.lower()
                for header in (*conf.CORS_ALLOW_HEADERS, "idempotency-key", "if-match")
            )
        )
        if "access-control-request-method" in request.headers:
            requested_method = request.headers["access-control-request-method"]
            method_allowed = requested_method in methods.split(", ")
            requested_headers = {
                header.strip().lower()
                for header in request.headers.get(
                    "access-control-request-headers", ""
                ).split(",")
                if header.strip()
            }
            if not method_allowed or not requested_headers.issubset(headers):
                return response
        response["Access-Control-Allow-Methods"] = methods
        response["Access-Control-Allow-Headers"] = ", ".join(headers)

    response["Access-Control-Allow-Origin"] = origin
    if "Retry-After" in response:
        response["Access-Control-Expose-Headers"] = "Retry-After"
    return response


class PrivateReadCorsMiddleware(CorsMiddleware):
    def check_preflight(self, request):
        request._document_import_cors = is_document_import_route(request)
        if request._document_import_cors:
            # Browser probes carry no Bearer token and reveal only route metadata.
            return super().check_preflight(request)
        if read_route(request.path):
            # New reads require authentication/object rights even for OPTIONS.
            # Keep configured CORS response headers and legacy preflight behavior.
            request._cors_enabled = self.is_enabled(request)
            return None
        return super().check_preflight(request)

    def add_response_headers(self, request, response):
        if request._document_import_cors:
            return add_document_import_cors_headers(request, response)
        response = super().add_response_headers(request, response)
        if read_route(request.path) and "Access-Control-Allow-Methods" in response:
            response["Access-Control-Allow-Methods"] = private_read_methods(
                request.path
            )
        return response
