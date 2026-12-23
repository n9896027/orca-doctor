#!/usr/bin/env python3
"""Unit tests for Doctor for Orca v1.8.0 work-tab multimodal bloat detection and open_clean_tab."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CLI_DIR = Path(__file__).resolve().parent.parent / "skills" / "orca-doctor" / "scripts"
sys.path.insert(0, str(CLI_DIR))

import orca_doctor_cli as cli  # noqa: E402


def _make_paths(root: Path) -> cli.DoctorPaths:
    return cli.DoctorPaths(
        orca_bin="/nonexistent-orca-bin",
        cleannest_bin="/nonexistent-cleannest-bin",
        orca_support_dir=root,
        orca_bots_dir=root / "bots",
        codex_config_path=root / "missing.toml",
        cleannest_metrics_db=root / "missing.sqlite3",
    )


def _create_sparse_db(path: Path, size_mb: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        fh.truncate(int(size_mb * 1024 * 1024))


class TestWorkTabBloatAndCleanHandoff(unittest.TestCase):
    def _build_fixture(
        self,
        root: Path,
        *,
        now_ms: int,
        warn_db_mb: float = 52.0,
        err_db_mb: float = 120.0,
    ) -> cli.DoctorPaths:
        prof = root / "profiles" / "local-default"
        prof.mkdir(parents=True, exist_ok=True)
        (root / "bots").mkdir(exist_ok=True)
        (root / "logs").mkdir(exist_ok=True)

        bots = [
            {
                "id": "bot-coord-1",
                "name": "CoordBot",
                "folder": "coord",
                "agent": "antigravity",
                "chatSessionId": "sid-home-coord-0001",
                "folderWorkspaceId": "ws-bot-coord-uuid",
                "launch": {"options": {"model": "gemini-pro-orchestrator-neon", "effort": "medium"}},
            }
        ]
        unified_tabs_bot = [
            {
                "id": "structured-agent-session-sid-home-coord-0001",
                "entityId": "sid-home-coord-0001",
                "contentType": "agent-session",
                "label": "Home",
            },
            {
                "id": "structured-agent-session-sid-work-err-99998888",
                "entityId": "sid-work-err-99998888",
                "contentType": "agent-session",
                "label": "SECRET_TAB_TITLE_ERR",
            },
            {
                "id": "structured-agent-session-sid-closed-55556666",
                "entityId": "sid-closed-55556666",
                "contentType": "agent-session",
                "label": "Closed Heavy Tab",
                "closed": True,
            },
        ]
        unified_tabs_repo = [
            {
                "id": "structured-agent-session-sid-work-warn-11112222",
                "entityId": "sid-work-warn-11112222",
                "contentType": "agent-session",
                "label": "SECRET_TAB_TITLE_WARN",
            }
        ]

        p_conn = sqlite3.connect(prof / "profile-state.db")
        p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        p_conn.execute(
            "CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)"
        )
        p_conn.execute("INSERT INTO profile_state_documents VALUES ('bots', ?)", (json.dumps(bots),))
        p_conn.execute(
            "INSERT INTO profile_state_documents VALUES ('folderWorkspaces', ?)",
            (json.dumps([{"id": "ws-bot-coord-uuid", "name": "CoordBot"}]),),
        )
        p_conn.execute(
            "INSERT INTO profile_state_document_parts VALUES (?, ?, ?)",
            ("workspaceSession", json.dumps(["unifiedTabs", "folder:ws-bot-coord-uuid"]), json.dumps(unified_tabs_bot)),
        )
        p_conn.execute(
            "INSERT INTO profile_state_document_parts VALUES (?, ?, ?)",
            (
                "workspaceSession",
                json.dumps(["unifiedTabs", "repo-111::/tmp/demo-app"]),
                json.dumps(unified_tabs_repo),
            ),
        )
        p_conn.commit()
        p_conn.close()

        idle_ms = now_ms - 25 * 60_000
        active_ms = now_ms - 2 * 60_000
        records = {
            "sid-home-coord-0001": {
                "provider": "antigravity",
                "options": {"model": "gemini-pro-orchestrator-neon", "effort": "medium"},
                "updatedAt": idle_ms,
                "lastTurn": {"state": "settled", "at": idle_ms, "outcome": "success"},
            },
            "sid-work-err-99998888": {
                "provider": "antigravity",
                "options": {"agent": "antigravity", "model": "gemini-pro-orchestrator", "effort": "high"},
                "location": {"workspaceId": "folder:ws-bot-coord-uuid"},
                "updatedAt": idle_ms,
                "lastTurn": {"state": "settled", "at": idle_ms, "outcome": "success"},
                "providerHandleChain": [
                    {
                        "handle": {
                            "agent": "antigravity",
                            "nativeId": "agy-conv-err-uuid",
                        }
                    }
                ],
            },
            "sid-work-warn-11112222": {
                "provider": "antigravity",
                "options": {"model": "gemini-4-neon"},
                "location": {"workspaceId": "repo-111::/tmp/demo-app"},
                "updatedAt": active_ms,
                "lastTurn": {"state": "open", "at": active_ms, "outcome": None},
                "providerConversationTitle": {"providerSessionId": "agy-conv-warn-uuid"},
            },
            "sid-closed-55556666": {
                "provider": "antigravity",
                "updatedAt": idle_ms,
                "lastTurn": {"state": "settled", "at": idle_ms},
                "providerHandleChain": [{"handle": {"nativeId": "agy-conv-closed-uuid"}}],
            },
        }

        s_conn = sqlite3.connect(root / "agent-session-domain.db")
        s_conn.execute(
            "CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB, live_work INTEGER DEFAULT 0)"
        )
        s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
        s_conn.execute("CREATE TABLE journal_chat_state (session_id TEXT PRIMARY KEY, last_activity_at INTEGER)")
        for sid, rec in records.items():
            s_conn.execute("INSERT INTO agent_session_records VALUES (?, ?)", (sid, json.dumps(rec)))
            s_conn.execute("INSERT INTO journal_chat_state VALUES (?, ?)", (sid, rec["updatedAt"]))
        # Tiny Orca journal payloads (5 KB) vs huge backend agy DBs on disk
        s_conn.execute("INSERT INTO journal_items VALUES (?, ?, ?, 0)", ("sid-home-coord-0001", "x" * 4096, b""))
        s_conn.execute(
            "INSERT INTO journal_items VALUES (?, ?, ?, 0)",
            ("sid-work-err-99998888", "SECRET_PROSE_ERR " + ("y" * 4096), b""),
        )
        s_conn.execute(
            "INSERT INTO journal_items VALUES (?, ?, ?, 1)",
            ("sid-work-warn-11112222", "SECRET_PROSE_WARN " + ("z" * 4096), b""),
        )
        s_conn.execute(
            "INSERT INTO journal_items VALUES (?, ?, ?, 0)",
            ("sid-closed-55556666", "w" * 4096, b""),
        )
        s_conn.commit()
        s_conn.close()

        agy_dir = root / "agy-sessions" / "accthash01" / "conversations"
        _create_sparse_db(agy_dir / "agy-conv-err-uuid.db", err_db_mb)
        _create_sparse_db(agy_dir / "agy-conv-warn-uuid.db", warn_db_mb)
        _create_sparse_db(agy_dir / "agy-conv-closed-uuid.db", 200.0)
        return _make_paths(root)

    def test_detects_backend_db_thresholds_keeps_stable_ids_and_bot_idle_fields(self) -> None:
        now_ms = 2_000_000_000_000
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = self._build_fixture(root, now_ms=now_ms, warn_db_mb=52.0, err_db_mb=120.0)
            with mock.patch.dict(os.environ, {"ORCA_DOCTOR_NOW_MS": str(now_ms)}):
                dim, findings, vitals = cli._check_home_chat_bloat(paths, lang="zh")

            self.assertEqual(dim["status"], "error")
            by_id = {f["id"]: f for f in findings}
            self.assertIn("work-tab-bloat-" + cli.hashlib.sha256(b"sid-work-err-99998888").hexdigest(), by_id)
            work_findings = [f for f in findings if str(f["id"]).startswith("work-tab-bloat-")]
            self.assertEqual(len(work_findings), 2)
            # No closed tab alert
            self.assertFalse(any("sid-clos" in str(f["id"]) for f in findings))

            err_f = next(f for f in work_findings if f["severity"] == "error")
            warn_f = next(f for f in work_findings if f["severity"] == "warning")
            self.assertEqual(err_f["fixAction"], "open_clean_tab:sid-work-err-99998888")
            self.assertTrue(err_f["fixable"])
            self.assertEqual(err_f["copyCommands"][0]["id"], "copy-handoff-md")
            self.assertIn("HANDOFF.md", err_f["copyCommands"][0]["text"])
            self.assertEqual(err_f["metric"]["limitKb"], cli.WORK_TAB_ERR_KB)
            self.assertEqual(warn_f["metric"]["limitKb"], cli.WORK_TAB_WARN_KB)

            # Assert no dynamic MB numbers inside finding.id across size changes
            err_id_1 = err_f["id"]
            warn_id_1 = warn_f["id"]
            self.assertEqual(err_id_1, "work-tab-bloat-" + cli.hashlib.sha256(b"sid-work-err-99998888").hexdigest())
            self.assertEqual(warn_id_1, "work-tab-bloat-" + cli.hashlib.sha256(b"sid-work-warn-11112222").hexdigest())

            agy_dir = root / "agy-sessions" / "accthash01" / "conversations"
            _create_sparse_db(agy_dir / "agy-conv-err-uuid.db", 155.0)
            _create_sparse_db(agy_dir / "agy-conv-warn-uuid.db", 68.0)
            with mock.patch.dict(os.environ, {"ORCA_DOCTOR_NOW_MS": str(now_ms)}):
                _, findings2, _ = cli._check_home_chat_bloat(paths, lang="zh")
            work_findings2 = [f for f in findings2 if str(f["id"]).startswith("work-tab-bloat-")]
            self.assertEqual(
                next(f for f in work_findings2 if f["severity"] == "error")["id"],
                err_id_1,
            )
            self.assertEqual(
                next(f for f in work_findings2 if f["severity"] == "warning")["id"],
                warn_id_1,
            )

            # Assert botChats includes single-source activity fields
            bot = vitals["botChats"][0]
            self.assertEqual(bot["folder"], "coord")
            self.assertEqual(bot["homeSessionId"], "sid-home-coord-0001")
            self.assertEqual(bot["idleMinutes"], 25.0)
            self.assertEqual(bot["liveWork"], 0)
            self.assertEqual(bot["lastState"], "settled")
            self.assertTrue(bot["isIdle"])
            self.assertEqual(bot["copyCommand"], "orca bot new-chat --bot coord")

            # Assert no message text or tab title leakage
            serialized = json.dumps({"dim": dim, "findings": findings, "vitals": vitals}, ensure_ascii=False)
            self.assertNotIn("SECRET_PROSE_", serialized)
            self.assertNotIn("SECRET_TAB_TITLE_", serialized)

    def test_exact_threshold_wal_and_stable_id_when_peer_disappears(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = self._build_fixture(root, now_ms=2_000_000_000_000)
            conv = root / "agy-sessions" / "accthash01" / "conversations"
            db = conv / "agy-conv-err-uuid.db"
            wal = db.with_name(db.name + "-wal")
            _create_sparse_db(db, 1)
            with wal.open("wb") as fh:
                fh.truncate(39 * 1024 * 1024 - 1)
            _, below, _ = cli._check_home_chat_bloat(paths)
            err_action = "open_clean_tab:sid-work-err-99998888"
            self.assertFalse(any(f.get("fixAction") == err_action for f in below))
            _create_sparse_db(wal, 39)
            _, threshold, _ = cli._check_home_chat_bloat(paths)
            self.assertEqual(next(f["severity"] for f in threshold if f.get("fixAction") == err_action), "warning")
            _create_sparse_db(wal, 79)
            _, red, _ = cli._check_home_chat_bloat(paths)
            self.assertEqual(next(f["severity"] for f in red if f.get("fixAction") == err_action), "error")
            warn_action = "open_clean_tab:sid-work-warn-11112222"
            first = next(f["id"] for f in red if f.get("fixAction") == warn_action)
            wal.unlink()
            _, after, _ = cli._check_home_chat_bloat(paths)
            self.assertEqual(next(f["id"] for f in after if f.get("fixAction") == warn_action), first)

    def test_journal_counts_utf8_bytes(self) -> None:
        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT)")
            payload = "合成数据"
            conn.execute("INSERT INTO journal_items VALUES (?, ?)", ("test-session", payload))
            sizes = cli._session_journal_sizes(conn, "test-session", {"session_id", "payload_json"})
            self.assertEqual(sizes["totalBytes"], len(payload.encode("utf-8")))

    def test_backend_scan_reports_missing_link_and_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = _make_paths(root)
            self.assertEqual(cli._index_agy_conversation_db_bytes(paths, {"demo"}), ({}, False))
            conv = root / "agy-sessions" / "account" / "conversations"
            conv.mkdir(parents=True)
            (conv / "demo.db").symlink_to(root / "missing-fixture")
            self.assertEqual(cli._index_agy_conversation_db_bytes(paths, {"demo"}), ({}, False))
            with mock.patch.object(cli.time, "monotonic", side_effect=[0, 2]):
                self.assertEqual(cli._index_agy_conversation_db_bytes(paths, {"demo"}), ({}, False))

    def test_closed_tab_with_valid_launch_record_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = self._build_fixture(root, now_ms=2_000_000_000_000)
            with sqlite3.connect(root / "agent-session-domain.db") as conn:
                conn.execute(
                    "UPDATE agent_session_records SET record_json = ? WHERE session_id = ?",
                    (json.dumps({"provider": "antigravity", "location": {"workspaceId": "closed-ws"}}),
                     "sid-closed-55556666"),
                )
            with mock.patch.object(cli, "_run_orca_json") as run:
                self.assertFalse(cli.run_fix(paths, "open_clean_tab:sid-closed-55556666")["ok"])
                run.assert_not_called()

    def test_open_clean_tab_launches_matching_tab_without_prompt_and_fails_closed(self) -> None:
        now_ms = 2_000_000_000_000
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td), now_ms=now_ms)
            bad = cli.run_fix(paths, "open_clean_tab:../../bad", lang="en")
            self.assertFalse(bad["ok"])
            missing = cli.run_fix(paths, "open_clean_tab:nonexistent-sid-1234", lang="en")
            self.assertFalse(missing["ok"])

            with mock.patch.object(cli, "_run_orca_json", return_value=(True, {"tabId": "t1"}, "")) as mock_run:
                res = cli.run_fix(paths, "open_clean_tab:sid-work-err-99998888", lang="en")

            self.assertTrue(res["ok"])
            called_args = mock_run.call_args.args[1]
            self.assertNotIn("--prompt", called_args)
            self.assertEqual(
                called_args,
                [
                    "agent",
                    "launch",
                    "--agent",
                    "antigravity",
                    "--worktree",
                    "folder:ws-bot-coord-uuid",
                    "--model",
                    "gemini-pro-orchestrator",
                    "--effort",
                    "high",
                    "--surface",
                    "chat",
                    "--focus",
                    "--json",
                ],
            )

    def test_handoff_prompt_matches_worker_template_and_has_no_private_identifiers(self) -> None:
        now_ms = 2_000_000_000_000
        worker_src = (Path(__file__).resolve().parent.parent / "src" / "worker.ts").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td), now_ms=now_ms)
            for lang in ("zh", "en"):
                with mock.patch.dict(os.environ, {"ORCA_DOCTOR_NOW_MS": str(now_ms)}):
                    _, findings, _ = cli._check_home_chat_bloat(paths, lang=lang)
                err_f = next(f for f in findings if str(f["id"]).startswith("work-tab-bloat-") and f["severity"] == "error")
                prompt = err_f["copyCommands"][0]["text"]
                self.assertIn(prompt, worker_src)
                self.assertNotRegex(prompt, r"(?i)(?:/Users/|/home/|orca_session_id:|task_[0-9a-f]{12})")


if __name__ == "__main__":
    unittest.main(verbosity=2)
