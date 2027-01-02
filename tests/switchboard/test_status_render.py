"""status_render: the four concise sections, omission of empty parts, the last-5 cap, alignment, and --verbose printing the legacy report."""
import contextlib
import importlib.machinery
import importlib.util
import io
import re
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("status_render", REPO / "tools" / "status_render.py")
sr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sr)


def caretaker(name, repo="acme-org/widget-service", status="idle", rounds=3):
    return {"name": name, "status": status, "fleet": {"role": "caretaker", "repo": repo, "rounds": rounds}}


def done(i, state="completed", rc=0):
    return {"name": "widget-%d" % i, "repo": "acme-org/widget-api", "state": state, "busy": False, "rc": rc, "landed_sha": "abc%04d" % i, "started_at": i}


class TestStatusRender(unittest.TestCase):
    def test_caretakers_columns_align(self):
        lines = sr.caretakers_section([caretaker("a"), caretaker("a-very-long-caretaker-name", status="working")])
        self.assertEqual(lines[0], "Caretakers")
        header, first, second = lines[1:]
        for word in ("REPO", "STATE", "ROUNDS"):
            col = header.index(word)
            self.assertEqual(first[col - 1], " ")
            self.assertEqual(second[col - 1], " ")
        self.assertEqual(first.index("acme-org"), header.index("REPO"))
        self.assertEqual(second.index("acme-org"), header.index("REPO"))

    def test_caretakers_empty_and_non_caretakers_left_out(self):
        self.assertEqual(sr.caretakers_section([{"name": "x", "fleet": {"role": "builder"}}]), ["Caretakers", "  none"])

    def test_workers_active_then_recent_capped_at_five(self):
        rows = [done(i) for i in range(1, 9)] + [{"name": "run-1", "state": "running", "busy": True}, {"name": "q-1", "state": "queued", "busy": True}]
        lines = sr.workers_section(rows)[2:]
        self.assertEqual(len(lines), 7)
        self.assertIn("run-1", lines[0])
        self.assertIn("q-1", lines[1])
        text = "\n".join(lines)
        for i in (4, 5, 6, 7, 8):
            self.assertIn("widget-%d " % i, text + " ")
        self.assertNotIn("widget-3", text)
        self.assertIn("rc=0", lines[2])
        self.assertIn("sha=abc0004", lines[2])

    def test_workers_failed_shows_rc_and_untracked_rows(self):
        lines = sr.workers_section([done(1, "failed", 2), {"name": "untracked-1", "state": "completed", "rc": 0, "landed_sha": None}])
        text = "\n".join(lines)
        self.assertIn("rc=2", text)
        self.assertIn("untracked-1", text)

    def test_workers_title_counts_and_never_drops_active(self):
        act = [{"name": "act-%d" % i, "state": "running"} for i in range(40)]
        act += [{"name": "q-%d" % i, "state": "queued"} for i in range(3)]
        fin = [dict(done(i), name="fin-%d" % i) for i in range(30)]
        lines = sr.workers_section(act + fin)
        self.assertEqual(lines[0], "Active Cloud Workers (40 running, 3 queued)")
        text = "\n".join(lines)
        for r in act:
            self.assertIn(r["name"] + " ", text + " ")
        self.assertEqual(sum(1 for r in fin if r["name"] + " " in text), sr.RECENT_CAP)

    def test_workers_title_labels_pending_separately(self):
        rows = [{"name": "a", "state": "running"}, {"name": "b", "state": "queued"}, {"name": "c", "state": "pending"}]
        self.assertEqual(sr.workers_section(rows)[0], "Active Cloud Workers (1 running, 1 queued, 1 starting)")

    def test_workers_sync_max_note(self):
        rows = lambda n: [{"name": "w-%d" % i, "state": "running"} for i in range(n)]
        note = "(the Floor sync holds its maximum of 200 sessions"
        self.assertIn(note, "\n".join(sr.workers_section(rows(200))))
        self.assertNotIn(note, "\n".join(sr.workers_section(rows(199))))

    def test_workers_empty(self):
        self.assertEqual(sr.workers_section([]), ["Active Cloud Workers", "  none"])

    def test_health_lines_and_local_operators_only_when_positive(self):
        lines = sr.health_section(1000, {"relay": 990, "floor-live": 400})
        self.assertEqual(len(lines), 3)
        self.assertIn("fresh", lines[1])
        self.assertIn("stale", lines[2])
        self.assertNotIn("local operators", "\n".join(lines))
        with_ops = sr.health_section(1000, {"relay": 990, "floor-live": 990}, 2)
        self.assertEqual(len(with_ops), 4)
        self.assertIn("local operators", with_ops[3])
        self.assertEqual(with_ops[1].index("fresh"), with_ops[3].index("2"))

    def test_caretaker_rows_split_from_workers(self):
        ct = {"session": "ct-abc-p3ok", "mode": "orchestrator", "agent": "caretaker", "repo": "acme-org/widget-service", "state": "running"}
        author = {"name": "widget-1", "repo": "acme-org/widget-api", "state": "running", "agent": "author"}
        self.assertTrue(sr.is_caretaker(ct))
        self.assertFalse(sr.is_caretaker(author))
        self.assertTrue(sr.is_caretaker({"session": "ct-x"}))
        self.assertTrue(sr.is_caretaker({"agent": "orchestrator"}))
        text = "\n".join(sr.render_status({"floor_rows": [ct, author], "now": 1, "mtimes": {}}).splitlines())
        caretakers, workers = text.split("Active Cloud Workers")
        self.assertIn("ct-abc-p3ok", caretakers)
        self.assertNotIn("ct-abc-p3ok", workers)
        self.assertIn("widget-1", workers)
        self.assertNotIn("widget-1", caretakers)
        self.assertNotIn("none", caretakers)

    def test_caretakers_none_only_without_any(self):
        self.assertEqual(sr.caretakers_section([], [{"name": "widget-1", "agent": "author"}]), ["Caretakers", "  none"])

    def test_relay_ok_from_probe_sources(self):
        for source in ("floor-live", "pane-relay healthz"):
            text = "\n".join(sr.health_section(1000, {"floor-live": 995}, 0, {"ok": True, "source": source, "age_s": 5}))
            self.assertIn("ok via %s" % source, text)
            self.assertNotIn("missing", text.splitlines()[1])

    def test_relay_missing_when_probe_fails(self):
        self.assertIn("missing", sr.health_section(1000, {"floor-live": 995}, 0, {"ok": False, "source": "", "age_s": None})[1])

    def test_relay_stale_file_is_not_ok(self):
        line = sr.health_section(1000, {"floor-live": 995}, 0, {"ok": True, "source": "switchboard-relay.json", "age_s": 36000})[1]
        self.assertIn("stale", line)
        self.assertNotIn("ok", line)

    def test_probe_relay_sources(self):
        loader = importlib.machinery.SourceFileLoader("fsw_probe", str(REPO / "bin" / "fleet-switchboard"))
        mod = types.ModuleType("fsw_probe")
        mod.__file__ = str(REPO / "bin" / "fleet-switchboard")
        loader.exec_module(mod)
        no, yes = (lambda: False), (lambda: True)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(mod.probe_relay(d, {"floor-live": 990}, 1000, no)["source"], "floor-live")
            self.assertEqual(mod.probe_relay(d, {}, 1000, yes)["source"], "pane-relay healthz")
            self.assertFalse(mod.probe_relay(d, {"floor-live": 0}, 1000, no)["ok"])
            (Path(d) / "switchboard-relay.json").write_text("{}")
            self.assertEqual(mod.probe_relay(d, {}, 1000, no)["source"], "switchboard-relay.json")

    def test_caretaker_in_both_sources_listed_once(self):
        ct = {"session": "ct-abc", "mode": "orchestrator"}
        lines = sr.caretakers_section([caretaker("ct-abc")], [ct])
        self.assertEqual(sum("ct-abc" in l for l in lines), 1)

    def test_health_missing(self):
        self.assertIn("missing", "\n".join(sr.health_section(1000, {})))

    def test_decisions_omits_zero_parts(self):
        self.assertEqual(sr.decisions_section({"by_tier": {"human": 2}, "count": 2, "errors": 0})[1], "  2 waiting on you")
        self.assertEqual(sr.decisions_section({"by_tier": {}, "count": 0, "errors": 0})[1], "  nothing waiting")
        line = sr.decisions_section({"by_tier": {"human": 0, "cos": 3}, "errors": 1})[1]
        self.assertIn("3 with the Chief of Staff", line)
        self.assertNotIn("0 waiting", line)

    def test_render_has_four_sections(self):
        text = sr.render_status({"agents": [caretaker("a")], "floor_rows": [done(1)], "now": 100, "mtimes": {"relay": 99, "floor-live": 99}, "decisions": {"by_tier": {"human": 1}}})
        titles = [l for l in text.splitlines() if l and not l.startswith(" ")]
        self.assertEqual(titles, ["Caretakers", "Active Cloud Workers (0 running, 0 queued)", "Relay & Local Health", "Decisions / Waiting"])

    def test_collect_files_reads_state_dir(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "floor-live.json").write_text(json.dumps({"sessions": [{"name": "w", "busy": False}]}))
            rows, mtimes = sr.collect_files(d)
        self.assertEqual(len(rows), 1)
        self.assertIn("floor-live", mtimes)
        self.assertNotIn("relay", mtimes)

    def test_unreadable_sources_or_floor_problems_print_unknown_not_none(self):
        """RED on main: unreadable sources or floor-live problems must print 'unknown', never 'none'."""
        text_err = sr.render_status({
            "agents": [],
            "floor_rows": [],
            "now": 1000.0,
            "mtimes": {"relay": 990.0, "floor-live": 995.0},
            "decisions": {"by_tier": {}, "count": 0, "errors": 3, "stale": False},
        })
        ct_block, rest = text_err.split("Active Cloud Workers")
        wk_block, _ = rest.split("Relay & Local Health")
        self.assertIn("unknown", ct_block)
        self.assertNotIn("  none", ct_block)
        self.assertIn("unknown", wk_block)
        self.assertNotIn("  none", wk_block)

        text_prob = sr.render_status({
            "agents": [],
            "floor_rows": [],
            "floor_problems": ["floor-live.json unreadable (JSONDecodeError)"],
            "now": 1000.0,
            "mtimes": {"relay": 990.0},
            "decisions": {"by_tier": {}, "count": 0, "errors": 0, "stale": False},
        })
        ct_p, rest_p = text_prob.split("Active Cloud Workers")
        wk_p, _ = rest_p.split("Relay & Local Health")
        self.assertIn("unknown", ct_p)
        self.assertNotIn("  none", ct_p)
        self.assertIn("unknown", wk_p)
        self.assertNotIn("  none", wk_p)

    def test_running_cloud_caretaker_and_worker_records_appear_when_floor_live_empty(self):
        """RED on main: unconfirmed local Caretaker record shows source+age (never 'running') and workers show 'unknown' (never 'none') when floor-live.json is empty."""
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "floor-live.json").write_text(json.dumps({"sessions": []}))
            cloud = Path(d) / "cloud"
            cloud.mkdir()
            (cloud / "ct-widget-14.json").write_text(json.dumps({
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_ct_14",
                "work_id": "wrk_ct_14",
                "exec_transport": "queue",
                "started_at": "2026-12-31T01:40:00Z",
                "hard_deadline": "2099-01-01T00:00:00Z",
                "ended_at": None,
            }))
            # Ended and expired records must NOT appear as active
            (cloud / "ct-ended.json").write_text(json.dumps({
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_old",
                "hard_deadline": "2099-01-01T00:00:00Z",
                "ended_at": "2026-01-01T00:00:00Z",
            }))
            (cloud / "ct-expired.json").write_text(json.dumps({
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_exp",
                "hard_deadline": "2020-01-01T00:00:00Z",
                "ended_at": None,
            }))
            rows, mtimes, problems, cloud_rows = sr.collect_status_state(d)
        now_s = sr._parse_iso_epoch("2026-12-31T02:32:00Z")
        text = sr.render_status({
            "agents": [],
            "floor_rows": rows,
            "cloud_rows": cloud_rows,
            "floor_problems": problems,
            "now": now_s,
            "mtimes": {"relay": now_s - 5, "floor-live": now_s - 5},
            "decisions": {"by_tier": {}, "count": 0, "errors": 0, "stale": False},
        })
        ct_block, rest = text.split("Active Cloud Workers")
        wk_block, _ = rest.split("Relay & Local Health")
        self.assertIn("ct-widget-14", ct_block)
        self.assertIn("unknown (local record, 52m old)", ct_block)
        self.assertNotIn("running", ct_block)
        self.assertNotIn("ct-ended", ct_block)
        self.assertNotIn("ct-expired", ct_block)
        # Child workers of a cloud Caretaker live on Floor, not in local cloud/*.json:
        # must say 'unknown', never 'none' when floor-live has no rows.
        self.assertIn("unknown", wk_block)
        self.assertNotIn("  none", wk_block)

    def test_reconcile_closes_finished_cloud_records_from_stored_results_and_marks_not_live(self):
        """RED on main: accepted final results in exec-delivered-results.json close open cloud/*.json records
        idempotently (writing ended_at/state/floor_state/result_id) and cloud_record_live returns False for them."""
        import json
        import tempfile
        from fleetkit.switchboard import heavy_budget as hb

        cf_spec = importlib.util.spec_from_file_location("cloud_floor_close_test", REPO / "bin" / "cloud_floor.py")
        cf = importlib.util.module_from_spec(cf_spec)
        cf_spec.loader.exec_module(cf)
        cw_spec = importlib.util.spec_from_file_location("cloud_worker_close_test", REPO / "bin" / "cloud_worker.py")
        cw = importlib.util.module_from_spec(cw_spec)
        cw_spec.loader.exec_module(cw)
        cw.H["NAME_RE"] = re.compile(r"[a-z0-9][a-z0-9-]{0,63}", re.ASCII)
        cf.D = {
            "parse_bounded": json.loads, "valid_name": cw.valid_name,
            "record_lock": cw.record_lock, "save_record": cw.save_record,
            "remove_record": cw.remove_record, "RECORD_MAX": cw.RECORD_MAX,
            "CloudError": cw.CloudError,
        }

        with tempfile.TemporaryDirectory() as d:
            cloud = Path(d) / "cloud"
            cloud.mkdir()
            cw.save_record(d, {
                "worker": "ct-done-12", "url": "https://floor.example.internal", "runtime_id": "floor/ct-done-12",
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_done_12",
                "work_id": "wrk_done_12",
                "exec_transport": "queue",
                "hard_deadline": "2099-01-01T00:00:00Z",
            })
            cw.save_record(d, {
                "worker": "ct-still-live-17", "url": "https://floor.example.internal", "runtime_id": "floor/ct-still-live-17",
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_live_17",
                "work_id": "wrk_live_17",
                "exec_transport": "queue",
                "hard_deadline": "2099-01-01T00:00:00Z",
            })
            # Reused worker name whose new launch has no work_id yet must NOT be closed by an old run's receipt
            cw.save_record(d, {
                "worker": "ct-reused-name", "url": "https://floor.example.internal", "runtime_id": "floor/ct-reused-name",
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_reused_new",
                "work_id": "",
                "exec_idempotency_key": "c-reused-new",
                "exec_transport": "queue",
                "hard_deadline": "2099-01-01T00:00:00Z",
            })
            # Record with empty work_id but matching exec_idempotency_key IS closed by reconcile
            cw.save_record(d, {
                "worker": "ct-idem-only", "url": "https://floor.example.internal", "runtime_id": "floor/ct-idem-only",
                "agent": "caretaker",
                "mode": "orchestrator",
                "repo": "acme-org/widget-service",
                "session": "ses_idem_only",
                "work_id": "",
                "exec_idempotency_key": "c-idem-only-1",
                "exec_transport": "queue",
                "hard_deadline": "2099-01-01T00:00:00Z",
            })
            (Path(d) / "exec-delivered-results.json").write_text(json.dumps({
                "delivered": {
                    "res_done_12": {
                        "worker": "ct-done-12",
                        "work_id": "wrk_done_12",
                        "status": "done",
                        "disposition": "accepted",
                        "notice_sent": True,
                        "delivered_at": 1798674619,
                    },
                    "res_idem_only": {
                        "worker": "ct-idem-only",
                        "work_id": "wrk_idem_only",
                        "idempotency_key": "c-idem-only-1",
                        "status": "done",
                        "disposition": "accepted",
                        "notice_sent": True,
                        "delivered_at": 1798674610,
                    },
                    "res_reused_old": {
                        "worker": "ct-reused-name",
                        "work_id": "wrk_reused_old",
                        "idempotency_key": "c-reused-old",
                        "status": "done",
                        "disposition": "accepted",
                        "notice_sent": True,
                        "delivered_at": 1798674000,
                    },
                    # Objective check result must NOT close the still-live parent record
                    "res_oc_17": {
                        "worker": "ct-still-live-17",
                        "work_id": "wrk_live_17:objective_check",
                        "status": "done",
                        "disposition": "accepted",
                        "notice_sent": True,
                        "delivered_at": 1798674620,
                    },
                },
            }))
            closed1 = cf.reconcile_closed_cloud_records(d)
            closed2 = cf.reconcile_closed_cloud_records(d)
            self.assertEqual(closed1, 2)
            self.assertEqual(closed2, 0)  # idempotent on restart / repeat tick

            rec_done = json.loads((cloud / "ct-done-12.json").read_text())
            rec_idem = json.loads((cloud / "ct-idem-only.json").read_text())
            rec_live = json.loads((cloud / "ct-still-live-17.json").read_text())
            rec_reused = json.loads((cloud / "ct-reused-name.json").read_text())
            self.assertEqual(rec_done["state"], "done")
            self.assertEqual(rec_done["floor_state"], "done")
            self.assertEqual(rec_done["result_id"], "res_done_12")
            self.assertTrue(rec_done.get("ended_at"))
            self.assertEqual(rec_idem["work_id"], "wrk_idem_only")
            self.assertTrue(rec_idem.get("ended_at"))
            self.assertIsNone(rec_live.get("ended_at"))
            self.assertIsNone(rec_reused.get("ended_at"))

            # Direct deliver_fn path: old result arriving after a new launch with the same name must NOT close the new record
            self.assertFalse(cf._close_cloud_record_from_result(
                d, "ct-reused-name", work_id="wrk_reused_old", idempotency_key="c-reused-old",
                status="done", result_id="res_reused_old", ended_at_epoch=1798674000,
            ))
            self.assertIsNone(json.loads((cloud / "ct-reused-name.json").read_text()).get("ended_at"))

            # A failing reconcile must never stop exec_supervisor_tick
            orig_rec = cf.reconcile_closed_cloud_records
            cf.reconcile_closed_cloud_records = lambda _sd: (_ for _ in ()).throw(RuntimeError("boom"))
            try:
                tick_res = cf.exec_supervisor_tick(d, engine=None, env={})
                self.assertIsInstance(tick_res, dict)
            finally:
                cf.reconcile_closed_cloud_records = orig_rec

            # cloud_record_live must treat the closed record as NOT live (stops false quiet/lost-worker notices)
            self.assertFalse(hb.cloud_record_live(rec_done, "ct-done-12", set(), {}, 1798675000.0))
            self.assertTrue(hb.cloud_record_live(rec_live, "ct-still-live-17", set(), {}, 1798675000.0))

            # status_render must drop ct-done-12 and keep ct-still-live-17
            (Path(d) / "floor-live.json").write_text(json.dumps({"sessions": []}))
            rows, mtimes, problems, cloud_rows = sr.collect_status_state(d)
            text = sr.render_status({
                "agents": [], "floor_rows": rows, "cloud_rows": cloud_rows, "floor_problems": problems,
                "now": 1798675000.0, "mtimes": mtimes, "decisions": {"by_tier": {}, "count": 0, "errors": 0},
            })
            self.assertNotIn("ct-done-12", text)
            self.assertIn("ct-still-live-17", text)


class TestStatusVerbose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("sb_status_render", str(REPO / "bin" / "fleet-switchboard"))
        spec = importlib.util.spec_from_loader("sb_status_render", loader)
        cls.sb = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.sb)

    def run_status(self, verbose, broken=False):
        sb = self.sb
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        saved_state = sb.state_dir_path
        sb.state_dir_path = lambda: Path(tmp.name)   # no host state is read
        self.addCleanup(setattr, sb, "state_dir_path", saved_state)
        if broken:
            def refuse():
                raise OSError("state refused")
            sb.state_dir_path = refuse
        report = {"ok": True, "agents": {"ok": True, "list": []}, "decisions": {"by_tier": {}, "count": 0, "errors": 0}}
        sb_collect, sb_format, sb_cloud = sb.collect_status, sb.format_status, sb.load_module
        sb.collect_status = lambda runner, now: report
        sb.format_status = lambda r: "LEGACY-REPORT"
        sb.load_module = lambda name: (_ for _ in ()).throw(RuntimeError("off")) if name in ("cloud_worker", "pass_timing") else sb_cloud(name)
        buf, err = io.StringIO(), io.StringIO()
        self.stderr = err
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                code = sb.cmd_status(types.SimpleNamespace(json=False, verbose=verbose), None, lambda: 1000.0)
        finally:
            sb.collect_status, sb.format_status, sb.load_module = sb_collect, sb_format, sb_cloud
        return code, buf.getvalue()

    def test_verbose_prints_legacy_report(self):
        code, out = self.run_status(True)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("LEGACY-REPORT\n"))

    def test_a_failing_renderer_falls_back_and_says_why(self):
        code, out = self.run_status(False, broken=True)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("LEGACY-REPORT\n"))
        self.assertIn("state refused", self.stderr.getvalue())
        self.assertIn("concise output failed", self.stderr.getvalue())

    def test_default_prints_sections_not_legacy(self):
        code, out = self.run_status(False)
        self.assertEqual(code, 0)
        self.assertNotIn("LEGACY-REPORT", out)
        self.assertIn("Decisions / Waiting", out)


if __name__ == "__main__":
    unittest.main()
