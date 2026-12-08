"""Domain errors raised by the data layer and translated to HTTP errors by the API layer."""


class DomainError(Exception):
    code = "domain_error"
    http_status = 400

    def __init__(self, message, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFound(DomainError):
    code = "not_found"
    http_status = 404


class OutOfStock(DomainError):
    code = "out_of_stock"
    http_status = 409


class EmptyCart(DomainError):
    code = "empty_cart"
    http_status = 400


class InvalidStatusTransition(DomainError):
    code = "invalid_status_transition"
    http_status = 409
