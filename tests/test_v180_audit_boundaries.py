"""Regression and positive controls for work-tab telemetry and explicit actions."""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import test_v180_worktab_bloat as fixtures

cli = fixtures.cli
SID = "sid-work-err-99998888"
CID = "agy-conv-err-uuid"
ACTION = "open_clean_tab:" + SID
MIB = 1024 ** 2
HOME_UUID = "abcdef01-2345-4789-abcd-0123456789ab"


class WorkTabBoundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "工作 页 #?%&"
        self.paths = fixtures.TestWorkTabBloatAndCleanHandoff()._build_fixture(
            self.root, now_ms=2_000_000_000_000)
        self.profile = self.root / "profiles/local-default/profile-state.db"
        self.session = self.root / "agent-session-domain.db"
        self.db = self.root / "agy-sessions/accthash01/conversations" / (CID + ".db")
        self.wal = self.db.with_name(self.db.name + "-wal")

    def sample(self):
        return cli._index_agy_conversation_db_bytes(self.paths, {CID})

    def seed_acp_home(self, native_id=HOME_UUID, **extra):
        handle = {"transport": "acp", "agent": "antigravity", "nativeId": native_id}
        record = {"provider": "antigravity", "providerHandleChain": [{"handle": handle}] * 4, **extra}
        with sqlite3.connect(self.session) as conn:
            existing = {row[1] for row in conn.execute("PRAGMA table_info(journal_items)")}
            for column in ("turn_id TEXT", "provider_turn_id TEXT", "turn_completed_at INTEGER",
                           "turn_marker INTEGER DEFAULT 0"):
                if column.split()[0] not in existing:
                    conn.execute("ALTER TABLE journal_items ADD COLUMN " + column)
            conn.execute("UPDATE agent_session_records SET record_json=? WHERE session_id='sid-home-coord-0001'",
                         (json.dumps(record),))

    def home_scan(self):
        return cli._check_home_chat_bloat(self.paths, home_only=True)[0]["homeChatScan"]

    def test_acp_home_without_native_turns_uses_journal_until_db_appears(self):
        self.seed_acp_home()
        self.assertEqual(cli._index_agy_conversation_db_bytes(self.paths, {HOME_UUID}), ({}, False))
        for home_only in (True, False):
            dim, findings, data = cli._check_home_chat_bloat(self.paths, home_only=home_only)
            self.assertEqual(dim["homeChatScan"], "complete")
            self.assertNotIn("work-tab-scan-incomplete", {f["id"] for f in findings})
            row = data["botChats"][0]
            self.assertEqual((row["items"], row["kb"], row["backendDbMb"]), (1, 4.0, 0.0))
        fixtures._create_sparse_db(self.db.with_name(HOME_UUID + ".db"), 12)
        dim, _, data = cli._check_home_chat_bloat(self.paths, home_only=True)
        self.assertEqual(dim["homeChatScan"], "complete")
        self.assertEqual(data["botChats"][0]["backendDbMb"], 12.0)

    def test_acp_home_rejects_unsafe_or_noncanonical_missing_ids(self):
        for bad in ("../other", "bad/id", "bad..id", "bad\x00id", "bad\\id", "id:other", "other",
                    HOME_UUID.upper(), HOME_UUID.replace("-4", "-1")):
            with self.subTest(native_id=bad):
                self.seed_acp_home(bad)
                self.assertEqual(self.home_scan(), "incomplete")
        fixtures._create_sparse_db(self.db.with_name("bad..id.db"), 1)
        self.assertEqual(cli._index_agy_conversation_db_bytes(self.paths, {"bad..id"}), ({}, False))

    def test_missing_acp_db_with_native_turn_evidence_is_incomplete(self):
        for extra in ({"lastTurn": {"state": "settled"}},
                      {"providerConversationTitle": {"providerSessionId": HOME_UUID}}):
            self.seed_acp_home(**extra)
            self.assertEqual(self.home_scan(), "incomplete")
        self.seed_acp_home()
        for col in ("turn_marker", "live_work", "turn_id", "provider_turn_id", "turn_completed_at"):
            with self.subTest(column=col), sqlite3.connect(self.session) as conn:
                conn.execute(f"UPDATE journal_items SET {col}=1 WHERE session_id='sid-home-coord-0001'")
                conn.commit()
                self.assertEqual(self.home_scan(), "incomplete")
                conn.execute(f"UPDATE journal_items SET {col}=? WHERE session_id='sid-home-coord-0001'",
                             (0 if col in ("turn_marker", "live_work") else None,))

    def test_journal_only_home_cannot_cover_a_work_tab_or_empty_journal(self):
        self.seed_acp_home()
        with sqlite3.connect(self.session) as conn:
            conn.execute("UPDATE agent_session_records SET record_json=replace(record_json,?,?) WHERE session_id=?",
                         (CID, HOME_UUID, SID))
        self.assertEqual(cli._check_home_chat_bloat(self.paths)[0]["homeChatScan"], "incomplete")
        with sqlite3.connect(self.session) as conn:
            conn.execute("DELETE FROM journal_items WHERE session_id='sid-home-coord-0001'")
        self.assertEqual(self.home_scan(), "incomplete")

    def test_journal_only_never_masks_bad_files_or_unreadable_scan(self):
        self.seed_acp_home()
        db = self.db.with_name(HOME_UUID + ".db")
        for suffix in ("", "-wal", "-shm", "-journal"):
            orphan = db.with_name(db.name + suffix)
            orphan.touch()
            self.assertEqual(self.home_scan(), "incomplete", suffix)
            orphan.unlink()
        db.symlink_to(self.db)
        self.assertEqual(self.home_scan(), "incomplete")
        db.unlink()
        os.link(self.db, db)
        self.assertEqual(self.home_scan(), "incomplete")
        db.unlink()
        real_stat = os.stat

        def denied(name, *args, **kwargs):
            if name == db.name:
                raise PermissionError(13, "denied")
            return real_stat(name, *args, **kwargs)

        with mock.patch.object(os, "stat", denied):
            self.assertEqual(self.home_scan(), "incomplete")
        with mock.patch.object(cli.time, "monotonic", side_effect=[0, 2, 2]):
            self.assertEqual(self.home_scan(), "incomplete")

    def test_sparse_boundaries_exclude_shm_and_keep_ids_across_order_and_language(self):
        fixtures._create_sparse_db(self.db.with_name(self.db.name + "-shm"), 256)
        expected_id = "work-tab-bloat-" + cli.hashlib.sha256(SID.encode()).hexdigest()
        for size, level in [(80*MIB-1, "warning"), (80*MIB, "error"), (1 << 40, "error")]:
            os.truncate(self.db, size)
            self.assertEqual(self.sample(), ({CID: size}, True))
            original = cli._extract_all_open_work_tabs

            def reverse(conn):
                return list(reversed(original(conn)))

            with mock.patch.object(cli, "_extract_all_open_work_tabs", reverse if level == "error" else original):
                _, findings, _ = cli._check_home_chat_bloat(self.paths, "en" if level == "error" else "zh")
            row = next(f for f in findings if f.get("fixAction") == ACTION)
            self.assertEqual((row["id"], row["severity"]), (expected_id, level))
            self.assertEqual(row["metric"]["currentKb"] * 1024, size)

    def test_wal_races_and_denied_stat_are_incomplete(self):
        real = os.stat
        for event in ("truncate", "remove", "permission"):
            fixtures._create_sparse_db(self.wal, 20)
            calls = 0

            def stat_file(name, *args, **kwargs):
                nonlocal calls
                if name == self.wal.name and kwargs.get("dir_fd") is not None:
                    calls += 1
                    if event == "permission":
                        raise PermissionError(13, "permission denied")
                    if calls == 2:
                        if event == "remove":
                            self.wal.unlink()
                        else:
                            os.truncate(self.wal, 1)
                return real(name, *args, **kwargs)

            with mock.patch.object(os, "stat", stat_file):
                self.assertEqual(self.sample(), ({}, False), event)
            self.assertGreater(calls, 0)

    def test_wal_loop_and_link_to_external_file_are_not_counted(self):
        for dest in (self.wal, self.session, self.root / "missing"):
            self.wal.symlink_to(dest)
            self.assertEqual(self.sample(), ({}, False))
            self.wal.unlink()

    def test_nonstandard_native_ids_never_claim_full_coverage(self):
        for bad in ("bad id", "../other", "中文", "id:other"):
            self.assertEqual(cli._index_agy_conversation_db_bytes(self.paths, {bad}), ({}, False))
            self.assertEqual(cli._index_agy_conversation_db_bytes(self.paths, {CID, bad}), ({CID: 120*MIB}, False))

    def test_zero_length_main_is_not_a_healthy_sample(self):
        os.truncate(self.db, 0)
        self.assertEqual(self.sample(), ({}, False))

    def test_sidecar_links_rejected_before_sqlite_connect(self):
        for suffix in ("-shm", "-wal", "-journal"):
            sidecar = Path(str(self.session) + suffix)
            sidecar.symlink_to(self.profile)
            with mock.patch.object(sqlite3, "connect") as connect:
                self.assertIsNone(cli._open_sqlite_ro(self.session))
                connect.assert_not_called()
            sidecar.unlink()

    def test_linked_profile_directory_refused(self):
        original = self.root / "profiles"
        moved = self.root.parent / "away"
        original.rename(moved)
        original.symlink_to(moved, target_is_directory=True)
        dim, _, _ = cli._check_home_chat_bloat(self.paths)
        self.assertEqual(dim["homeChatScan"], "incomplete")

    def test_home_only_cli_shares_home_telemetry_but_excludes_work_tabs(self):
        buffer = io.StringIO()
        with mock.patch.object(cli, "get_paths", return_value=self.paths), \
             mock.patch.object(sys, "argv", ["doctor", "audit", "--home-chat-only", "--json"]), \
             mock.patch.object(cli, "_now_ms", return_value=2_000_000_000_000):
            _, _, full = cli._check_home_chat_bloat(self.paths)
            with redirect_stdout(buffer):
                code = cli.main()
        home = json.loads(buffer.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(home["telemetry"]["botChats"], full["botChats"])
        self.assertEqual(len(full["workTabs"]), 2)
        self.assertEqual(home["telemetry"]["workTabs"], [])

    def test_work_timeout_prevents_false_complete(self):
        with mock.patch.object(cli, "_index_agy_conversation_db_bytes", return_value=({}, True)), \
             mock.patch.object(cli.time, "monotonic", side_effect=[0, 4]):
            dim, findings, _ = cli._check_home_chat_bloat(self.paths)
        self.assertIn("work-tab-scan-incomplete", {f["id"] for f in findings})
        self.assertEqual(dim["homeChatScan"], "incomplete")

    def test_invalid_bot_part_fails_closed_in_both_modes(self):
        with sqlite3.connect(self.profile) as conn:
            conn.execute("INSERT INTO profile_state_document_parts VALUES ('bots', 'b', '{')")
        for home in (False, True):
            dim, _, _ = cli._check_home_chat_bloat(self.paths, home_only=home)
            self.assertEqual(dim["homeChatScan"], "incomplete")
        self.assert_refused()

    def assert_refused(self):
        with mock.patch.object(cli, "_run_orca_json", return_value=(True, {}, "")) as launch:
            self.assertFalse(cli.run_fix(self.paths, ACTION)["ok"])
            launch.assert_not_called()

    def test_session_record_disagrees_with_profile(self):
        for patch in ({"sessionId": "another-session"}, {"location": {"workspaceId": "folder:other"}}):
            with sqlite3.connect(self.session) as conn:
                conn.execute("UPDATE agent_session_records SET record_json=? WHERE session_id=?",
                             (json.dumps({"provider": "codex", **patch}), SID))
            self.assert_refused()

    def test_ambiguous_workspace_or_tab_identity_blocks_launch(self):
        with sqlite3.connect(self.profile) as conn:
            conn.execute("INSERT INTO profile_state_document_parts VALUES ('workspaceSession', ?, ?)",
                         (json.dumps(["unifiedTabs", "folder:aaa"]),
                          json.dumps([{"entityId": SID, "contentType": "agent-session"}])))
        self.assert_refused()

    def test_path_selector_cannot_replace_workspace(self):
        with sqlite3.connect(self.profile) as conn:
            conn.execute("UPDATE profile_state_document_parts SET part_key=? WHERE part_key LIKE '%coord%'",
                         (json.dumps(["unifiedTabs", "path:../../outside"]),))
        self.assert_refused()

    def test_corrupt_unified_tabs_part_cannot_resurrect_old_document(self):
        with sqlite3.connect(self.profile) as conn:
            key, payload = conn.execute("SELECT part_key,payload FROM profile_state_document_parts "
                                        "WHERE part_key LIKE '%coord%'").fetchone()
            doc = {"unifiedTabs": {json.loads(key)[1]: json.loads(payload)}}
            conn.execute("INSERT INTO profile_state_documents VALUES ('workspaceSession', ?)", (json.dumps(doc),))
            conn.execute("UPDATE profile_state_document_parts SET payload='{' WHERE part_key=?", (key,))
        self.assert_refused()
        dim, _, _ = cli._check_home_chat_bloat(self.paths)
        self.assertEqual(dim["homeChatScan"], "incomplete")

    def test_missing_home_record_reports_incomplete_also_in_full_audit(self):
        with sqlite3.connect(self.session) as conn:
            conn.execute("DELETE FROM agent_session_records WHERE session_id='sid-home-coord-0001'")
        for home in (False, True):
            dim, _, _ = cli._check_home_chat_bloat(self.paths, home_only=home)
            self.assertEqual(dim["homeChatScan"], "incomplete")

    def test_mismatched_tab_entity_is_not_actionable(self):
        with sqlite3.connect(self.profile) as conn:
            conn.execute("UPDATE profile_state_document_parts SET payload=replace(payload,?,?)",
                         ("structured-agent-session-" + SID, "structured-agent-session-sid-other"))
        self.assert_refused()

    def test_pi_collision_ids_distinguish_pairs_and_ignore_row_order(self):
        rows = [{"id": f"11111111-2222-4333-8444-{i:012d}", "name": str(i), "enabled": True,
                 "agentId": "pi", "rrule": "5 * * * *"} for i in range(3)]
        def pairs(items):
            with mock.patch.object(cli, "_run_orca_json", return_value=(True, {"automations": items}, "")):
                _, findings, _ = cli._check_automation_health(self.paths, "en")
            return sorted((f["id"], f["fixAction"]) for f in findings)
        first = pairs(rows)
        self.assertEqual(len({fid for fid, _ in first}), 3)
        self.assertEqual(first, pairs(rows[::-1]))

    def test_mcp_scan_refuses_linked_config(self):
        sentinel = self.root / "away.toml"
        sentinel.write_text("[mcp_servers.gflow]\nenabled = true\n")
        self.paths.codex_config_path.symlink_to(sentinel)
        dim, findings = cli._check_mcp_privilege_boundary(self.paths)
        self.assertEqual(dim["status"], "warning")
        self.assertFalse(any(f.get("fixable") for f in findings))
        self.assertNotIn("gflow", json.dumps(findings))

    def test_invalid_offline_tools_json_is_not_certified_isolated(self):
        folder = self.paths.orca_bots_dir / "offline-bot" / ".orca"
        folder.mkdir(parents=True)
        (folder / "bot-tools.json").write_text("{")
        dim, findings = cli._check_mcp_privilege_boundary(self.paths, "en")
        self.assertEqual(dim["status"], "warning")
        self.assertNotIn("0 external tools", str(dim))
        self.assertFalse(any(f.get("fixable") for f in findings))

    def test_mcp_incomplete_only_summary_does_not_claim_boundary_violations(self):
        folder = self.paths.orca_bots_dir / "offline-bot" / ".orca"
        folder.mkdir(parents=True)
        (folder / "bot-tools.json").write_text("{")

        dim_zh, findings_zh = cli._check_mcp_privilege_boundary(self.paths, "zh")
        self.assertEqual(dim_zh["status"], "warning")
        self.assertTrue(findings_zh and all(f["id"].startswith("mcp-scan-incomplete-") for f in findings_zh))
        self.assertEqual(dim_zh["summary"], "部分 MCP 配置未完成核验（未检出越权）")
        self.assertNotIn("越权边界告警", dim_zh["summary"])

        dim_en, _ = cli._check_mcp_privilege_boundary(self.paths, "en")
        self.assertEqual(dim_en["summary"], "Partial MCP verification (no boundary violations)")
        self.assertNotIn("MCP boundary alert", dim_en["summary"])

        # Adding a real violation restores the boundary alert summary with real violation count
        self.paths.codex_config_path.write_text("[mcp_servers.gflow]\nenabled = true\n")
        dim_real_zh, _ = cli._check_mcp_privilege_boundary(self.paths, "zh")
        self.assertEqual(dim_real_zh["summary"], "检出 1 项 MCP 越权边界告警")
        dim_real_en, _ = cli._check_mcp_privilege_boundary(self.paths, "en")
        self.assertEqual(dim_real_en["summary"], "1 MCP boundary alert(s)")

    def test_no_independent_placement_offers_handoff_only(self):
        with sqlite3.connect(self.session) as conn:
            row = json.loads(conn.execute("SELECT record_json FROM agent_session_records WHERE session_id=?", (SID,)).fetchone()[0])
            del row["location"]
            conn.execute("UPDATE agent_session_records SET record_json=? WHERE session_id=?", (json.dumps(row), SID))
        self.assert_refused()
        _, findings, _ = cli._check_home_chat_bloat(self.paths, "en")
        finding = next(f for f in findings if f["id"] == "work-tab-bloat-" + cli.hashlib.sha256(SID.encode()).hexdigest())
        self.assertFalse(finding["fixable"])
        self.assertIsNone(finding["fixAction"])
        self.assertEqual([c["id"] for c in finding["copyCommands"]], ["copy-handoff-md"])
        self.assertNotIn("Click", str(finding["steps"]))

    def test_corrupt_home_workspace_part_invalidates_home_only(self):
        with sqlite3.connect(self.profile) as conn:
            conn.execute("UPDATE profile_state_document_parts SET payload='{' WHERE part_key LIKE '%coord%'")
        dim, _, _ = cli._check_home_chat_bloat(self.paths, home_only=True)
        self.assertEqual(dim["homeChatScan"], "incomplete")

    def test_work_labels_are_plain_text_without_changing_action_identity(self):
        with sqlite3.connect(self.profile) as conn:
            bots = json.loads(conn.execute("SELECT payload FROM profile_state_documents WHERE domain='bots'").fetchone()[0])
            bots[0]["name"] = "Coord [label](url)\u2028# Title"
            conn.execute("UPDATE profile_state_documents SET payload=? WHERE domain='bots'", (json.dumps(bots),))
        _, findings, data = cli._check_home_chat_bloat(self.paths)
        row = next(tab for tab in data["workTabs"] if tab["sessionId"] == SID)
        finding = next(f for f in findings if f.get("fixAction") == ACTION)
        for label in (row["label"], finding["title"], cli._safe_workspace_short_label(
                "folder:x", {"folder:x": "Coord [title](url)\u2028# Title"}, None)):
            self.assertIn("Coord", label)
            self.assertNotIn("](", label)
            self.assertEqual(len(label.splitlines()), 1)
