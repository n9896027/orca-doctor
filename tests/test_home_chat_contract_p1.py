"""Cross-repo Home Chat contract regression tests (P1-6)."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "skills" / "orca-doctor" / "scripts"))

import orca_doctor_cli as cli  # noqa: E402


def _seed_minimal_orca_dbs(
    root: Path,
    *,
    include_live_work: bool = True,
    include_session_record: bool = True,
    payload_bytes: int = 1024,
) -> cli.DoctorPaths:
    profile_db = root / "profiles" / "local-default" / "profile-state.db"
    profile_db.parent.mkdir(parents=True, exist_ok=True)
    p_conn = sqlite3.connect(profile_db)
    p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    p_conn.execute(
        "CREATE TABLE profile_state_document_parts (domain TEXT NOT NULL, part_key TEXT NOT NULL, payload TEXT NOT NULL)"
    )
    p_conn.execute(
        "INSERT INTO profile_state_documents (domain, payload) VALUES (?, ?)",
        (
            "bots",
            json.dumps(
                [
                    {
                        "id": "b1",
                        "name": "lead-bot",
                        "folder": "lead-bot",
                        "agent": "antigravity",
                        "chatSessionId": "sid-home-1",
                    }
                ]
            ),
        ),
    )
    p_conn.commit()
    p_conn.close()

    session_db = root / "agent-session-domain.db"
    s_conn = sqlite3.connect(session_db)
    s_conn.execute(
        "CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT NOT NULL)"
    )
    s_conn.execute(
        "CREATE TABLE journal_chat_state (session_id TEXT PRIMARY KEY, last_activity_at INTEGER)"
    )
    if include_session_record:
        s_conn.execute(
            "INSERT INTO agent_session_records VALUES (?, ?)",
            (
                "sid-home-1",
                json.dumps(
                    {
                        "sessionId": "sid-home-1",
                        "provider": "antigravity",
                        "updatedAt": 1_000_000_000_000,
                        "lastTurn": {
                            "state": "settled",
                            "at": 1_000_000_000_000,
                            "outcome": "success",
                        },
                    }
                ),
            ),
        )
    s_conn.execute("INSERT INTO journal_chat_state VALUES (?, ?)", ("sid-home-1", 1_000_000_000_000))
    if include_live_work:
        s_conn.execute(
            "CREATE TABLE journal_items (session_id TEXT NOT NULL, payload_json TEXT, output_blob BLOB, live_work INTEGER DEFAULT 0)"
        )
        s_conn.execute(
            "INSERT INTO journal_items VALUES (?, ?, ?, ?)",
            ("sid-home-1", "x" * payload_bytes, b"", 0),
        )
    else:
        s_conn.execute(
            "CREATE TABLE journal_items (session_id TEXT NOT NULL, payload_json TEXT, output_blob BLOB)"
        )
        s_conn.execute(
            "INSERT INTO journal_items VALUES (?, ?, ?)",
            ("sid-home-1", "x" * payload_bytes, b""),
        )
    s_conn.commit()
    s_conn.close()

    return cli.DoctorPaths(
        orca_bin="/usr/bin/false",
        cleannest_bin="/nonexistent/cleannest",
        orca_support_dir=root,
        orca_bots_dir=root / "bots",
        codex_config_path=root / "codex.toml",
        cleannest_metrics_db=root / "cleannest.db",
    )


class HomeChatContractP1Tests(unittest.TestCase):
    def test_home_chat_only_bypasses_global_audit_and_emits_status_codes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = _seed_minimal_orca_dbs(root, payload_bytes=2048)
            buf = io.StringIO()
            with mock.patch.object(cli, "get_paths", return_value=paths), \
                 mock.patch.object(cli, "run_audit", side_effect=AssertionError("must not call global run_audit")), \
                 mock.patch.object(sys, "argv", ["orca_doctor_cli.py", "audit", "--lang", "zh", "--home-chat-only", "--json"]), \
                 redirect_stdout(buf):
                rc = cli.main()
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["dimensions"]), 1)
            self.assertEqual(payload["dimensions"][0]["id"], "home_chat_bloat")
            self.assertEqual(payload["dimensions"][0]["homeChatScan"], "complete")
            self.assertIsNone(payload["dimensions"][0]["homeChatScanReason"])
            self.assertEqual(len(payload["telemetry"]["botChats"]), 1)

    def test_home_chat_marks_incomplete_when_backend_wal_scan_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = _seed_minimal_orca_dbs(Path(td), payload_bytes=2048)
            with mock.patch.object(cli, "_index_agy_conversation_db_bytes", return_value=({}, False)):
                dim, findings, _ = cli._check_home_chat_bloat(paths, "zh", home_only=True)
            self.assertEqual(dim["homeChatScan"], "incomplete")
            self.assertEqual(dim["status"], "warning")
            self.assertTrue(any(f.get("id") == "work-tab-scan-incomplete" for f in findings))

    def test_home_only_rejects_missing_live_work_or_missing_session_record(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_no_lw = _seed_minimal_orca_dbs(Path(td) / "no_lw", include_live_work=False)
            dim1, _, _ = cli._check_home_chat_bloat(p_no_lw, "zh", home_only=True)
            self.assertEqual(dim1["homeChatScan"], "incomplete")

            p_no_rec = _seed_minimal_orca_dbs(Path(td) / "no_rec", include_session_record=False)
            dim2, _, _ = cli._check_home_chat_bloat(p_no_rec, "zh", home_only=True)
            self.assertEqual(dim2["homeChatScan"], "incomplete")
            self.assertEqual(dim2["homeChatScanReason"], "missing_home_record")

    def test_legacy_activity_column_preserves_sizes_and_never_asserts_idle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = _seed_minimal_orca_dbs(Path(td), include_live_work=False)
            for home_only in (False, True):
                with self.subTest(home_only=home_only):
                    dim, findings, telemetry = cli._check_home_chat_bloat(paths, "en", home_only=home_only)
                    self.assertEqual(dim["status"], "warning")
                    self.assertEqual(dim["homeChatScan"], "incomplete")
                    self.assertEqual(dim["homeChatScanReason"], "missing_live_work")
                    self.assertIn("journal_items.live_work", dim["summary"])
                    self.assertEqual(findings, [])
                    row = telemetry["botChats"][0]
                    self.assertEqual(row["kb"], 1)
                    self.assertIsNone(row["liveWork"])
                    self.assertFalse(row["isIdle"])

    def test_legacy_home_cli_returns_warning_or_real_error_with_reason(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for size, status, code in [(1, "warning", 1), (1024, "error", 2)]:
                paths = _seed_minimal_orca_dbs(Path(td) / str(size), include_live_work=False,
                                                payload_bytes=size * 1024)
                output = io.StringIO()
                with mock.patch.object(cli, "get_paths", return_value=paths), \
                     mock.patch.object(sys, "argv", ["doctor", "audit", "--home-chat-only", "--json"]), \
                     redirect_stdout(output):
                    self.assertEqual(cli.main(), code)
                dim = json.loads(output.getvalue())["dimensions"][0]
                self.assertEqual(dim["status"], status)
                self.assertEqual(dim["homeChatScanReason"], "missing_live_work")
                self.assertIn("live_work", dim["summary"])

    def test_other_failures_are_distinct_from_legacy_activity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = _seed_minimal_orca_dbs(Path(td))
            with sqlite3.connect(Path(td) / "agent-session-domain.db") as conn:
                conn.execute("DROP TABLE journal_items")
            for home_only in (False, True):
                dim, _, _ = cli._check_home_chat_bloat(paths, home_only=home_only)
                self.assertEqual(dim["homeChatScanReason"], "unsupported_journal_schema")
            with mock.patch.object(cli, "_open_sqlite_ro", return_value=None):
                dim, _, _ = cli._check_home_chat_bloat(paths)
                self.assertEqual(dim["homeChatScanReason"], "database_unavailable")


if __name__ == "__main__":
    unittest.main()
