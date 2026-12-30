"""Tests that POST /v1/send additively returns delivery outcome fields (`sent`, `held`, `action`, `reason`)
while preserving HTTP 200 and existing response keys (`queued`).

Covers:
1. Missing receiver (not found in discovery -> Engine.send_fact drops message on hold):
   POST /v1/send returns 200 with queued='pane', sent=False, held=False, action='hold', reason naming missing receiver.
2. Durably held receiver (sent=False, held=True, action='hold'):
   POST /v1/send returns 200 with queued='pane', sent=False, held=True, action='hold'.
3. Delivered receiver (sent=True, action='wake'):
   POST /v1/send returns 200 with queued='pane', sent=True, held=False, action='wake'.
4. Canary / no-action sends:
   POST /v1/send returns 200 with exact {'queued': 'pane'} (backwards compatible).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


class TestV1SendOutcome(unittest.TestCase):
    SECRET = "test-v1-send-outcome-secret"

    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_module("_sb_v1_send_out", REPO / "bin" / "fleet-switchboard")
        cls.cw = cls.sb.load_module("cloud_worker").bind(cls.sb.__dict__)
        cls.cf = cls.cw.cloud_floor
        cls.srv = _load_module("_srv_v1_send_out", REPO / "tools" / "in-cluster-switchboard-server")

    def _auth_header(self, agent: str = "cos") -> dict[str, str]:
        return {"X-Switchboard-Auth": self.cf.make_switchboard_auth(agent, "ses_example_1", self.SECRET)}

    def test_v1_send_returns_additive_outcome_for_missing_held_delivered_and_canary(self) -> None:
        sb = self.sb
        cf = self.cf
        srv = self.srv
        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td)
            cfg = dict(sb.DEFAULTS)
            audit = sb.AuditLog(state_dir / "audit.jsonl")

            # (1) Real Switchboard.send_fact with missing receiver (empty Discovery) -> dropped on hold!
            empty_disc = sb.Discovery()
            real_eng = sb.Switchboard(cfg, mock.MagicMock(), mock.MagicMock(), audit, now=lambda: 5000.0, actor="daemon", state_dir=state_dir)
            real_eng.discover = lambda _now=None: empty_disc

            v1_state = {
                "mode": "active",
                "pane_outbox": [],
                "acked": [],
                "floor_sessions": {},
                "on_v1_action": srv.handle_on_v1_action,
            }
            with mock.patch.object(srv, "STATE_DIR", state_dir), \
                 mock.patch.object(srv, "refresh_decisions", lambda *a, **kw: None), \
                 mock.patch.object(srv, "log_line", lambda *a, **kw: None), \
                 mock.patch.dict(srv.ENGINE_REF, {"engine": real_eng, "sb_mod": sb, "cf_mod": cf}):
                code, ans = cf.handle_switchboard_v1(
                    "POST", "/v1/send", self._auth_header("cos"),
                    json.dumps({"to": "missing-authority", "text": "alert: check required"}).encode("utf-8"),
                    self.SECRET, state=v1_state,
                )
                self.assertEqual(code, 200)
                self.assertEqual(ans.get("queued"), "pane")
                self.assertIs(ans.get("sent"), False)
                self.assertIs(ans.get("held"), False)
                self.assertEqual(ans.get("action"), "hold")
                self.assertIn("not found", str(ans.get("reason") or "").lower())

                # (2) Durably held receiver -> sent=False, held=True, action='hold'
                fake_held_eng = mock.MagicMock()
                fake_held_eng.send.return_value = {"sent": False, "held": True, "action": "hold", "reason": "recipient blocked"}
                with mock.patch.dict(srv.ENGINE_REF, {"engine": fake_held_eng}):
                    code_h, ans_h = cf.handle_switchboard_v1(
                        "POST", "/v1/send", self._auth_header("cos"),
                        json.dumps({"to": "widget-authority", "text": "ping while blocked"}).encode("utf-8"),
                        self.SECRET, state=v1_state,
                    )
                self.assertEqual(code_h, 200)
                self.assertEqual(ans_h.get("queued"), "pane")
                self.assertIs(ans_h.get("sent"), False)
                self.assertIs(ans_h.get("held"), True)
                self.assertEqual(ans_h.get("action"), "hold")
                self.assertEqual(ans_h.get("reason"), "recipient blocked")

                # (3) Delivered receiver -> sent=True, held=False, action='wake'
                fake_ok_eng = mock.MagicMock()
                fake_ok_eng.send.return_value = {"sent": True, "action": "wake", "reason": "delivered"}
                with mock.patch.dict(srv.ENGINE_REF, {"engine": fake_ok_eng}):
                    code_ok, ans_ok = cf.handle_switchboard_v1(
                        "POST", "/v1/send", self._auth_header("cos"),
                        json.dumps({"to": "widget-authority", "text": "ping delivered"}).encode("utf-8"),
                        self.SECRET, state=v1_state,
                    )
                self.assertEqual(code_ok, 200)
                self.assertEqual(ans_ok.get("queued"), "pane")
                self.assertIs(ans_ok.get("sent"), True)
                self.assertIs(ans_ok.get("held"), False)
                self.assertEqual(ans_ok.get("action"), "wake")

                # (4) Canary send -> unchanged exact {'queued': 'pane'}
                code_c, ans_c = cf.handle_switchboard_v1(
                    "POST", "/v1/send", self._auth_header("pane-relay"),
                    json.dumps({"to": "pane-relay", "text": "canary:t1", "canary": True}).encode("utf-8"),
                    self.SECRET, state=v1_state,
                )
                self.assertEqual(code_c, 200)
                self.assertEqual(ans_c, {"queued": "pane"})


if __name__ == "__main__":
    unittest.main()
