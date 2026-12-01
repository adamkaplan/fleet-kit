"""fleet_hud_inspector: the Work Inspector data of the Fleet HUD, as pure functions (no I/O, nothing raises).

inspector(row, findings_text, wake_evidence) takes a Floor session row, either shape: {session_id, repo, ref, mode,
state, round_num, candidate_sha, landed_sha, updated_at} or the older {name, state, repo, branch, rounds}. It returns
{id, title, metadata, exit_reason, artifacts, stages, tabs}. stages is the spire-land timeline (author, checks, council,
repair, landed), each {name, state: done|active|failed|pending, detail}, derived from the row and, when given, land
output text. Text is already redacted upstream: it is stripped of terminal escapes and clipped, never redacted."""
import importlib.util
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location("fleet_hud_tiles", Path(__file__).with_name("fleet_hud_tiles.py"))
_tiles = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tiles)

STAGE_NAMES = ("author", "checks", "council", "repair", "landed")
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_STUCK, _LANDED, _QUEUED = _tiles._STUCK, _tiles._LANDED, _tiles._QUEUED   # one definition of the status mapping


def _str(v):
    return v.strip() if isinstance(v, str) else ""


def _get(row, *keys):
    for k in keys:
        if _str(row.get(k)):
            return _str(row.get(k))
    return None


def _round(row):
    for k in ("round_num", "rounds", "round"):
        v = row.get(k)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def adapt_findings(text, limit=2048):
    """Strip ANSI escapes and control characters; clip to limit characters on a line boundary."""
    if not isinstance(text, str):
        return None
    text = _clean(text)
    if not isinstance(limit, int) or limit < 1 or len(text) <= limit:
        return text
    cut = text[:limit]
    nl = cut.rfind("\n")
    cut = cut[:nl] if nl > 0 else cut
    return cut.rstrip("\n") + "\n... (clipped)"


def _clean(text):
    return _CTRL.sub("", _ANSI.sub("", text.replace("\r\n", "\n").replace("\r", "\n")))


def _lines(text):
    return _clean(text).splitlines() if isinstance(text, str) else []


def _facts(text):
    f = {"check_failed": None, "council": None, "refused": None, "terminal": None}
    for line in _lines(text):
        s = line.strip()
        m = re.search(r"land: check FAILED:\s*(.+)", s)
        if m:
            f["check_failed"] = m.group(1).strip()
        if s.startswith("Land-Council:"):
            f["council"] = s[len("Land-Council:"):].strip()
        if "Unresolved council finding" in s:
            f["refused"] = s
        if s.startswith("Terminal landing stop"):
            f["terminal"] = s
    return f


def _reason(line, key):
    m = re.search(key + r"=([^)]*)", line or "")
    return m.group(1).strip() if m else None


def exit_reason(row, text=None):
    """One line saying why the work stopped, or None."""
    f = _facts(text)
    if f["terminal"]:
        return _clip_line(f["terminal"])
    if f["check_failed"]:
        return _clip_line("check failed: " + f["check_failed"])
    if f["refused"]:
        return _clip_line(f["refused"])
    state = _str(row.get("state")).lower()
    if state in _STUCK:
        return "state: " + state
    return None


def _clip_line(s, n=200):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n - 3] + "..."


def _stages(row, text):
    state = _str(row.get("state")).lower()
    rnd = _round(row) or 0
    landed = bool(_get(row, "landed_sha")) or state in _LANDED
    stuck = state in _STUCK
    f = _facts(text)
    st = {n: ["pending", None] for n in STAGE_NAMES}
    if state in _QUEUED and not landed:
        return [{"name": n, "state": st[n][0], "detail": st[n][1]} for n in STAGE_NAMES]
    st["author"] = ["done", None]
    if landed:
        for n in ("checks", "council", "landed"):
            st[n][0] = "done"
        if rnd > 1:
            st["repair"] = ["done", "%d round(s)" % rnd]
    else:
        active = "checks" if state in ("validating", "verifying", "checking") else \
                 "council" if state == "reviewing" else \
                 "repair" if (rnd > 1 or state in ("revising", "repairing")) else "author"
        if f["check_failed"]:
            st["checks"] = ["failed", f["check_failed"]]
        elif f["refused"] or f["terminal"]:
            st["checks"][0] = "done"
            st["council"] = ["failed", _clip_line(_reason(f["refused"], "reason") or f["refused"] or f["terminal"], 120)]
            if rnd > 1:
                st["repair"] = ["failed" if f["terminal"] else "active", "round %d" % rnd]
        else:
            if active == "author":
                st["author"][0] = "active"
            else:
                st["author"][0] = "done"
                order = ("checks", "council", "repair")
                for n in order[:order.index(active)]:
                    st[n][0] = "done"
                st[active][0] = "active"
        if f["council"] and st["council"][0] == "pending":
            st["council"][1] = _clip_line(f["council"], 120)
        if stuck and not any(v[0] in ("failed", "active") for v in st.values()):
            st["author"] = ["failed", "state: " + state]
    if f["council"] and not st["council"][1]:
        st["council"][1] = _clip_line(f["council"], 120)
    return [{"name": n, "state": st[n][0], "detail": st[n][1]} for n in STAGE_NAMES]


def _artifacts(row):
    out, seen = [], set()
    for kind, ref in (("commit", _get(row, "landed_sha")), ("commit", _get(row, "candidate_sha")),
                      ("branch", _get(row, "ref", "branch"))):
        if ref and (kind, ref) not in seen:
            seen.add((kind, ref))
            out.append({"kind": kind, "ref": ref})
    return out


def _console(wake, n=20):
    lines = _lines(wake)
    return "\n".join(lines[-n:]) if lines else None


def inspector(row, findings_text=None, wake_evidence=None):
    unreadable = not isinstance(row, dict)
    row = {} if unreadable else row
    sid = _get(row, "session_id", "name", "id")
    state = _get(row, "state")
    rnd = _round(row)
    landed, cand = _get(row, "landed_sha"), _get(row, "candidate_sha")
    meta = {"repo": _get(row, "repo"), "ref": _get(row, "ref", "branch"), "mode": _get(row, "mode"), "state": state,
            "round": rnd, "candidate_sha": cand, "landed_sha": landed, "updated_at": row.get("updated_at")}
    summary = (["warning: not a readable session row"] if unreadable else []) + ["id: %s" % (sid or "unknown"), "state: %s" % (state or "unknown"),
               "round: %s" % (rnd if rnd is not None else "unknown")]
    sha = landed or cand
    if sha:
        summary.append("%s: %s" % ("landed" if landed else "candidate", sha[:12]))
    evidence = findings_text if isinstance(findings_text, str) else None
    wake = _join(wake_evidence)
    both = "\n".join(x for x in (evidence, wake) if x)
    return {"id": sid, "title": " ".join(x for x in (meta["repo"], meta["ref"]) if x) or sid, "metadata": meta,
            "exit_reason": exit_reason(row, both),
            "artifacts": _artifacts(row), "stages": _stages(row, both),
            "tabs": {"summary": "\n".join(summary), "findings": adapt_findings(evidence), "console": _console(wake)}}


def _join(w):
    if isinstance(w, (list, tuple)):
        return "\n".join(str(x) for x in w)
    return w if isinstance(w, str) else ""
