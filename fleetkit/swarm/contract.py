"""Swarm contract, pinned to floor-acp 0.1.4: FLOOR_ACP_PIN = "0.1.4".

Pure functions (no I/O): floor-acp answers in, normalised data and operator text out. Public functions: parse_board,
format_board, parse_btw, format_btw (moved unchanged from the old tools/swarm_contract.py, now removed), plus
parse_append and parse_inspect for the two routes of the pin. FLOOR_ACP_PIN and PROJECT_RE are defined here once. The HTTP contract is in docs/swarm.md; consumers are
fleetkit/swarm/client.py, tools/swarm_cli.py and the HUD Swarm panel. The 0.1.4 contract has no launch route.
"""
import re

FLOOR_ACP_PIN = "0.1.4"
PROJECT_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")  # a project name: letters, digits, underscore, dot, dash
_KINDS = ("obs", "ruled_out", "claim", "done")
_WIDTH = 100


def _clip(text, width=_WIDTH):
    """One line, at most `width` chars."""
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 3] + "..."


def _wrap(text, width=_WIDTH):
    """Greedy word wrap into lines of at most `width` chars (longer words are cut)."""
    lines, line = [], ""
    for word in text.split():
        while len(word) > width:
            lines.append(word[:width])
            word = word[width:]
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = ""
        line = (line + " " + word) if line else word
    return lines + ([line] if line else [])


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _entry(raw):
    """Normalise one board entry, or None when it has no text."""
    if not isinstance(raw, dict) or not _text(raw.get("text")):
        return None
    kind = raw.get("kind")
    known = kind in _KINDS
    refs = raw.get("refs")
    return {
        "id": raw.get("id"),
        "kind": kind if known else "other",
        "raw_kind": kind,
        "text": _text(raw["text"]),
        "author": _text(raw.get("author")),
        "created_at": raw.get("created_at"),
        "refs": refs if isinstance(refs, list) else [],
    }


def parse_board(body):
    """Entries of a board answer, normalised; ValueError when the body is not `{entries: [...]}` or a list.

    A real empty board is []; an unusable body (for example an error object) is never mistaken for one.
    """
    items = body.get("entries") if isinstance(body, dict) else body
    if not isinstance(items, list):
        raise ValueError("board answer must be {entries: [...]} or a list")
    return [e for e in map(_entry, items) if e]


def _board_line(entry):
    who = entry["author"] + ": " if entry["author"] else ""
    return _clip("[%s] %s%s" % (entry["kind"], who, entry["text"]))


def format_board(entries, limit=20):
    """ASCII lines: a count header, then the newest `limit` entries first (the list is oldest first)."""
    counts = {k: 0 for k in _KINDS}
    for e in entries:
        if e["kind"] in counts:
            counts[e["kind"]] += 1
    header = " ".join("%s=%d" % (k, counts[k]) for k in _KINDS)
    newest = list(reversed(entries))[: max(limit, 0)]
    return [header] + [_board_line(e) for e in newest]


def _confidence(value):
    """A float 0..1, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 1 else None


def _citation(raw):
    if not isinstance(raw, dict) or not _text(raw.get("source")):
        return None
    return {k: _text(raw.get(k)) for k in ("source", "ref", "quote")}


def parse_btw(body):
    """A btw answer, normalised; ValueError when the body is not an object (optional fields default)."""
    if not isinstance(body, dict):
        raise ValueError("btw answer must be a JSON object")
    cites = body.get("citations")
    return {
        "known": body.get("known") is True,
        "domain_confidence": _confidence(body.get("domain_confidence")),
        "answer": _text(body.get("answer")),
        "citations": [c for c in map(_citation, cites if isinstance(cites, list) else []) if c],
    }


def _citation_line(number, cite):
    parts = [cite["source"], cite["ref"], '"%s"' % cite["quote"] if cite["quote"] else ""]
    return "  " + _clip("%d. %s" % (number, " ".join(p for p in parts if p)), _WIDTH - 2)


def format_btw(answer):
    """ASCII lines for a parsed btw answer."""
    conf = answer["domain_confidence"]
    lines = ["known: " + ("yes" if answer["known"] else "no"),
             "confidence: " + ("—" if conf is None else "%d%%" % round(conf * 100))]
    lines += _wrap(answer["answer"]) if answer["answer"] else []
    if answer["citations"]:
        lines.append("citations:")
        lines += [_citation_line(i, c) for i, c in enumerate(answer["citations"], 1)]
    return lines


def parse_append(body):
    """The acknowledgement of an append: {id, ok}; ValueError when the body is not a JSON object."""
    if not isinstance(body, dict):
        raise ValueError("append answer must be a JSON object")
    ident = body.get("id")
    return {"id": ident if isinstance(ident, (str, int)) and not isinstance(ident, bool) else None, "ok": body.get("ok") is not False}


def parse_inspect(body):
    """A board inspection, normalised: {total, counts, latest_at}; ValueError when the body is not a JSON object.

    `counts` maps each known kind to a non-negative int (0 when absent); `total` is an int or None.
    """
    if not isinstance(body, dict):
        raise ValueError("inspect answer must be a JSON object")
    raw = body.get("counts") if isinstance(body.get("counts"), dict) else {}
    counts = {k: raw[k] if isinstance(raw.get(k), int) and not isinstance(raw.get(k), bool) and raw[k] >= 0 else 0 for k in _KINDS}
    total = body.get("total")
    return {"total": total if isinstance(total, int) and not isinstance(total, bool) and total >= 0 else None,
            "counts": counts, "latest_at": body.get("latest_at")}
