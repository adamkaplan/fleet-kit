"""swarm_graph: a swarm description as a JSON graph and a small ASCII picture (`fleet-switchboard status --swarm FILE`).

Pure functions: no network, no clock, no file reads. The CLI reads the description file and prints the result. A malformed description raises ValueError (naming the field); a task or /btw edge that names no known seat is kept out of the graph and listed under "dropped".

Description (input), every key optional:
    {"seats": [{"id": "s1", "name": "widget-api", "nano_aiu": 120, "cost": 0.4}],
     "tasks": [{"id": "t1", "seat": "s1", "title": "add retry", "nano_aiu": 80, "cost": 0.2}],
     "btw":   [{"from": "s1", "to": "s2", "note": "see acme/api#2"}]}

Graph (output of `build_graph`):
    {"nodes": [{"id", "kind": "seat"|"task", "label", "nano_aiu", "cost"}],
     "edges": [{"from", "to", "kind": "assigned"|"btw", "note"}],
     "dropped": ["task t2: unknown seat gone", ...],
     "totals": {"seats": n, "tasks": n, "btw": n, "nano_aiu": n, "cost": x}}   (tasks counts the nodes drawn)
Optional numeric fields `execution_cost`, `coordination_cost`, `cached_tokens`, `prompt_tokens` may sit on a seat, on a task and/or at the top level (aggregate); absent or null means unknown, not zero. A node carries a field only when it was given. Totals add `execution_cost`, `coordination_cost`, `cached_tokens`, `prompt_tokens` (the sum over drawn nodes when any node carries it, else the top-level aggregate, else None; never both, and a node that lacks the field adds nothing to the sum, so a partial sum is possible; a non-numeric top-level value is refused either way), `coordination_share` (coordination / (execution + coordination), 4 decimals) and `cache_hit_ratio` (cached_tokens / prompt_tokens, 4 decimals); each is None when unknown or the denominator is 0.
A task is an "assigned" edge from its seat; a task with no known seat is dropped, as is a /btw edge whose end names no seat (never invented as a node)."""


def _num(value, where):
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s must be a number, got %r" % (where, value))
    return value


_OPT = ("execution_cost", "coordination_cost", "cached_tokens", "prompt_tokens")


def _opt(src, node, where):
    for k in _OPT:
        if src.get(k) is not None:
            node[k] = _num(src.get(k), "%s %s" % (where, k))


def _ratio(a, b):
    return None if a is None or b is None or not b else round(a / b, 4)


def _text(value):
    return " ".join(str(value if value is not None else "").split())[:60]


def build_graph(desc):
    if not isinstance(desc, dict):
        raise ValueError("a swarm description is a JSON object, got %s" % type(desc).__name__)
    nodes, edges, dropped, ids, seat_ids = [], [], [], set(), set()
    for s in (desc.get("seats") or []):
        if not isinstance(s, dict) or s.get("id") is None:
            raise ValueError("a seat needs an id: %r" % (s,))
        sid = str(s["id"])
        if sid in ids:
            raise ValueError("duplicate id %s" % sid)
        ids.add(sid)
        seat_ids.add(sid)
        nodes.append({"id": sid, "kind": "seat", "label": _text(s.get("name") or sid), "nano_aiu": _num(s.get("nano_aiu"), "seat %s nano_aiu" % sid), "cost": _num(s.get("cost"), "seat %s cost" % sid)})
        _opt(s, nodes[-1], "seat %s" % sid)
    for t in (desc.get("tasks") or []):
        if not isinstance(t, dict) or t.get("id") is None:
            raise ValueError("a task needs an id: %r" % (t,))
        tid = str(t["id"])
        if tid in ids:
            raise ValueError("duplicate id %s" % tid)
        if str(t.get("seat")) not in seat_ids:
            dropped.append("task %s: unknown seat %s" % (tid, t.get("seat")))
            continue
        ids.add(tid)
        nodes.append({"id": tid, "kind": "task", "label": _text(t.get("title") or tid), "nano_aiu": _num(t.get("nano_aiu"), "task %s nano_aiu" % tid), "cost": _num(t.get("cost"), "task %s cost" % tid)})
        _opt(t, nodes[-1], "task %s" % tid)
        edges.append({"from": str(t["seat"]), "to": tid, "kind": "assigned", "note": ""})
    for b in (desc.get("btw") or []):
        if isinstance(b, dict) and str(b.get("from")) in seat_ids and str(b.get("to")) in seat_ids:
            edges.append({"from": str(b["from"]), "to": str(b["to"]), "kind": "btw", "note": _text(b.get("note"))})
        else:
            dropped.append("btw %s -> %s: unknown seat" % (b.get("from") if isinstance(b, dict) else b, b.get("to") if isinstance(b, dict) else ""))
    totals = {"seats": len(seat_ids), "tasks": len(nodes) - len(seat_ids), "btw": sum(1 for e in edges if e["kind"] == "btw"),
              "nano_aiu": sum(n["nano_aiu"] for n in nodes), "cost": round(sum(n["cost"] for n in nodes), 6)}
    for k in _OPT:
        have = [n[k] for n in nodes if n.get(k) is not None]
        top = _num(desc.get(k), k) if desc.get(k) is not None else None   # validated even when a node wins
        totals[k] = round(sum(have), 6) if have else top
    totals["coordination_share"] = _ratio(totals["coordination_cost"], None if totals["execution_cost"] is None or totals["coordination_cost"] is None else totals["execution_cost"] + totals["coordination_cost"])
    totals["cache_hit_ratio"] = _ratio(totals["cached_tokens"], totals["prompt_tokens"])
    return {"nodes": nodes, "edges": edges, "dropped": dropped, "totals": totals}


def render_ascii(graph):
    """One block per seat (its tasks indented under it, then its /btw edges), then a totals line."""
    nodes = {n["id"]: n for n in graph.get("nodes") or []}
    edges = graph.get("edges") or []
    totals = graph.get("totals") or {}
    if not totals.get("seats"):
        return "\n".join(["swarm: no seats"] + ["dropped: " + d for d in graph.get("dropped") or []])
    lines = []
    for n in nodes.values():
        if n["kind"] != "seat":
            continue
        lines.append("[%s] %s  aiu=%s cost=%s" % (n["id"], n["label"], n["nano_aiu"], n["cost"]))
        for e in edges:
            if e["from"] == n["id"] and e["kind"] == "assigned":
                t = nodes[e["to"]]
                lines.append("  +- (%s) %s  aiu=%s cost=%s" % (t["id"], t["label"], t["nano_aiu"], t["cost"]))
        for e in edges:
            if e["from"] == n["id"] and e["kind"] == "btw":
                lines.append("  `-/btw-> [%s]%s" % (e["to"], " " + e["note"] if e["note"] else ""))
    lines += ["dropped: " + d for d in graph.get("dropped") or []]
    lines.append("seats=%s tasks=%s btw=%s aiu=%s cost=%s" % (totals["seats"], totals["tasks"], totals["btw"], totals["nano_aiu"], totals["cost"]))
    def f(v):
        return "\u2014" if v is None else str(v)

    def pct(v):
        return "\u2014" if v is None else "%d%%" % round(v * 100)

    if any(totals.get(k) is not None for k in _OPT[:2]):
        lines.append("cost split: execution=%s coordination=%s (coordination %s)" % (f(totals.get("execution_cost")), f(totals.get("coordination_cost")), pct(totals.get("coordination_share"))))
    if any(totals.get(k) is not None for k in _OPT[2:]):
        lines.append("prompt cache: %s/%s tokens (hit %s)" % (f(totals.get("cached_tokens")), f(totals.get("prompt_tokens")), pct(totals.get("cache_hit_ratio"))))
    return "\n".join(lines)
