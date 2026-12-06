"""fleetkit.switchboard.docker_reaper: parity with bin/switchboard/docker_reaper.py (parsed with ast, never imported)."""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import docker_reaper as dr_mine  # noqa: E402

DR_ROOT = Path(__file__).resolve().parents[2]
DR_NAMES = ("DOCKER_LABEL_OWNER", "DOCKER_LABEL_EXPIRES", "DOCKER_REAP_TIMEOUT", "DOCKER_REAP_FILE", "DOCKER_REAP_INTERVAL", "DOCKER_REAP_RETRY", "_DOCKER_LIST_IDS", "_DOCKER_RUNNING_IDS", "_DOCKER_REMOVE",
            "_DOCKER_ID", "DOCKER_EPOCH_MIN", "DOCKER_INSPECT_CHUNK", "_legacy_docker_run", "_legacy_docker_inspect", "_legacy_docker_labelled", "_legacy_docker_reap")


def dr_real():
    text = (DR_ROOT / "bin" / "switchboard" / "docker_reaper.py").read_text()
    ns = {"re": re, "json": json, "subprocess": subprocess, "_plain": dr_mine._plain}
    found = set()
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in DR_NAMES and name not in found:
            found.add(name)
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    assert found == set(DR_NAMES), set(DR_NAMES) - found
    for name in ("_docker_run", "_docker_inspect", "_docker_labelled"):   # the legacy bodies call each other by the public names (fk-t82 wrappers): bind them to the bodies
        ns[name] = ns["_legacy" + name]
    ns["docker_reap"] = ns["_legacy_docker_reap"]
    return ns


def dr_plain_real():
    """The daemon's `_plain` (in bin/fleet-switchboard) and `decision_core.one_line`, parsed with ast and run over a bare namespace."""
    ns = {"re": re}
    for path, names in (("bin/decision_core.py", ("one_line",)), ("bin/fleet-switchboard", ("_plain",))):
        text = (DR_ROOT / path).read_text()
        for node in ast.parse(text).body:
            if isinstance(node, ast.FunctionDef) and node.name in names:
                exec(compile(ast.get_source_segment(text, node), node.name, "exec"), ns)
    ns["_one_line"] = ns["one_line"]
    return ns["_plain"]


def dr_outcome(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as exc:   # compared by type name and message
        return ("raise", type(exc).__name__, str(exc))


class DrDone:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


class DrAudit:
    def __init__(self, fail=False):
        self.lines, self.fail = [], fail

    def append(self, *args):
        if self.fail:
            raise ValueError("disk full")
        self.lines.append(args)


CID = "a" * 64
CID2 = "b" * 64
NID = "c" * 64


def dr_labels(owner, expires):
    return {"fleet.owner": owner, "fleet.expires": expires}


def dr_world(**kw):
    """A fake docker: a runner over a table of listings, inspect records and failures; it records every argv."""
    calls = []

    def runner(argv, **opts):
        calls.append((tuple(argv), sorted(opts)))
        key = tuple(argv[1:])
        for prefix, answer in kw.get("fail", {}).items():
            if key[:len(prefix)] == prefix:
                return DrDone(answer[0], "", answer[1])
        if key[0] == "inspect":
            kind, ids = key[2], key[4:]
            if kw.get("badjson"):
                return DrDone(0, "not json")
            return DrDone(0, json.dumps([kw["records"][kind][i] for i in ids if i in kw["records"][kind]] + kw.get("junk", [])))
        if key[:2] == ("ps", "-a"):
            return DrDone(0, "\n".join(kw.get("container", [])))
        if key[:2] == ("network", "ls"):
            return DrDone(0, "\n".join(kw.get("network", [])))
        if key[:2] == ("volume", "ls"):
            return DrDone(0, "\n".join(kw.get("volume", [])))
        if key[:2] == ("ps", "-q"):
            return DrDone(0, "\n".join(kw.get("running", [])))
        return DrDone(0, "")
    return runner, calls


def dr_scenarios():
    crec = lambda labels, mounts=(): {"Id": CID, "Config": {"Labels": labels}, "Mounts": list(mounts)}
    base = {"container": {CID: crec(dr_labels("w1", "1000000001"))},
            "network": {NID: {"Id": NID, "Labels": dr_labels("w2", "1000000002")}},
            "volume": {"vol_1": {"Name": "vol_1", "Labels": dr_labels("w3", "1000000003")}}}
    yield dict(container=[CID], network=[NID], volume=["vol_1"], records=base)
    yield dict(container=[CID, "junk", ""], network=[NID], volume=["vol_1", "-bad"], records=base)
    future = json.loads(json.dumps(base))
    future["container"][CID]["Config"]["Labels"]["fleet.expires"] = "9999999999"
    yield dict(container=[CID], network=[NID], volume=["vol_1"], records=future)
    mounted = json.loads(json.dumps(base))
    mounted["container"][CID2] = crec({}, [{"Type": "volume", "Name": "vol_1"}, "x", {"Type": "bind", "Name": "y"}])
    yield dict(container=[CID], volume=["vol_1"], running=[CID2], records=mounted)
    bad_labels = []
    for owner, exp in (("", "1000000001"), ("  ", "1000000001"), (None, "1000000001"), ("o", "abc"), ("o", "5"), ("o", 5), ("o", "1" * 13), ("o", None)):
        recs = json.loads(json.dumps(base))
        recs["container"][CID]["Config"]["Labels"] = dr_labels(owner, exp)
        bad_labels.append(dict(container=[CID], records=recs))
    for scenario in bad_labels:
        yield scenario
    nolabels = json.loads(json.dumps(base))
    nolabels["container"][CID]["Config"] = None
    yield dict(container=[CID], records=nolabels)
    yield dict(container=[CID], records=base, junk=["x", 3])
    yield dict(container=[CID], records=base, badjson=True)
    many = {"container": {("%064x" % i): {"Id": "%064x" % i, "Config": {"Labels": dr_labels("w", "1000000001")}} for i in range(230)}}
    yield dict(container=sorted(many["container"]), records=dict(base, **many))
    yield dict(container=[CID], records=base, fail={("ps", "-a"): (1, "boom\x1b[31m daemon down")})
    yield dict(container=[CID], records=base, fail={("network", "ls"): (2, "x" * 400)})
    yield dict(container=[CID], network=[NID], volume=["vol_1"], records=base, fail={("rm", "-f"): (1, "busy")})
    yield dict(container=[CID], network=[NID], volume=["vol_1"], records=base, fail={("network", "rm"): (1, "in use"), ("volume", "rm"): (1, "")})
    yield dict(container=[CID], volume=["vol_1"], records=base, fail={("ps", "-q"): (1, "no")})


class TestFleetkitDockerReaper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = dr_real()

    def test_constants_match(self):
        for name in DR_NAMES:
            if not callable(self.real[name]):
                self.assertEqual(self.real[name], getattr(dr_mine, name), name)

    def test_labelled_table(self):
        kinds = ("container", "network", "volume")
        labelsets = [{}, None, dr_labels("o", "1000000000"), dr_labels(" o ", "999999999"), dr_labels("o", "0001000000000"), dr_labels("o", "1" * 13),
                     dr_labels("", "1000000000"), dr_labels(3, "1000000000"), dr_labels("o", 1000000000), {"fleet.owner": "o"}, {"fleet.expires": "1000000000"}]
        idents = [CID, "A" * 64, "g" * 64, "a" * 63, "vol", "a-b_c.d", "-x", ".x", "x" * 255, "x" * 256, "", None, 7]
        for kind in kinds:
            for labels in labelsets:
                for ident in idents:
                    for rec in ({"Id": ident, "Name": ident, "Labels": labels, "Config": {"Labels": labels}}, {"Id": ident, "Config": None, "Labels": labels}, {}):
                        self.assertEqual(self.real["_docker_labelled"](kind, rec), dr_mine._docker_labelled(kind, rec), (kind, rec))

    def test_reap_parity_dry_run_and_apply(self):
        for index, scenario in enumerate(dr_scenarios()):
            for apply in (False, True):
                for now in (0, 1000000002, 1000000003, 2 * 10 ** 9):
                    for audit_kind in (None, "ok", "fail"):
                        results, calls, audits = [], [], []
                        for impl in (self.real["docker_reap"], dr_mine.docker_reap):
                            runner, seen = dr_world(**scenario)
                            audit = None if audit_kind is None else DrAudit(audit_kind == "fail")
                            results.append(impl("/usr/bin/docker", runner, now, apply, audit, "tester"))
                            calls.append(seen)
                            audits.append(audit.lines if audit else None)
                        self.assertEqual(results[0], results[1], (index, apply, now, audit_kind))
                        self.assertEqual(calls[0], calls[1], index)
                        self.assertEqual(audits[0], audits[1], index)

    def test_dry_run_never_removes(self):
        for scenario in dr_scenarios():
            runner, calls = dr_world(**scenario)
            dr_mine.docker_reap("docker", runner, 2 * 10 ** 9, False)
            for argv, _ in calls:
                self.assertNotIn(argv[1:3], (("rm", "-f"), ("network", "rm"), ("volume", "rm")), argv)

    def test_failed_listing_removes_nothing(self):
        scenario = dict(container=[CID], network=[NID], records={"container": {CID: {"Id": CID, "Config": {"Labels": dr_labels("w", "1000000001")}}}, "network": {}},
                        fail={("network", "ls"): (1, "down")})
        runner, calls = dr_world(**scenario)
        out = dr_mine.docker_reap("docker", runner, 2 * 10 ** 9, True)
        self.assertEqual(out["removed"], [])
        self.assertTrue(out["errors"])
        self.assertFalse([c for c in calls if c[0][1:3] == ("rm", "-f")])

    def test_run_and_inspect_errors_match(self):
        for code in (0, 1, 127):
            for out, err in (("o", ""), ("", "e"), ("", ""), ("o" * 300, "e\n" * 200)):
                runner = lambda argv, **opts: DrDone(code, out, err)
                for fn, args in (("_docker_run", ("docker", runner, ("ps", "-a", "x"))), ("_docker_inspect", ("docker", runner, "container", ["x"] * 250))):
                    self.assertEqual(dr_outcome(self.real[fn], *args), dr_outcome(getattr(dr_mine, fn), *args), (fn, code))

    def test_plain_and_one_line(self):
        for text in ("a\x1bb", "x" * 400, None, "a\n b\t c", "\x00\x9f", "", 12):
            for limit in (5, 160, 300):
                self.assertEqual(dr_outcome(dr_plain_real(), text, limit), dr_outcome(dr_mine._plain, text, limit))
                self.assertLessEqual(len(dr_mine._plain(text, limit)), limit)
                self.assertNotRegex(dr_mine._plain(text, limit), r"[\x00-\x1f\x7f-\x9f]")


class TestFleetkitDockerReaperHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_core_and_no_io(self):
        text = (DR_ROOT / "fleetkit" / "switchboard" / "docker_reaper.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "json", "re", "subprocess") or mod.startswith("fleetkit.core"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess.run", "Popen", "shutil"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
