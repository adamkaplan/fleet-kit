"""fleetkit.floor.wake: agreement with the golden results recorded from the daemon's former in-file bodies (tests/switchboard/golden/heartbeat_wake.json)."""
from __future__ import annotations

import ast
import hashlib
import itertools
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import wake  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CMD = "/opt/fleet/heartbeat-ack"


fwg_GOLDEN = json.loads((ROOT / "tests" / "switchboard" / "golden" / "heartbeat_wake.json").read_text(encoding="utf-8"))


def fwg_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def fwg_outcome(fn, *args):
    try:
        return ["ok", fn(*args)]
    except Exception as exc:
        return ["err", type(exc).__name__]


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
        got = [fwg_digest(wake.build_wake_message("%1", now, st, m, CMD)) for st, m, now in itertools.product(
            pane_states(), (1, 2.5, 5, 30), (BASE, BASE + 3600, BASE + 10 ** 6))]
        self.assertEqual(got, fwg_GOLDEN["message_digests"])
        self.assertGreater(len(got), 100)
        other = [fwg_digest(wake.build_wake_message("w-7", BASE + 120, st, 5, "other-ack --x")) for st in pane_states()]
        self.assertEqual(other, fwg_GOLDEN["message_other_command_digests"])

    def test_message_samples_are_byte_for_byte(self):
        samples = fwg_GOLDEN["message_samples"]
        self.assertEqual(wake.build_wake_message("%1", BASE, {}, 5, CMD), samples["plain"])
        self.assertEqual(wake.build_wake_message("%1", BASE + 10 ** 6, {"last_accepted": ISO}, 5, CMD), samples["overdue"])
        self.assertEqual(wake.build_wake_message("%1", BASE, {"unacked_wakes": 5}, 5, CMD), samples["never_acked"])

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
            got = [getattr(wake, name)(s) for s in scr]
            self.assertEqual(got, fwg_GOLDEN[name], name)
            self.assertEqual(set(got), {True, False}, name)

    def test_non_str_shapes_agree(self):
        for name in ("opencode_empty_composer", "pi_empty_composer"):
            got = [fwg_outcome(getattr(wake, name), s) for s in (None, ["a", "b"], b"x", 5)]
            self.assertEqual(got, fwg_GOLDEN["non_str"][name], name)

    def test_constants(self):
        consts = fwg_GOLDEN["constants"]
        self.assertEqual(wake.PI_FOOTER_MAX_LINES, consts["PI_FOOTER_MAX_LINES"])
        self.assertEqual(wake.NON_ACK_ESCALATION_THRESHOLD, consts["NON_ACK_ESCALATION_THRESHOLD"])
        self.assertEqual({k: f.__name__ for k, f in wake.WAKEABLE_KINDS.items()}, consts["WAKEABLE_KINDS"])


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
