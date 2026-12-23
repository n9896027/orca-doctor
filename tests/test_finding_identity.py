"""Legacy aliases must be unambiguous across the inventory, including healthy entries."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_v180_worktab_bloat import _make_paths, cli

AID = "abcd1234-2222-4333-8444-555555555555"
RID = "run_123456789"


class FindingIdentityTests(unittest.TestCase):
    def automations(self, *, other=None, extra_run=None):
        trigger = {"source": "issues", "event": "created"}
        listed = [{"id": AID, "enabled": True, "on": [trigger, trigger], "once": {}, "lastRunAt": 1}]
        runs = [{"id": "latest", "status": "failed", "runNumber": 8},
                {"id": RID, "status": "dispatched", "runNumber": 7}]
        if other:
            listed.append(other)
        if extra_run:
            runs.append(extra_run)

        def response(paths, args, timeout):
            return True, {"automations": listed} if args[1] == "list" else {"runs": runs}, ""

        with tempfile.TemporaryDirectory() as td, mock.patch.object(cli, "_run_orca_json", side_effect=response):
            _, findings, _ = cli._check_automation_health(_make_paths(Path(td)))
        return {row["id"]: row for row in findings}

    def test_automation_id_and_run_id_are_lossless(self):
        rows = self.automations()
        expected = {
            f"auto-dup-on-{AID}": "auto-dup-on-abcd1234",
            f"auto-once-no-by-{AID}": "auto-once-no-by-abcd1234",
            f"auto-fail-{AID}-8": "auto-fail-abcd1234-8",
            f"auto-stuck-{AID}-{RID}": "auto-stuck-abcd1234-run_1234",
        }
        self.assertEqual({key: row["legacyId"] for key, row in rows.items()}, expected)
        self.assertFalse(any(row["legacyIdAmbiguous"] for row in rows.values()))
        self.assertEqual(rows[f"auto-stuck-{AID}-{RID}"]["fixAction"], f"cancel_stuck_automation_run:{AID}:{RID}")

    def test_disabled_automation_and_settled_run_still_block_prefixes(self):
        rows = self.automations(other={"id": AID[:-1] + "6", "enabled": False})
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["legacyIdAmbiguous"] for row in rows.values()))
        rows = self.automations(extra_run={"id": RID + "0", "status": "completed"})
        self.assertTrue(rows[f"auto-stuck-{AID}-{RID}"]["legacyIdAmbiguous"])
        self.assertFalse(rows[f"auto-fail-{AID}-8"]["legacyIdAmbiguous"])

    def test_external_dispatch_uses_full_terminal_and_checks_even_healthy_peers(self):
        with tempfile.TemporaryDirectory() as td:
            paths = _make_paths(Path(td))
            with sqlite3.connect(Path(td) / "orchestration.db") as conn:
                conn.executescript("""
                    CREATE TABLE worker_dispatches(dispatch_id,agent_terminal_handle,updated_at,state);
                    CREATE TABLE worker_terminal_resources(owner_dispatch_id,terminal_handle,ownership_state);
                    INSERT INTO worker_dispatches VALUES ('ctx_12345678aa','term_AAAA','2020-01-01T00:00:00Z','ready');
                    INSERT INTO worker_dispatches VALUES ('ctx_12345678bb','term_BBBB','2020-01-01T00:00:00Z','ready');
                    INSERT INTO worker_terminal_resources VALUES ('ctx_12345678aa','term_AAAA','external');
                    INSERT INTO worker_terminal_resources VALUES ('ctx_12345678bb','term_BBBB','external');
                """)

            def read(args, timeout):
                return 0, "Reconnecting" if args[-1] == "term_AAAA" else "healthy", ""

            with mock.patch.object(cli, "_run_cmd", side_effect=read):
                rows, _ = cli._check_external_stuck_workers(paths, cli._now_ms())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "external-worker-stuck-ctx_12345678aa:term_AAAA")
            self.assertEqual(rows[0]["legacyId"], "external-worker-stuck-ctx_12345678")
            self.assertTrue(rows[0]["legacyIdAmbiguous"])
