"""Errors the screens can act on, in words people can read."""
import re

from fastapi import HTTPException

from app.core.text import WRITTEN


class AlreadyThere(HTTPException):
    """409: the record exists already. The reply names it, so the screen can offer to open it."""

    def __init__(self, message, kind, rid):
        super().__init__(409, message)
        self.existing = {"kind": kind, "id": rid}


def _number(v):
    return f"{v:,.15g}" if isinstance(v, (int, float)) else v


SAID = {
    "missing": lambda c: "is needed", "string_type": lambda c: "is needed" if c.get("input") is None else "must be text",
    "string_too_short": lambda c: "is needed" if c["min_length"] == 1 else f"needs at least {c['min_length']} letters",
    "string_too_long": lambda c: f"is too long: at most {c['max_length']} letters", "too_long": lambda c: f"has too many entries: at most {c['max_length']}",
    "too_short": lambda c: "is needed", "greater_than": lambda c: f"must be more than {_number(c['gt'])}",
    "greater_than_equal": lambda c: f"must be at least {_number(c['ge'])}", "less_than": lambda c: f"must be less than {_number(c['lt'])}",
    "less_than_equal": lambda c: f"must be at most {_number(c['le'])}", "finite_number": lambda c: "must be a number",
    "literal_error": lambda c: f"must be one of: {c['expected']}", "enum": lambda c: f"must be one of: {c['expected']}",
    "json_invalid": lambda c: "could not be read",
    **dict.fromkeys(("int_type", "int_parsing", "float_type", "float_parsing"), lambda c: "must be a number"),
    "int_from_float": lambda c: "must be a whole number", **dict.fromkeys(("bool_type", "bool_parsing"), lambda c: "must be yes or no"),
}


def _pattern(p):
    if p in WRITTEN:
        return f"must be {WRITTEN[p]}"
    choices = re.fullmatch(r"\^\(([\w|]+)\)\$", p or "")
    return f"must be one of: {choices.group(1).replace('|', ', ')}" if choices else "is not written the right way"


def in_words(errors):
    """What was wrong with a request, one line for each field, without repeating what was sent."""
    out = []
    for e in errors:
        c = {**(e.get("ctx") or {}), "input": e.get("input")}
        said = _pattern(c.get("pattern")) if e["type"] == "string_pattern_mismatch" else SAID[e["type"]](c) if e["type"] in SAID else str(e["msg"]).removeprefix("Value error, ")
        out.append({"type": e["type"], "loc": list(e["loc"]), "msg": said})
    return out
