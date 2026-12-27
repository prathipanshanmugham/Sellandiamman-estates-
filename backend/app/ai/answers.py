"""Answers to AI agents: as text, and never longer than they can read."""
import json

MAX_TEXT = 60000


class ToolError(Exception):
    """Something the agent should be told, in words it can act on."""


def _text(x):
    return json.dumps(x, ensure_ascii=False, default=str, separators=(",", ":"))


def _lists(x):
    """Every list inside an answer: (how long it is as text, what holds it, under which key)."""
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        if isinstance(v, list):
            yield len(_text(v)), x, k
        yield from _lists(v)


def pack(result):
    """The answer as text. One that is too long loses rows from the end of its longest list, and says so."""
    result = result if isinstance(result, dict) else {"rows": result}
    text = _text(result)
    while len(text) > MAX_TEXT:
        size, holder, key = max(_lists(result), key=lambda x: x[0], default=(0, None, None))
        rows = holder[key] if holder is not None else []
        keep = int(len(rows) * (size - (len(text) - MAX_TEXT) - 400) / size) if size else 0
        if keep < 1:
            raise ToolError("That is too much for one answer. Ask for fewer rows, only the fields you need, or a shorter period.")
        holder[key] = rows[:keep]
        result["cut_short"] = f"Only the first {keep} of these {len(rows)} rows fit. Ask again with a page_size of {max(1, keep // 10 * 10 or keep)} or less, or name the fields you need."
        text = _text(result)
    return text
