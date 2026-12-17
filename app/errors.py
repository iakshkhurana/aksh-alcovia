"""The one error type tools raise. main.py turns it into the response envelope."""

ERROR_CODES = ("forbidden", "not_found", "invalid_request", "needs_clarification")


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
