"""fleetkit.floor.wake: parity with the real functions of bin/fleet-heartbeat."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import wake  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HEARTBEAT = ROOT / "bin" / "fleet-heartbeat"
FUNCS = ("format_ago", "last_accepted_ts", "build_wake_message",
         "opencode_empty_composer", "pi_empty_composer")
CONSTS = ("NON_ACK_ESCALATION_THRESHOLD", "PI_FOOTER_MAX_LINES", "WAKEABLE_KINDS")
CMD = "/opt/fleet/heartbeat-ack"


def _utc_stand_in(ts=None):
    # In the script, `utc = ack.utc` (bin/heartbeat-ack); this mirrors it for a given ts.
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def load_real(patch=None):
    """Exec only the named functions and constants of the daemon, never the script."""
    src = HEARTBEAT.read_text(encoding="utf-8")
    if patch:
        src = src.replace(*patch)
    keep = []
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_legacy_") \
                and node.name[len("_legacy_"):] in FUNCS:
            node.name = node.name[len("_legacy_"):]   # S6f-3a/3b: the legacy bodies are the parity reference
            keep.append(node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in CONSTS:
            keep.append(node)
    ns = {"datetime": datetime, "re": re, "utc": _utc_stand_in, "ack_command": lambda: CMD}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(HEARTBEAT), "exec"), ns)
    return ns


REAL = load_real()
ISO = "2024-01-01T00:00:00+00:00"
BASE = datetime.fromisoformat(ISO).timestamp()
T = wake.NON_ACK_ESCALATION_THRESHOLD


def pane_states():
    cases = [{}]
    for n in range(0, 6):
        cases.append({"unacked_wakes": n})
    for n in (0, 1, T - 1, T, T + 1, T + 4):
        cases.append({"unacked_wakes": n, "last_ack": "2024-01-01T00:00:00+00:00"})
    for stamp in (None, "", "garbage", ISO, "2023-06-01T00:00:00+00:00", "1999-01-01T00:00:00+00:00"):
        cases.append({"last_accepted": stamp, "unacked_wakes": T, "last_ack": "x"})
        cases.append({"last_accepted": stamp})
    return cases


class TestWakeParity(unittest.TestCase):
    def test_message_table(self):
        n = 0
        nows = (BASE, BASE + 120, BASE + 3600, BASE + 10 ** 6)
        for st, m, now, pid in itertools.product(
                pane_states(), (1, 2.5, 5, 30), nows, ("%1", "w-7")):
            for cmd in (CMD, "other-ack --x"):
                want = REAL["build_wake_message"](pid, now, st, m, cmd)
                self.assertEqual(wake.build_wake_message(pid, now, st, m, cmd), want, (st, m, now))
                n += 1
        self.assertGreater(n, 500)

    def test_message_reaches_variants(self):
        seen = set()
        for st, m in itertools.product(pane_states(), (1, 5)):
            msg = wake.build_wake_message("%1", BASE + 10 ** 6, st, m, CMD)
            seen.update(k for k in ("overdue:", "NEVER acked", "not acked the last") if k in msg)
        self.assertEqual(len(seen), 3)

    def test_default_command_is_the_callers(self):
        self.assertIn("my-ack --pane", wake.build_wake_message("%1", BASE, {}, 5, "my-ack"))


def screens():
    bar = "\u2500" * 24
    oc_bottom = "  \u2579" + "\u2580" * 30
    oc = ["", "", "", "  \u2503", "  \u2503", "  \u2503", "  \u2503  build auto \u00b7 model x", oc_bottom]
    out = ["", "x", "\n", "hello\nworld", "\r\n", "a\r\nb\r\n", "\u2500" * 30, "\t", "\x1b[0m",
           "\n".join(oc), "\n".join(oc) + "\n\n", "\r\n".join(oc),
           "\n".join(oc[:3] + ["  \u2503  draft"] + oc[4:]),
           "\n".join(oc[:3] + ["  \u2503", "  \u2503", "  \u2503", "  \u2503"] + oc[4:]),
           "\n".join(oc[:6] + oc[7:]), "\n".join(oc).replace("auto", "x\x07")]
    for n in range(0, 6):
        out.append("\n".join(["header", bar, "", bar] + ["footer %d" % i for i in range(n)]))
        out.append("\n".join(["header", bar, "typed", bar] + ["f"] * n))
    out += ["\n".join(["h", bar, "", bar, "f", "", "g"]),
            "\n".join(["h", bar, "", bar, "f", "g", "", ""]),
            "\n".join(["h", bar, "", bar + "\u2500", "f"]),
            "\n".join(["h", bar, "", "", bar, "f"]),
            "\r\n".join(["h", bar, "", bar, "f"]),
            "\n".join(["h", "\u2500" * 5, "", "\u2500" * 5, "f"]),
            "\n".join(["h", bar, "", bar, "  "])]
    return out


class TestWakeComposers(unittest.TestCase):
    def test_screens(self):
        scr = screens()
        self.assertGreaterEqual(len(scr), 25)
        for name in ("opencode_empty_composer", "pi_empty_composer"):
            res = set()
            for s in scr:
                want = REAL[name](s)
                self.assertEqual(getattr(wake, name)(s), want, (name, s))
                res.add(want)
            self.assertEqual(res, {True, False}, name)

    def test_non_str_shapes_agree(self):
        for name in ("opencode_empty_composer", "pi_empty_composer"):
            for s in (None, ["a", "b"], b"x", 5):
                try:
                    want = ("ok", REAL[name](s))
                except Exception as exc:
                    want = ("err", type(exc))
                try:
                    got = ("ok", getattr(wake, name)(s))
                except Exception as exc:
                    got = ("err", type(exc))
                self.assertEqual(got, want, (name, s))

    def test_constants(self):
        self.assertEqual(wake.PI_FOOTER_MAX_LINES, REAL["PI_FOOTER_MAX_LINES"])
        self.assertEqual(wake.NON_ACK_ESCALATION_THRESHOLD, REAL["NON_ACK_ESCALATION_THRESHOLD"])
        self.assertEqual(set(wake.WAKEABLE_KINDS), set(REAL["WAKEABLE_KINDS"]))
        for k, f in wake.WAKEABLE_KINDS.items():
            self.assertEqual(f.__name__, REAL["WAKEABLE_KINDS"][k].__name__)


class TestWakeDrift(unittest.TestCase):
    def test_detects_message_drift(self):
        ns = load_real(("Check your workers", "Check your crew"))
        self.assertNotEqual(ns["build_wake_message"]("%1", BASE, {}, 5, CMD),
                            wake.build_wake_message("%1", BASE, {}, 5, CMD))

    def test_detects_threshold_drift(self):
        ns = load_real(("NON_ACK_ESCALATION_THRESHOLD = 3", "NON_ACK_ESCALATION_THRESHOLD = 4"))
        st = {"unacked_wakes": 3}
        self.assertNotEqual(ns["build_wake_message"]("%1", BASE, st, 5, CMD),
                            wake.build_wake_message("%1", BASE, st, 5, CMD))

    def test_detects_composer_drift(self):
        ns = load_real(("PI_FOOTER_MAX_LINES = 3", "PI_FOOTER_MAX_LINES = 2"))
        s = "\n".join(["h", "\u2500" * 24, "", "\u2500" * 24, "a", "b", "c"])
        self.assertNotEqual(ns["pi_empty_composer"](s), wake.pi_empty_composer(s))


class TestWakeHygiene(unittest.TestCase):
    def test_imports_and_no_io(self):
        text = (ROOT / "fleetkit" / "floor" / "wake.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertIn(mod, ("__future__", "re", "datetime", "fleetkit.floor.health"))
        for bad in ("open(", "os.", "environ", "logging", "time.time", "subprocess"):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
