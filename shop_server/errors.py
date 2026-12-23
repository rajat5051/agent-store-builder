"""Errors for the store store backend.

Every failure maps to a stable machine code, an HTTP status and a JSON body of
the shape {"error": {"code", "message", "details"}}. Clients never see a
traceback and the store never leaks whether a product or invoice exists unless
the caller is allowed to know.
"""

from __future__ import annotations


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: object | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict:
        body: dict = {"code": self.code, "message": self.message}
        if self.details is not None:
            body["details"] = self.details
        return {"error": body}
