"""Domain errors of the API layer (epic 3 #8, PD1). Routes map them to 404 / 409 / 500."""


class ApiError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(ApiError):
    pass


class Conflict(ApiError):
    pass


class StoredDataUnreadable(ApiError):
    """A stored score row or context list that does not parse (spec A10)."""
