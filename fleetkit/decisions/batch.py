"""The pure shaping of bin/switchboard/batch_decision.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_decisions_batch.py).

Here: `batch_body`, `github_gate`, `github_items` (the shaping of `decisions_from_github`) and `request_what`, `request_items`
(the shaping of `decisions_from_requests`). Everything the legacy bodies read from the engine or from bin/ modules is injected: the
section renderer, the fleet mark, the owner picker, the clock readers, the tier function. No file, process, network or clock is touched.
Status: extracted only; the legacy functions are not cut over. See docs/fleetkit-cutover.md (batch decisions, fk-t39).
"""
from __future__ import annotations


def batch_body(name, rows, sections, mark):
    """The issue body of a batch: a short introduction, then one Markdown section for each row in FULL (`sections`, the rendered rows), then the fleet's `mark`."""
    return ("Related findings raised as ONE decision (%d rows) by %s. Each section below is one row: the issue, the finding and the recommendation, "
            "in full. One answer (`as recommended`, or per-row changes) answers every row. Nothing here changes the row "
            "issues: the raising orchestrator acts on the answer.\n\n%s\n\n%s"
            % (len(rows), name, sections, mark))


def github_gate(has_repos, has_hub):
    """None when the issues can be listed; else the (items, problems) answer of a process that cannot list them."""
    if not has_repos:
        return [], []
    if not has_hub:
        return [], ["GitHub is read by the daemon: this process holds no hub, so the issues that wait on you "
                    "are not listed"]
    return None


def github_items(records, kinds, owner_of):
    """The items of the open issues: `owner_of(numbers, repo)` picks the agent, `kinds[(repo, number)]` is the plan kind."""
    items = []
    for record in records:
        numbers = [record["number"]] + ([record["parent"]] if record.get("parent") else [])
        items.append({"kind": "issue", "title": record["title"] or "issue #%d" % record["number"],
                      "ask": record["number"], "agent": owner_of(numbers, record["repo"]),
                      "since": record["since"], "seed": "issue:%s#%d" % (record["repo"], record["number"]),
                      "bare": True, "repo": record["repo"], "tier": record.get("tier") or "human",
                      "rows": record.get("rows") or [], "raised_by": record.get("raised_by"),
                      "parent": record.get("parent"), "closed": bool(record.get("closed")),
                      "waits_for": record.get("waits_for") or [],
                      "plan_kind": kinds[(record["repo"], record["number"])]})
    return items


def request_what(kind, request):
    """The words of a request: its action or title (else the kind), then every string resource."""
    return " ".join(str(part) for part in [request.get("action") or request.get("title") or kind]
                    + [r for r in request.get("resources") or [] if isinstance(r, str)])


def request_items(requests, now, previously_seen, created, issue_of, repo_of, tier_of):
    """(items, seen): the items of the pending requests `[(observation, kind, request)]`, and the first time each was seen.

    `created(request)` is the request's own time or None, `issue_of(fleet)` its issue, `repo_of(fleet)` its repository, and
    `tier_of(seen_at, key)` its tier. A request with no time of its own keeps the first time it was seen (`previously_seen`, else `now`)."""
    items, seen = [], {}
    for observation, kind, request in requests:
        key = (observation.session_id, request["id"])
        what = request_what(kind, request)
        asked = created(request)
        seen[key] = asked if asked is not None else previously_seen.get(key, now)
        items.append({"kind": kind, "title": "%s: %s" % (kind, what), "ask": issue_of(observation.fleet),
                      "repo": repo_of(observation.fleet),
                      "agent": observation.name, "since": seen[key],
                      "seed": "request:%s:%s" % key, "bare": False, "tier": tier_of(seen[key], key),
                      "session": observation.session_id, "request": request["id"]})
    return items, seen
