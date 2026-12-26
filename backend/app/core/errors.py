"""Errors the screens can act on."""
from fastapi import HTTPException


class AlreadyThere(HTTPException):
    """409: the record exists already. The reply names it, so the screen can offer to open it."""

    def __init__(self, message, kind, rid):
        super().__init__(409, message)
        self.existing = {"kind": kind, "id": rid}
