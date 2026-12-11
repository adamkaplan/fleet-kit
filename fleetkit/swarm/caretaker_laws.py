"""Caretaker creation and lifecycle laws as pure validators (not wired into any launch path).

Shapes (plain dicts):
  request  {"epic_id": str, "scope": "epic"|"repo", "repos": [str], "charter": str (body with ## OKRs)}
  registry {"caretakers": [{"epic_id": str, "status": "live"|"retired"}]}  (a bare list is accepted too)
  caretaker {"epic_id": str, "status": "live"|"retired"}
  okr      {"objective": str, "krs": [{"id": str, "text": str, "done": bool}]} (as parse_okr_block returns)
A violation is {"law": str, "reason": str}. No validator raises, does IO or reads a clock.
"""
import re

LAW_PER_EPIC = "LawCaretakerIsPerEpic"
LAW_CHARTERED = "LawNoUncharteredCaretaker"
LAW_AUTO_RETIRE = "LawAutoRetireWhenDone"

_HEAD = re.compile(r"^\s{0,3}#{1,6}\s*(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^\s*(?:(\d+)[.)]|[-*+])\s+(.*\S)\s*$")
_DONE = re.compile(r"\s*\[([ xX])\]\s*$")
_OBJ = re.compile(r"^\s*(?:objective|mission)\s*:\s*(\S.*)$", re.I)


def _v(law, reason):
    return {"law": law, "reason": reason}


def _headings(lines):
    return [(i, _HEAD.match(l).group(1).strip().lower()) for i, l in enumerate(lines) if _HEAD.match(l)]


def _section(lines, names):
    hs = _headings(lines)
    for n, (i, h) in enumerate(hs):
        if h in names:
            end = hs[n + 1][0] if n + 1 < len(hs) else len(lines)
            return lines[i + 1:end]
    return None


def parse_okr_block(body):
    """-> {objective, krs:[{id,text,done}]} or None. ASSUMED reading, see docs/plans/caretaker-laws.md."""
    if not isinstance(body, str):
        return None
    lines = body.splitlines()
    sec = _section(lines, ("okrs", "okr", "key results"))
    if sec is None:
        return None
    krs = []
    for l in sec:
        m = _ITEM.match(l)
        if not m:
            continue
        text, done = m.group(2), False
        d = _DONE.search(text)
        if d:
            done = d.group(1) in "xX"
            text = text[:d.start()].strip()
        if not text:
            continue
        krs.append({"id": m.group(1) or "KR%d" % (len(krs) + 1), "text": text, "done": done})
    if not krs:
        return None
    objective = ""
    ms = _section(lines, ("mission", "objective"))
    if ms:
        objective = next((x.strip() for x in ms if x.strip()), "")
    if not objective:
        for l in lines:
            m = _OBJ.match(l)
            if m:
                objective = m.group(1).strip()
                break
    if not objective:
        return None
    return {"objective": objective, "krs": krs}


def _live(c):
    return isinstance(c, dict) and c.get("status") != "retired"


def _eid(x):
    e = x.get("epic_id") if isinstance(x, dict) else None
    return e.strip() if isinstance(e, str) and e.strip() else None


def _caretakers(registry):
    if isinstance(registry, dict):
        registry = registry.get("caretakers")
    return registry if isinstance(registry, list) else []


def law_caretaker_is_per_epic(request, registry):
    if not isinstance(request, dict):
        return [_v(LAW_PER_EPIC, "malformed request")]
    out, eid = [], _eid(request)
    if request.get("scope") == "repo":
        out.append(_v(LAW_PER_EPIC, "caretaker scope is repo, must be epic"))
    if eid is None:
        out.append(_v(LAW_PER_EPIC, "no epic id: a caretaker is keyed by one epic"))
        return out
    repos = request.get("repos")
    names = set(r for r in repos if isinstance(r, str)) if isinstance(repos, list) else set()
    repo = request.get("repo")
    if isinstance(repo, str):
        names.add(repo)
    if eid in names or "/" in eid:
        out.append(_v(LAW_PER_EPIC, "epic id equals a repo name: keyed by repo"))
    if sum(1 for c in _caretakers(registry) if _live(c) and _eid(c) == eid) >= 1:
        out.append(_v(LAW_PER_EPIC, "a live caretaker already exists for epic " + eid))
    return out


def law_no_unchartered_caretaker(request):
    if not isinstance(request, dict):
        return [_v(LAW_CHARTERED, "malformed request")]
    if parse_okr_block(request.get("charter")) is None:
        return [_v(LAW_CHARTERED, "no structured OKR block (objective plus at least one key result)")]
    return []


def should_retire(okr):
    krs = okr.get("krs") if isinstance(okr, dict) else None
    if not isinstance(krs, list) or not krs:
        return False
    return all(isinstance(k, dict) and k.get("done") is True for k in krs)


def law_auto_retire_when_done(caretaker, okr):
    if not isinstance(caretaker, dict):
        return [_v(LAW_AUTO_RETIRE, "malformed caretaker")]
    if should_retire(okr) and _live(caretaker):
        return [_v(LAW_AUTO_RETIRE, "all key results are done: caretaker must be retired")]
    return []


def check_all(request, registry, okr_state):
    """Fixed order: per-epic, chartered, auto-retire (okr_state: {"caretaker": dict, "okr": dict})."""
    out = law_caretaker_is_per_epic(request, registry) + law_no_unchartered_caretaker(request)
    st = okr_state if isinstance(okr_state, dict) else {}
    if okr_state is not None:
        out += law_auto_retire_when_done(st.get("caretaker"), st.get("okr"))
    return out
