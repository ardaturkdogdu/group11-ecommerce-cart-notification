"""
API LAYER - uniform error responses.

Every error is returned as:
{"error": {"code": "...", "message": "...", "details": {...}}}
"""

import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from store.exceptions import DomainError

logger = logging.getLogger(__name__)


def error_response(code, message, http_status, details=None):
    return Response({"error": {"code": code, "message": message, "details": details or {}}},
                    status=http_status)


def custom_exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return error_response(exc.code, exc.message, exc.http_status, exc.details)

    response = exception_handler(exc, context)
    if response is not None:
        code = getattr(exc, "default_code", "error")
        if code == "invalid":
            return error_response("validation_error", "Request data is invalid.",
                                  response.status_code, response.data)
        detail = response.data.get("detail") if isinstance(response.data, dict) else response.data
        return error_response(code, str(detail), response.status_code)

    logger.exception("Unhandled error in %s", context.get("view"))
    return error_response("server_error", "An unexpected error occurred.",
                          status.HTTP_500_INTERNAL_SERVER_ERROR)
