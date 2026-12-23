"""Exercise mutations only against temporary paths and simulated command responses."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_v180_worktab_bloat as fixtures

cli = fixtures.cli
AID = "11111111-2222-4333-8444-555555555555"
RID = "run_123456789"
STOP = "stop_external_worker:ctx_aaaa:term_aaaa"


def response(result):
    return 0, json.dumps({"ok": True, "result": result}), ""


STOP_OK = response({"dispatchId": "ctx_aaaa", "terminalHandle": "term_aaaa", "processAction": "none"})
SHOW_EXITED = response({"dispatchId": "ctx_aaaa", "terminalHandle": "term_aaaa", "host": "local",
                        "ownershipState": "external", "liveness": "exited", "stopReason": "exited", "keepOpen": False})
CLOSE_OK = response({"terminalHandle": "term_aaaa"})


class FixGuards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = fixtures._make_paths(self.root)
        self.cfg = self.paths.codex_config_path
        for name, result in [("_run_cmd", (0, "", "")), ("_run_orca_json", (False, None, "offline"))]:
            patch = mock.patch.object(cli, name, return_value=result)
            self.addCleanup(patch.stop)
            setattr(self, name, patch.start())

    def refuse(self, action):
        self.assertFalse(cli.run_fix(self.paths, action, "en")["ok"])
        self._run_cmd.assert_not_called()

    def test_unrelated_terminal_cannot_be_closed(self):
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            self.refuse("stop_external_worker:ctx_aaaa:term_bbbb")

    def test_failed_stop_never_closes_terminal(self):
        self._run_cmd.return_value = (1, "", "unconfirmed")
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])
        self.assertFalse(any("close" in c.args[0] for c in self._run_cmd.call_args_list))

    def test_cancel_only_revalidated_stuck_run(self):
        for state in ("running", "completed", "dispatched"):
            run = {"status": state, "id": RID, "startedAt": cli._now_ms()}
            self._run_orca_json.return_value = (True, {"runs": [run]}, "")
            self.refuse(f"cancel_stuck_automation_run:{AID}:{RID}")
        run["startedAt"] -= 91 * 60 * 1000
        self.assertTrue(cli.run_fix(self.paths, f"cancel_stuck_automation_run:{AID}:{RID}")["ok"])
        self.assertIn(RID, self._run_cmd.call_args.args[0])

    def test_rerun_refuses_uncertain_or_recovered_status(self):
        for rows in ([], [None], [{"status": "completed"}], [{"status": "unknown"}],
                     [{"status": "failed", "error": "canceled by user"}]):
            self._run_orca_json.reset_mock()
            self._run_orca_json.return_value = (True, {"runs": rows}, "")
            self.refuse("rerun_automation:" + AID)
            self.assertEqual(self._run_orca_json.call_count, 1)

    def test_once_deadline_requires_same_automation_and_unset_deadline(self):
        for row in ({"id": "other", "once": {}}, {"id": AID}, {"id": AID, "once": {"by": "future"}}):
            self._run_orca_json.return_value = (True, {"automation": row}, "")
            self.refuse("add_once_deadline:" + AID)

    def test_dedupe_refuses_lossy_filter_changes(self):
        base = {"source": "github", "event": "pr_opened", "in": ["repo:1"]}
        for extra in ({"subject": "another"}, {"fromOwner": True}, {"contains": "only this"}):
            row = {"id": AID, "on": [base, {**base, **extra}]}
            self._run_orca_json.return_value = (True, {"automation": row}, "")
            self.refuse("dedupe_automation_triggers:" + AID)
        row["on"] = [base, base]
        self.assertTrue(cli.run_fix(self.paths, "dedupe_automation_triggers:" + AID)["ok"])
        self.assertEqual(self._run_cmd.call_args.args[0].count("--on"), 1)

    def test_stagger_never_collapses_multiple_runs_into_one(self):
        row = {"id": AID, "agentId": "pi", "enabled": True, "rrule": "*/10 * * * *"}
        self._run_orca_json.return_value = (True, {"automations": [row, {**row, "id": "other"}]}, "")
        self.refuse("stagger_pi_schedule:" + AID)

    def test_plugin_must_still_be_faulty(self):
        self._run_orca_json.return_value = (True, {"plugins": [{"pluginKey": "local.demo", "status": "running"}]}, "")
        self.refuse("disable_faulty_plugin:local.demo")

    def test_worktree_probe_failure_cannot_authorize_repo_hide(self):
        with mock.patch.object(cli, "_collect_stale_git_repos", return_value=[{"id": "a", "displayName": "a"}]):
            for res in ((False, None, "offline"), (True, {}, ""), (True, {"worktrees": [None]}, "")):
                self._run_orca_json.reset_mock()
                self._run_orca_json.return_value = res
                self.refuse("hide_stale_repos:auto")
                self.assertEqual(self._run_orca_json.call_count, 1)

    def test_log_parent_symlink_cannot_move_external_files(self):
        external = self.root / "elsewhere"
        external.mkdir()
        log = external / "example.old"
        log.write_text("keep")
        (self.root / "logs").symlink_to(external, target_is_directory=True)
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_TRASH_DIR": str(self.root / "trash")}):
            self.assertEqual(cli.run_fix(self.paths, "trim_rotated_logs:auto")["movedCount"], 0)
        self.assertEqual(log.read_text(), "keep")

    def test_soul_hardlink_cannot_edit_other_file(self):
        folder = self.paths.orca_bots_dir / "demo"
        folder.mkdir(parents=True)
        external = self.root / "external"
        external.write_text("keep")
        os.link(external, folder / "SOUL.md")
        self.refuse("append_soul_no_reply_rule:demo")
        self.assertEqual(external.read_text(), "keep")

    def test_mcp_backup_does_not_follow_symlink_or_overwrite_previous_backup(self):
        initial = "[mcp_servers.gflow]\nenabled = true\n"
        self.cfg.write_text(initial)
        dst = self.root / "keep"
        dst.write_text("original")
        day = cli.datetime.datetime.now(tz=cli.local_tz()).strftime("%Y%m%d")
        bak = self.root / (self.cfg.name + ".bak." + day)
        bak.symlink_to(dst)
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "1"}):
            cli.run_fix(self.paths, "tighten_codex_global_mcp:gflow")
        self.assertEqual(dst.read_text(), "original")
        self.assertTrue(self.cfg.read_text() == initial or
                        any(p.read_text() == initial for p in self.root.glob("*.bak.*") if not p.is_symlink()))

    def test_mcp_verification_failure_restores_exact_bytes(self):
        data = b"[mcp_servers.gflow]\r\nenabled = true\r\n"
        self.cfg.write_bytes(data)
        self._run_cmd.return_value = (1, "", "rejected")
        with mock.patch.object(cli.shutil, "which", return_value="/fixture/codex"), \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0"}):
            self.assertFalse(cli.run_fix(self.paths, "tighten_codex_global_mcp:gflow")["ok"])
        self.assertEqual(self.cfg.read_bytes(), data)
        self._run_cmd.assert_called_once()

    def test_cleanup_does_not_claim_preview_count_when_nothing_removed(self):
        with mock.patch.object(cli, "_collect_cleanup_candidates", return_value={"count": 2, "reclaimMb": 12.5}):
            self._run_orca_json.return_value = (True, {"removed": []}, "")
            res = cli.run_fix(self.paths, "run_workspace_cleanup:auto")
        self.assertEqual((res["removedCount"], res["reclaimedMb"]), (0, 0))

    def test_mcp_rollback_does_not_clobber_a_concurrent_edit(self):
        self.cfg.write_text("[mcp_servers.gflow]\nenabled = true\n")

        def concurrent(*args, **kwargs):
            self.cfg.write_text("# user changed this file\n")
            return 1, "", "rejected"

        self._run_cmd.side_effect = concurrent
        with mock.patch.object(cli.shutil, "which", return_value="/fixture/codex"), \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0"}):
            result = cli.run_fix(self.paths, "tighten_codex_global_mcp:gflow")
        self.assertFalse(result["ok"])
        self.assertEqual(self.cfg.read_text(), "# user changed this file\n")
        self.assertIn(".bak.", result["message"])

    def test_mcp_confirmation_requires_disabled_target_and_preserves_other_tables(self):
        self.cfg.write_text("[mcp_servers.gflow]\nenabled = true\n[[tools]]\nenabled = true\n")
        self._run_cmd.return_value = (0, '[{"name":"gflow","enabled":false}]', "")
        with mock.patch.object(cli.shutil, "which", return_value="/fixture/codex"), \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0"}):
            result = cli.run_fix(self.paths, "tighten_codex_global_mcp:gflow")
        self.assertTrue(result["ok"])
        self.assertEqual(self.cfg.read_text(), "[mcp_servers.gflow]\nenabled = false\n[[tools]]\nenabled = true\n")
        self.assertEqual(len(list(self.root.glob("*.bak.*"))), 1)

    def test_external_stop_requires_successful_envelope_before_exact_close(self):
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            self._run_cmd.return_value = (0, '{"ok":false}', "")
            self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])
            self.assertEqual(self._run_cmd.call_count, 1)
            self._run_cmd.return_value = (0, '{"ok":true}', "")
            self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])
            self._run_cmd.side_effect = [STOP_OK, SHOW_EXITED, CLOSE_OK]
            self.assertTrue(cli.run_fix(self.paths, STOP)["ok"])
            self.assertIn("term_aaaa", self._run_cmd.call_args.args[0])

    def test_pid_reuse_between_ps_samples_never_signals_new_process(self):
        self.paths.cleannest_bin = str(self.root / "fixture")
        Path(self.paths.cleannest_bin).touch()
        payload = '{"orphans":[{"pid":987654,"is_reapable_orphan":true,"process_name":"helper"}]}'
        self._run_cmd.side_effect = [
            (0, payload, ""),
            (0, "987654 1 Tue Dec 22 10:01:00 2026 helper helper", ""),
            (0, "987654 1 Tue Dec 22 10:02:00 2026 helper helper", ""),
        ]
        with mock.patch.object(cli.os, "kill") as kill:
            result = cli.run_fix(self.paths, "sweep_orphan_mcps:auto")
            kill.assert_not_called()
        self.assertEqual(result["terminatedPids"], [])
        self.assertEqual(self._run_cmd.call_count, 3)

    def test_stable_orphan_identity_allows_one_signal(self):
        self.paths.cleannest_bin = str(self.root / "fixture")
        Path(self.paths.cleannest_bin).touch()
        payload = '{"orphans":[{"pid":987654,"is_reapable_orphan":true,"process_name":"helper"}]}'
        snapshot = (0, "987654 1 Tue Dec 22 10:01:00 2026 helper helper", "")
        self._run_cmd.side_effect = [(0, payload, ""), snapshot, snapshot]
        with mock.patch.object(cli.os, "kill") as kill:
            result = cli.run_fix(self.paths, "sweep_orphan_mcps:auto")
            kill.assert_called_once_with(987654, cli.signal.SIGTERM)
        self.assertEqual(result["terminatedPids"], [987654])

    def test_release_candidates_need_local_host_and_known_liveness(self):
        row = {"terminalState": "reclaimable", "dispatchId": "ctx_aaaa", "state": "settled",
               "liveness": "exited", "host": "local", "keepOpen": False, "stopReason": "exited"}
        for patch in ({"host": ""}, {"host": "remote"}, {"liveness": "unverifiable"}, {"liveness": "live"}):
            self._run_orca_json.return_value = (True, {"workers": [{**row, **patch}]}, "")
            self.assertEqual(cli._collect_releasable_workers(self.paths), [])
        self._run_orca_json.return_value = (True, {"workers": [row]}, "")
        self.assertEqual(cli._collect_releasable_workers(self.paths)[0]["dispatchId"], "ctx_aaaa")

    def test_release_pending_does_not_count_as_released(self):
        with mock.patch.object(cli, "_collect_releasable_workers", return_value=[{"dispatchId": "ctx_aaaa"}]):
            self._run_orca_json.return_value = (True, {"terminalState": "release_pending"}, "")
            result = cli.run_fix(self.paths, "release_settled_workers:auto")
        self.assertFalse(result["ok"])
        self.assertEqual(result["releasedCount"], 0)

    def test_stop_and_close_reject_conflicting_receipts(self):
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            self._run_cmd.return_value = (0, '{"ok":true,"result":{"dispatchId":"ctx_other"}}', "")
            self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])
            self.assertEqual(self._run_cmd.call_count, 1)
            self._run_cmd.side_effect = [STOP_OK, SHOW_EXITED, (0, '{"ok":false}', "")]
            self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])

    def test_global_cleanup_only_previews_even_if_run_would_report_success(self):
        preview = {"rows": [{"id": "A", "evaluation": {"action": "remove"}, "sizeBytes": 1024}]}
        self._run_orca_json.side_effect = [(True, preview, ""), (True, {"removed": [{"id": "B"}]}, "")]
        result = cli.run_fix(self.paths, "run_workspace_cleanup:auto")
        self.assertFalse(result["ok"])
        self.assertEqual(result["removedCount"], 0)
        self.assertEqual(result["preview"]["count"], 1)
        self.assertIn("orca workspace cleanup preview", result["message"])
        self.assertEqual([c.args[1][2] for c in self._run_orca_json.call_args_list], ["preview"])

    def test_legacy_optimize_never_schedules_global_cleanup(self):
        preview = {"count": 2, "reclaimMb": 8.0, "names": ["one", "two"]}
        with mock.patch.object(cli, "_orca_native_disk_cleanup_active", return_value=False), \
             mock.patch.object(cli, "_collect_cleanup_candidates", return_value=preview):
            result = cli.run_fix(self.paths, "optimize_all:safe")
        self.assertEqual(result["steps"], [])
        self.assertEqual(result["appliedCount"], 0)
        self.assertIn("orca workspace cleanup preview", result["message"])
        self.assertFalse(any(c.args[1][:3] == ["workspace", "cleanup", "run"]
                             for c in self._run_orca_json.call_args_list))

    def test_unverified_exit_or_changed_ownership_retains_terminal(self):
        row = {"dispatchId": "ctx_aaaa", "terminalHandle": "term_aaaa", "ownershipState": "external",
               "liveness": "exited", "host": "local", "keepOpen": False, "stopReason": "exited"}
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            for patch in ({"liveness": "unverifiable"}, {"liveness": "live"}, {"liveness": None},
                          {"terminalHandle": "term_bbbb"}, {"dispatchId": "ctx_other"},
                          {"ownershipState": "owned"}, {"host": "remote"}, {"keepOpen": True},
                          {"stopReason": "lost"}, {"stopReason": None}, {"keepOpen": None}):
                self._run_cmd.reset_mock()
                self._run_cmd.side_effect = [STOP_OK, response({**row, **patch})]
                result = cli.run_fix(self.paths, STOP, "en")
                self.assertFalse(result["ok"])
                self.assertIn("manual", result["message"].lower())
                self.assertEqual([c.args[0][2] for c in self._run_cmd.call_args_list],
                                 ["worker-stop", "worker-show"])

    def test_stop_requires_explicit_ids_and_process_action(self):
        with mock.patch.object(cli, "_check_external_stuck_workers",
                               return_value=([{"fixAction": STOP, "fixable": True}], [])):
            for receipt in ({}, {"dispatchId": "ctx_aaaa"},
                            {"dispatchId": "ctx_aaaa", "terminalHandle": "term_aaaa"},
                            {"dispatchId": "ctx_aaaa", "terminalHandle": "term_aaaa",
                             "processAction": "closed_agent_terminal"}):
                self._run_cmd.reset_mock()
                self._run_cmd.return_value = response(receipt)
                self.assertFalse(cli.run_fix(self.paths, STOP)["ok"])
                self.assertEqual(self._run_cmd.call_count, 1)

    def test_external_resource_requires_exact_handle_before_read(self):
        with sqlite3.connect(self.root / "orchestration.db") as conn:
            conn.executescript("""
                CREATE TABLE worker_dispatches(dispatch_id,agent_terminal_handle,updated_at,state);
                CREATE TABLE worker_terminal_resources(owner_dispatch_id,terminal_handle,ownership_state);
                INSERT INTO worker_dispatches VALUES ('ctx_aaaa','term_aaaa','2020-01-01T00:00:00Z','ready');
                INSERT INTO worker_terminal_resources VALUES ('ctx_aaaa','term_bbbb','external');
            """)
        self._run_cmd.return_value = (0, "Reconnecting", "")
        self.assertEqual(cli._check_external_stuck_workers(self.paths, cli._now_ms())[0], [])
        self._run_cmd.assert_not_called()
        with sqlite3.connect(self.root / "orchestration.db") as conn:
            conn.execute("UPDATE worker_terminal_resources SET terminal_handle='term_aaaa'")
        rows, _ = cli._check_external_stuck_workers(self.paths, cli._now_ms())
        self.assertEqual([f["fixAction"] for f in rows], [STOP])

    def test_external_resource_missing_handle_schema_is_visible_and_manual(self):
        with sqlite3.connect(self.root / "orchestration.db") as conn:
            conn.executescript("""
                CREATE TABLE worker_dispatches(dispatch_id,agent_terminal_handle,updated_at,state);
                CREATE TABLE worker_terminal_resources(owner_dispatch_id,ownership_state);
            """)
        rows, _ = cli._check_external_stuck_workers(self.paths, cli._now_ms())
        self.assertEqual([f["id"] for f in rows], ["external-worker-scan-incomplete"])
        self.assertFalse(rows[0]["fixable"])
        self._run_cmd.assert_not_called()
