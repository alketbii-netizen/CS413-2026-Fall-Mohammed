"""API error type shared by validation, service and routes."""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra

    def body(self) -> dict:
        err = {"code": self.code, "message": self.message}
        err.update(self.extra)
        return {"error": err}


def invalid(message: str, **extra) -> ApiError:
    return ApiError(400, "invalid_request", message, **extra)


def not_found(kind: str = "record") -> ApiError:
    return ApiError(404, "record_not_found", f"{kind} not found")
