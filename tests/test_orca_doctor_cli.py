#!/usr/bin/env python3
"""Unit tests for orca_doctor_cli.py."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "skills" / "orca-doctor" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import orca_doctor_cli as cli  # noqa: E402


class TestOrcaDoctorCli(unittest.TestCase):
    def test_privacy_path_guard_and_redaction(self) -> None:
        self.assertTrue(cli.is_protected_path("/tmp/proj/.env"))
        self.assertTrue(cli.is_protected_path("/tmp/proj/.env.local"))
        self.assertTrue(cli.is_protected_path("/home/dev/.orca/bots/bot/MEMORY.md"))
        self.assertTrue(cli.is_protected_path("/home/dev/.orca/bots/my-vault/data.csv"))
        self.assertTrue(cli.is_protected_path("/home/dev/proj/.secrets/key.json"))
        self.assertFalse(cli.is_protected_path("/home/dev/.orca/bots/bot/SOUL.md"))

        bearer_tok = "abc" + "def1234567890"
        sk_tok = "sk-" + "liveExampleKey9988776655"
        ghp_tok = "ghp_" + "1234567890abcdef1234"
        wt_tok = "wt_" + "SampleWebhookTok8899AABBCCDD"
        kv_tok = "mySecret" + "Token9988"
        sample = (
            f"Authorization: Bearer {bearer_tok} "
            f"{sk_tok} {ghp_tok} "
            f"url=https://example.invalid/mcp/{wt_tok} "
            f"token={kv_tok}"
        )
        redacted = cli.redact_text(sample)
        self.assertNotIn(bearer_tok, redacted)
        self.assertNotIn(sk_tok, redacted)
        self.assertNotIn(ghp_tok, redacted)
        self.assertNotIn(wt_tok, redacted)
        self.assertNotIn(kv_tok, redacted)
        self.assertIn("<REDACTED>", redacted)

    def test_decompress_output_blob_zstd_and_redaction(self) -> None:
        secret_tok = "sk-" + "exampleToken1234567890abcd"
        raw_text = f"stdout ok {secret_tok} end"
        zstd_bin = shutil.which("zstd")
        if zstd_bin:
            p = subprocess.run([zstd_bin, "-c"], input=raw_text.encode("utf-8"), capture_output=True, check=True)
            framed = b"\x01" + p.stdout
            out = cli.decompress_output_blob(framed, max_chars=200)
            self.assertIn("stdout ok", out)
            self.assertIn("<REDACTED>", out)
            self.assertNotIn(secret_tok, out)
        plain = cli.decompress_output_blob(raw_text.encode("utf-8"), max_chars=200)
        self.assertIn("<REDACTED>", plain)
        self.assertNotIn(secret_tok, plain)

    def test_duplicate_triggers_and_cron_and_stuck_runs(self) -> None:
        dups = cli.find_duplicate_triggers(
            [
                {"source": "github", "event": "pr_opened", "in": ["repo:1"]},
                {"source": "github", "event": "pr_opened", "in": ["repo:1"], "fromOwner": True},
            ]
        )
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["event"], "pr_opened")

        no_dups = cli.find_duplicate_triggers(
            [
                {"source": "github", "event": "pr_opened", "in": ["repo:1"]},
                {"source": "github", "event": "pr_merged", "in": ["repo:1"]},
            ]
        )
        self.assertEqual(no_dups, [])

        self.assertEqual(cli._parse_cron_minutes("5,35 * * * *"), {5, 35})
        self.assertEqual(cli._parse_cron_minutes("*/15 * * * *"), {0, 15, 30, 45})
        self.assertEqual(
            cli._parse_cron_schedule("10 * * * *"),
            {"minutes": [10], "hourly": True, "hourSpec": "*"},
        )
        self.assertEqual(
            cli._parse_cron_schedule("5,35 */2 * * *"),
            {"minutes": [5, 35], "hourly": True, "hourSpec": "*/2"},
        )
        self.assertEqual(
            cli._parse_cron_schedule("0 10 * * *"),
            {"minutes": [0], "hourly": False, "hourSpec": "10"},
        )
        self.assertIsNone(cli._parse_cron_schedule("invalid cron"))

        now_ms = int(time.time() * 1000)
        stuck = cli.find_stuck_automation_runs(
            [
                {"id": "run_new", "runNumber": 4, "status": "completed", "startedAt": now_ms - 60_000},
                {"id": "run_old_dispatched", "runNumber": 3, "status": "dispatched", "startedAt": now_ms - 10_000},
                {"id": "run_fresh", "runNumber": 5, "status": "dispatched", "startedAt": now_ms - 120_000},
            ],
            now_ms,
        )
        self.assertEqual([r["id"] for r in stuck], ["run_old_dispatched"])

    def test_codex_toml_parse_and_atomic_tighten(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.toml"
            cfg.write_text(
                '[mcp_servers.docs-mcp]\ncommand = "uv"\n\n'
                '[mcp_servers.x-chrome]\ncommand = "chrome"\n\n'
                '[mcp_servers.x-chrome.env]\nFOO = "BAR"\n\n'
                '[mcp_servers.gflow]\nenabled = true\ncommand = "gflow"\n',
                encoding="utf-8",
            )
            os.chmod(cfg, 0o600)
            parsed = cli.parse_codex_mcp_sections(cfg.read_text(encoding="utf-8"))
            self.assertEqual(set(parsed.keys()), {"docs-mcp", "x-chrome", "gflow"})
            self.assertIsNone(parsed["x-chrome"]["enabled"])
            self.assertIs(parsed["gflow"]["enabled"], True)

            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=Path(td),
                orca_bots_dir=Path(td),
                codex_config_path=cfg,
                cleannest_metrics_db=Path(td) / "missing.sqlite3",
            )
            prev_skip = os.environ.get("ORCA_DOCTOR_SKIP_CODEX_VERIFY")
            os.environ["ORCA_DOCTOR_SKIP_CODEX_VERIFY"] = "1"
            try:
                res1 = cli.run_fix(paths, "tighten_codex_global_mcp:x-chrome")
                res2 = cli.run_fix(paths, "tighten_codex_global_mcp:gflow")
            finally:
                if prev_skip is None:
                    os.environ.pop("ORCA_DOCTOR_SKIP_CODEX_VERIFY", None)
                else:
                    os.environ["ORCA_DOCTOR_SKIP_CODEX_VERIFY"] = prev_skip

            self.assertTrue(res1["ok"])
            self.assertTrue(res2["ok"])
            updated = cli.parse_codex_mcp_sections(cfg.read_text(encoding="utf-8"))
            self.assertIs(updated["x-chrome"]["enabled"], False)
            self.assertIs(updated["gflow"]["enabled"], False)
            # 确保未误伤 .env 子节和 docs-mcp
            self.assertIn('[mcp_servers.x-chrome.env]\nFOO = "BAR"', cfg.read_text(encoding="utf-8"))
            self.assertIsNone(updated["docs-mcp"]["enabled"])

    def test_fix_allowlist_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=Path(td),
                orca_bots_dir=Path(td),
                codex_config_path=Path(td) / "missing.toml",
                cleannest_metrics_db=Path(td) / "missing.sqlite3",
            )
            bad1 = cli.run_fix(paths, "rm_rf:/")
            self.assertFalse(bad1["ok"])
            bad2 = cli.run_fix(paths, "disable_faulty_plugin:local.other")
            self.assertFalse(bad2["ok"])
            bad3 = cli.run_fix(paths, "disable_faulty_plugin:local.doctor")
            self.assertFalse(bad3["ok"])
            bad4 = cli.run_fix(paths, "stop_external_worker:bad_id:term_123")
            self.assertFalse(bad4["ok"])
            bad5 = cli.run_fix(paths, "append_soul_no_reply_rule:../escape")
            self.assertFalse(bad5["ok"])
            bad6 = cli.run_fix(paths, "append_soul_no_reply_rule:bad/name")
            self.assertFalse(bad6["ok"])

    def test_en_audit_and_posix_fallback_without_cleannest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "logs").mkdir()
            (root / "bots").mkdir()
            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            snap = cli.run_audit(paths, lang="en")
            self.assertEqual(snap["language"], "en")
            self.assertEqual(len(snap["dimensions"]), 7)
            self.assertFalse(snap["vitals"]["mac"]["cleannestInstalled"])
            self.assertIsInstance(snap["vitals"]["mac"]["diskFreeGb"], float)
            dim_map = {d["id"]: d for d in snap["dimensions"]}
            self.assertIn("mac_vitals_and_orphans", dim_map)
            self.assertEqual(dim_map["mac_vitals_and_orphans"]["status"], "ok")
            self.assertIn("Install CleanNest", dim_map["mac_vitals_and_orphans"]["summary"])

    def test_collect_fleet_and_busiest_workspaces(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=Path(td),
                orca_bots_dir=Path(td),
                codex_config_path=Path(td) / "missing.toml",
                cleannest_metrics_db=Path(td) / "missing.sqlite3",
            )
            local_diag = {
                "app": {
                    "main": {"memory": 400 * 1024 * 1024},
                    "renderer": {"memory": 2400 * 1024 * 1024},
                    "other": {"memory": 300 * 1024 * 1024},
                    "memory": 3100 * 1024 * 1024,
                    "cpu": 18.5,
                },
                "host": {
                    "totalMemory": 32 * (1024**3),
                    "usedMemory": 16 * (1024**3),
                    "memoryUsagePercent": 50.0,
                    "cpuCoreCount": 8,
                    "loadAverage1m": 2.4,
                },
                "worktrees": [
                    {
                        "worktreeId": "wt-small",
                        "worktreeName": "docs-site",
                        "repoName": "web",
                        "cpu": 2.0,
                        "memory": 180 * 1024 * 1024,
                        "sessions": [{"pid": 100}],
                        "chats": [],
                    },
                    {
                        "worktreeId": "wt-heavy",
                        "worktreeName": "core-api",
                        "repoName": "backend",
                        "cpu": 64.0,
                        "memory": 1200 * 1024 * 1024,
                        "sessions": [],
                        "chats": [{"agent": "codex", "name": "TOP_SECRET_CHAT_TITLE_DO_NOT_EXPORT", "memory": 900 * 1024 * 1024}],
                    },
                ],
            }
            envs_payload = {
                "environments": [
                    {"id": "env-self", "name": "Self Echo", "runtimeId": "rt-local"},
                    {"id": "env-rem-1", "name": "Build Box", "runtimeId": "rt-build"},
                    {"id": "env-rem-dup", "name": "Build Box Dup", "runtimeId": "rt-build"},
                    {"id": "env-rem-off", "name": "Idle Node", "runtimeId": "rt-off"},
                ]
            }
            remote_diag = {
                "app": {"memory": 500 * 1024 * 1024, "cpu": 4.0},
                "host": {
                    "totalMemory": 16 * (1024**3),
                    "usedMemory": 14.8 * (1024**3),
                    "memoryUsagePercent": 92.5,
                    "cpuCoreCount": 4,
                    "loadAverage1m": 2.0,
                },
                "worktrees": [{"worktreeId": "w1", "memory": 100 * 1024 * 1024, "sessions": [{}], "chats": []}],
            }

            def fake_env(_paths: cli.DoctorPaths, args: list[str], timeout: int = 10):
                if args == ["diagnostics", "memory", "--json"]:
                    return True, local_diag, "rt-local", ""
                if args == ["environment", "list", "--json"]:
                    return True, envs_payload, "rt-local", ""
                if args[:2] == ["--environment", "env-rem-1"]:
                    return True, remote_diag, "rt-build", ""
                if args[:2] == ["--environment", "env-rem-off"]:
                    return False, None, None, "connection refused"
                raise AssertionError(f"Unexpected call: {args}")

            with mock.patch.object(cli, "_run_orca_envelope", side_effect=fake_env):
                app_info, ws, fleet, findings = cli._collect_orca_runtime_and_fleet(paths, lang="en", include_fleet=True)

            self.assertAlmostEqual(app_info["rendererMb"], 2400.0, places=1)
            self.assertEqual([w["worktreeName"] for w in ws], ["core-api", "docs-site"])
            self.assertEqual(ws[0]["topAgent"], "codex")
            self.assertNotIn("TOP_SECRET_CHAT_TITLE_DO_NOT_EXPORT", json.dumps(ws))

            node_ids = [n["id"] for n in fleet]
            # Self-loop and duplicate runtimeId must be excluded
            self.assertEqual(node_ids, ["local", "env-rem-1", "env-rem-off"])
            self.assertEqual(fleet[1]["status"], "strained")
            self.assertEqual(fleet[2]["status"], "offline")
            finding_ids = {f["id"] for f in findings}
            self.assertIn("orca-renderer-bloat", finding_ids)
            self.assertIn("fleet-strained-env-rem-", finding_ids)

            with mock.patch.object(cli, "_run_orca_envelope", side_effect=fake_env):
                _, _, fleet_local_only, _ = cli._collect_orca_runtime_and_fleet(paths, lang="en", include_fleet=False)
            self.assertEqual([n["id"] for n in fleet_local_only], ["local"])

    def test_optimizer_telemetry_and_setting_checks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prof_dir = root / "profiles" / "local-default"
            prof_dir.mkdir(parents=True)
            logs_dir = root / "logs"
            logs_dir.mkdir()
            (root / "ai-vault").mkdir()
            (logs_dir / "main.trace.ndjson").write_bytes(b"live-trace\n")
            (logs_dir / "main.trace.ndjson.1").write_bytes(b"x" * (2 * 1024 * 1024))
            (root / "agent-session-domain.db").write_bytes(b"db" * 1024)
            (root / "ai-vault" / "session-search.sqlite").write_bytes(b"v" * 2048)

            db_path = prof_dir / "profile-state.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
            settings_payload = {
                "windowMaterial": "blur",
                "windowBackgroundBlur": True,
                "reduceVisualEffects": False,
                "aiVaultSearch": {"enabled": True, "historyDays": None},
                "nativeChatIdleStopMinutes": 30,
                "experimentalAgentHibernation": False,
                "agentHibernationIdleMs": 1800000,
                "showGitIgnoredFiles": True,
                "prAutoRefresh": "default",
            }
            ws_payload = {
                "unifiedTabs": {
                    "repo-1::/tmp/ws-alpha": [
                        {"id": f"t{i}", "contentType": "agent-session"} for i in range(18)
                    ],
                    "repo-2::/tmp/ws-beta": [
                        {"id": f"x{i}", "contentType": "terminal"} for i in range(4)
                    ],
                }
            }
            conn.execute(
                "INSERT INTO profile_state_documents (domain, payload) VALUES (?, ?)",
                ("settings", json.dumps(settings_payload)),
            )
            conn.execute(
                "INSERT INTO profile_state_documents (domain, payload) VALUES (?, ?)",
                ("workspaceSession", json.dumps(ws_payload)),
            )
            conn.commit()
            conn.close()

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            snap = cli.run_audit(paths, lang="zh", include_fleet=False)
            self.assertEqual(len(snap["dimensions"]), 7)
            opt = snap["telemetry"]["optimizer"]
            self.assertGreaterEqual(opt["score"], 0)
            self.assertLessEqual(opt["score"], 100)
            self.assertEqual(opt["metrics"]["totalTabs"], 22)
            self.assertEqual(opt["metrics"]["agentTabs"], 18)
            self.assertEqual(opt["metrics"]["busiestTabWorkspace"], "ws-alpha")
            self.assertEqual(opt["metrics"]["busiestTabCount"], 18)
            self.assertEqual(opt["warnSettingsCount"], 6)
            checks = {c["id"]: c for c in opt["settingChecks"]}
            self.assertEqual(len(checks), 6)
            self.assertEqual(checks["visual_blur"]["status"], "warn")
            self.assertEqual(checks["tab_bloat"]["status"], "warn")
            action_ids = {a["id"] for a in opt["autoActions"]}
            self.assertIn("trim_rotated_logs", action_ids)

    def test_trim_rotated_logs_moves_to_trash_and_keeps_active_and_latest_two(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            logs_dir = root / "logs"
            prof_dir = root / "profiles" / "local-default"
            trash_dir = root / "mock-trash"
            logs_dir.mkdir(parents=True)
            prof_dir.mkdir(parents=True)

            active_trace = logs_dir / "main.trace.ndjson"
            active_daemon = logs_dir / "daemon.log"
            rot1 = logs_dir / "main.trace.ndjson.1"
            rot2 = logs_dir / "daemon.log.old"
            active_trace.write_text("active", encoding="utf-8")
            active_daemon.write_text("daemon", encoding="utf-8")
            rot1.write_bytes(b"a" * 600_000)
            rot2.write_bytes(b"b" * 500_000)

            backups = []
            for idx in range(5):
                b = prof_dir / f"profile-state.db.backup.{1000 + idx}.db"
                b.write_text(f"bak-{idx}", encoding="utf-8")
                os.utime(b, (1000 + idx * 100, 1000 + idx * 100))
                backups.append(b)

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            prev_trash = os.environ.get("ORCA_DOCTOR_TRASH_DIR")
            os.environ["ORCA_DOCTOR_TRASH_DIR"] = str(trash_dir)
            try:
                res = cli.run_fix(paths, "trim_rotated_logs:auto", lang="zh")
            finally:
                if prev_trash is None:
                    os.environ.pop("ORCA_DOCTOR_TRASH_DIR", None)
                else:
                    os.environ["ORCA_DOCTOR_TRASH_DIR"] = prev_trash

            self.assertTrue(res["ok"])
            self.assertEqual(res["movedCount"], 5)  # 2 rotated logs + 3 oldest backups
            self.assertGreater(res["reclaimedMb"], 1.0)
            self.assertTrue(active_trace.is_file())
            self.assertTrue(active_daemon.is_file())
            self.assertFalse(rot1.exists())
            self.assertFalse(rot2.exists())
            # Latest 2 backups retained; oldest 3 moved to Trash
            self.assertTrue(backups[3].is_file())
            self.assertTrue(backups[4].is_file())
            for old_b in backups[:3]:
                self.assertFalse(old_b.exists())
                self.assertTrue((trash_dir / old_b.name).is_file())
            self.assertTrue((trash_dir / rot1.name).is_file())
            self.assertTrue((trash_dir / rot2.name).is_file())

    def test_hide_stale_repos_filters_dirty_and_recent_repos(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stale_clean = root / "stale-clean"
            stale_dirty = root / "stale-dirty"
            fresh_clean = root / "fresh-clean"

            old_date = "2020-01-01T00:00:00Z"
            for repo_dir, commit_date in [
                (stale_clean, old_date),
                (stale_dirty, old_date),
                (fresh_clean, "2099-01-01T00:00:00Z"),
            ]:
                repo_dir.mkdir()
                subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)
                subprocess.run(
                    ["git", "-C", str(repo_dir), "config", "user.email", "test@example.com"],
                    check=True,
                    capture_output=True,
                )
                subprocess.run(
                    ["git", "-C", str(repo_dir), "config", "user.name", "Test User"],
                    check=True,
                    capture_output=True,
                )
                (repo_dir / "README.md").write_text("hi\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo_dir), "add", "README.md"], check=True, capture_output=True)
                env = {
                    **os.environ,
                    "GIT_AUTHOR_DATE": commit_date,
                    "GIT_COMMITTER_DATE": commit_date,
                }
                subprocess.run(
                    ["git", "-C", str(repo_dir), "commit", "-m", "init"],
                    check=True,
                    capture_output=True,
                    env=env,
                )

            (stale_dirty / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")

            hide_calls: list[list[str]] = []

            def fake_orca(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                if args[:3] == ["worktree", "ps", "--since"]:
                    return True, {"worktrees": []}, ""
                if args[:2] == ["repo", "list"]:
                    return (
                        True,
                        {
                            "repos": [
                                {"id": "id-stale-clean", "displayName": "stale-clean", "path": str(stale_clean), "kind": "git"},
                                {"id": "id-stale-dirty", "displayName": "stale-dirty", "path": str(stale_dirty), "kind": "git"},
                                {"id": "id-fresh-clean", "displayName": "fresh-clean", "path": str(fresh_clean), "kind": "git"},
                            ]
                        },
                        "",
                    )
                if args[:2] == ["repo", "hide"]:
                    hide_calls.append(args)
                    return True, {"ok": True}, ""
                return False, None, "unexpected"

            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root / "sup",
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            with mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca):
                res = cli.run_fix(paths, "hide_stale_repos:auto", lang="en")

            self.assertTrue(res["ok"])
            self.assertEqual([r["id"] for r in res["hiddenRepos"]], ["id-stale-clean"])
            self.assertEqual(len(hide_calls), 1)
            self.assertIn("id:id-stale-clean", hide_calls[0])

    def test_optimize_all_safe_aggregates_and_rejects_invalid_target(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            logs_dir = root / "logs"
            trash_dir = root / "trash"
            logs_dir.mkdir()
            (logs_dir / "main.trace.ndjson.1").write_bytes(b"x" * (1024 * 1024))

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            bad = cli.run_fix(paths, "optimize_all:bad_scope", lang="en")
            self.assertFalse(bad["ok"])

            bad_step = cli.run_fix(paths, "trim_rotated_logs:not_auto", lang="en")
            self.assertFalse(bad_step["ok"])

            prev_trash = os.environ.get("ORCA_DOCTOR_TRASH_DIR")
            os.environ["ORCA_DOCTOR_TRASH_DIR"] = str(trash_dir)
            try:
                ok_res = cli.run_fix(paths, "optimize_all:safe", lang="en")
                noop_res = cli.run_fix(paths, "optimize_all:safe", lang="en")
            finally:
                if prev_trash is None:
                    os.environ.pop("ORCA_DOCTOR_TRASH_DIR", None)
                else:
                    os.environ["ORCA_DOCTOR_TRASH_DIR"] = prev_trash

            self.assertTrue(ok_res["ok"])
            self.assertEqual(ok_res["appliedCount"], 1)
            self.assertGreaterEqual(ok_res["totalReclaimedMb"], 0.9)
            self.assertEqual(ok_res["steps"][0]["action"], "trim_rotated_logs:auto")
            # Second pass sees clean state without repeating
            self.assertTrue(noop_res["ok"])
            self.assertEqual(noop_res["appliedCount"], 0)
            self.assertEqual(noop_res["steps"], [])

    def test_tune_settings_offline_apply_updates_hash_revision_and_restores_settings_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prof_dir = root / "profiles" / "local-default"
            prof_dir.mkdir(parents=True)
            (root / "logs").mkdir()
            db_path = prof_dir / "profile-state.db"

            orig_settings = {
                "windowMaterial": "blur",
                "windowBackgroundBlur": True,
                "reduceVisualEffects": False,
                "aiVaultSearch": {"enabled": True, "historyDays": None},
                "nativeChatIdleStopMinutes": 30,
                "experimentalAgentHibernation": False,
                "agentHibernationIdleMs": 1800000,
                "showGitIgnoredFiles": True,
                "prAutoRefresh": "default",
                "unrelatedPreference": "keep-me",
            }
            orig_payload = json.dumps(orig_settings, separators=(",", ":"))
            orig_hash = hashlib.sha256(orig_payload.encode("utf-8")).hexdigest()

            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE profile_state_meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            conn.execute(
                "CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT, domain_version INTEGER, revision INTEGER, updated_at INTEGER, content_hash TEXT)"
            )
            conn.execute("INSERT INTO profile_state_meta (key, value) VALUES ('revision', '100')")
            conn.execute(
                "INSERT INTO profile_state_documents VALUES ('settings', ?, 1, 99, 1000, ?)",
                (orig_payload, orig_hash),
            )
            conn.execute(
                "INSERT INTO profile_state_documents VALUES ('customDomain', '{\"v\":1}', 1, 98, 1000, 'abc')",
            )
            conn.commit()
            conn.close()

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )

            prev_stop = os.environ.get("ORCA_DOCTOR_ASSUME_ORCA_STOPPED")
            prev_rel = os.environ.get("ORCA_DOCTOR_SKIP_RELAUNCH")
            os.environ["ORCA_DOCTOR_ASSUME_ORCA_STOPPED"] = "1"
            os.environ["ORCA_DOCTOR_SKIP_RELAUNCH"] = "1"
            try:
                pre = cli.run_tune_settings(paths, mode="preview", lang="en")
                self.assertTrue(pre["ok"])
                self.assertEqual(
                    pre["changedKeys"],
                    ["visual_blur", "ai_vault_unbounded", "idle_timeout_high", "git_ignored_files", "pr_auto_refresh"],
                )
                self.assertFalse(pre["canRestore"])

                app_res = cli.run_tune_settings(paths, mode="apply", restart=True, lang="zh")
                self.assertTrue(app_res["ok"])
                self.assertTrue(app_res["applied"])
                self.assertEqual(app_res["revision"], 101)

                conn = sqlite3.connect(db_path)
                row = conn.execute(
                    "SELECT payload, revision, content_hash FROM profile_state_documents WHERE domain='settings'"
                ).fetchone()
                meta_rev = conn.execute(
                    "SELECT value FROM profile_state_meta WHERE key='revision'"
                ).fetchone()[0]
                # Simulate workspace/chat changes happening after tuning
                conn.execute(
                    "UPDATE profile_state_documents SET payload='{\"v\":2}' WHERE domain='customDomain'"
                )
                conn.commit()
                conn.close()

                saved = json.loads(row[0])
                self.assertEqual(saved["windowMaterial"], "off")
                self.assertIs(saved["windowBackgroundBlur"], False)
                self.assertIs(saved["reduceVisualEffects"], True)
                self.assertEqual(saved["aiVaultSearch"], {"enabled": True, "historyDays": 30})
                self.assertEqual(saved["nativeChatIdleStopMinutes"], 10)
                self.assertIs(saved["experimentalAgentHibernation"], True)
                self.assertEqual(saved["agentHibernationIdleMs"], 600000)
                self.assertIs(saved["showGitIgnoredFiles"], False)
                self.assertEqual(saved["prAutoRefresh"], "off")
                self.assertEqual(saved["unrelatedPreference"], "keep-me")
                self.assertEqual(row[1], 101)
                self.assertEqual(meta_rev, "101")
                self.assertEqual(row[2], hashlib.sha256(row[0].encode("utf-8")).hexdigest())

                # Verify audit reflects tuned status & backup availability
                post_audit = cli.run_audit(paths, lang="en", include_fleet=False)
                opt = post_audit["telemetry"]["optimizer"]
                self.assertEqual(opt["tunableSettingsCount"], 0)
                self.assertTrue(opt["canRestoreSettings"])

                # Restore ONLY settings row and preserve customDomain updates
                res_rest = cli.run_tune_settings(paths, mode="restore", restart=True, lang="en")
                self.assertTrue(res_rest["ok"])
                self.assertTrue(res_rest["applied"])
                self.assertEqual(res_rest["revision"], 102)

                conn = sqlite3.connect(db_path)
                r_set = conn.execute(
                    "SELECT payload, revision, content_hash FROM profile_state_documents WHERE domain='settings'"
                ).fetchone()
                r_custom = conn.execute(
                    "SELECT payload FROM profile_state_documents WHERE domain='customDomain'"
                ).fetchone()[0]
                conn.close()
                self.assertEqual(json.loads(r_set[0])["windowMaterial"], "blur")
                self.assertEqual(r_set[1], 102)
                self.assertEqual(r_set[2], hashlib.sha256(r_set[0].encode("utf-8")).hexdigest())
                self.assertEqual(r_custom, '{"v":2}')
            finally:
                if prev_stop is None:
                    os.environ.pop("ORCA_DOCTOR_ASSUME_ORCA_STOPPED", None)
                else:
                    os.environ["ORCA_DOCTOR_ASSUME_ORCA_STOPPED"] = prev_stop
                if prev_rel is None:
                    os.environ.pop("ORCA_DOCTOR_SKIP_RELAUNCH", None)
                else:
                    os.environ["ORCA_DOCTOR_SKIP_RELAUNCH"] = prev_rel

    def test_tune_settings_fail_closed_when_orca_running_without_restart(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prof_dir = root / "profiles" / "local-default"
            prof_dir.mkdir(parents=True)
            db_path = prof_dir / "profile-state.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
            conn.execute(
                "INSERT INTO profile_state_documents VALUES ('settings', ?)",
                (json.dumps({"windowMaterial": "blur"}),),
            )
            conn.commit()
            conn.close()

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            with mock.patch.object(cli, "_is_orca_db_busy", return_value=(True, "Orca app process running")):
                res = cli.run_tune_settings(paths, mode="apply", restart=False, lang="en")
            self.assertFalse(res["ok"])
            self.assertIn("running", res["message"].lower())
            # DB must remain untouched
            conn = sqlite3.connect(db_path)
            cur_val = json.loads(
                conn.execute("SELECT payload FROM profile_state_documents WHERE domain='settings'").fetchone()[0]
            )
            conn.close()
            self.assertEqual(cur_val["windowMaterial"], "blur")

    def test_open_sqlite_ro_falls_back_to_immutable_when_wal_shm_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "sample.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE t (v INTEGER)")
            conn.execute("INSERT INTO t VALUES (42)")
            conn.commit()
            conn.close()

            orig_connect = sqlite3.connect

            class _FailingRoConn:
                def execute(self, *_args, **_kwargs):
                    raise sqlite3.OperationalError("unable to open database file")

                def close(self) -> None:
                    pass

            def fake_connect(database, *args, **kwargs):
                if isinstance(database, str) and "immutable=1" not in database and "mode=ro" in database:
                    return _FailingRoConn()
                return orig_connect(database, *args, **kwargs)

            with mock.patch.object(cli.sqlite3, "connect", side_effect=fake_connect):
                c_ok = cli._open_sqlite_ro(db_path)
                self.assertIsNotNone(c_ok)
                assert c_ok is not None
                val = c_ok.execute("SELECT v FROM t").fetchone()[0]
                c_ok.close()
                self.assertEqual(val, 42)

                # Refuse immutable=1 whenever non-empty -wal exists
                wal_path = Path(f"{db_path}-wal")
                wal_path.write_bytes(b"pending-wal-frames")
                c_refused = cli._open_sqlite_ro(db_path)
                self.assertIsNone(c_refused)

    def test_relaunch_orca_prefers_orca_open_and_falls_back_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_bin = root / "orca"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            paths = cli.DoctorPaths(
                orca_bin=str(fake_bin),
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )

            prev_rel = os.environ.pop("ORCA_DOCTOR_SKIP_RELAUNCH", None)
            try:
                calls: list[list[str]] = []

                def fake_ok(cmd: list[str], timeout: int = 10):
                    calls.append(cmd)
                    return 0, '{"ok":true}', ""

                with mock.patch.object(cli, "_run_cmd", side_effect=fake_ok):
                    ok1, method1 = cli._relaunch_orca(paths)
                self.assertTrue(ok1)
                self.assertEqual(method1, "orca-open")
                self.assertEqual(calls[0], [str(fake_bin), "open", "--json"])

                # Fallback to macOS `open -a` when `orca open` fails twice
                calls.clear()

                def fake_fallback(cmd: list[str], timeout: int = 10):
                    calls.append(cmd)
                    if cmd[:2] == [str(fake_bin), "open"]:
                        return 1, '{"ok":false}', "timeout"
                    if cmd[:2] == ["open", "-a"]:
                        return 0, "", ""
                    if cmd[:2] == ["pgrep", "-x"]:
                        return 0, "99123\n", ""
                    return 1, "", ""

                with (
                    mock.patch.object(cli.sys, "platform", "darwin"),
                    mock.patch.object(cli.time, "sleep", return_value=None),
                    mock.patch.object(cli, "_run_cmd", side_effect=fake_fallback),
                ):
                    ok2, method2 = cli._relaunch_orca(paths)
                self.assertTrue(ok2)
                self.assertEqual(method2, "open-app")
                self.assertTrue(any(c[:2] == ["open", "-a"] for c in calls))
            finally:
                if prev_rel is not None:
                    os.environ["ORCA_DOCTOR_SKIP_RELAUNCH"] = prev_rel

    def _setup_group_swallowed_fixture(
        self,
        root: Path,
        *,
        groups: list[tuple[str, dict]] | None = None,
        messages: list[tuple[int, str, str, dict]] | None = None,
        journal_rows: list[tuple[str, int, str, str]] | None = None,
        profile_bots: list[dict] | None = None,
        create_orch_db: bool = True,
        create_sess_db: bool = True,
        include_bot_groups_table: bool = True,
        include_messages_table: bool = True,
        include_journal_table: bool = True,
        omit_journal_col: str | None = None,
    ) -> cli.DoctorPaths:
        (root / "bots").mkdir(exist_ok=True)
        (root / "logs").mkdir(exist_ok=True)

        if profile_bots is not None:
            prof_dir = root / "profiles" / "local-default"
            prof_dir.mkdir(parents=True, exist_ok=True)
            p_conn = sqlite3.connect(prof_dir / "profile-state.db")
            p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
            p_conn.execute(
                "INSERT INTO profile_state_documents (domain, payload) VALUES ('bots', ?)",
                (json.dumps(profile_bots),),
            )
            p_conn.commit()
            p_conn.close()

        if create_orch_db:
            o_conn = sqlite3.connect(root / "orchestration.db")
            if include_bot_groups_table:
                o_conn.execute("CREATE TABLE bot_groups (id TEXT PRIMARY KEY, record TEXT)")
                for gid, rec in (groups or []):
                    o_conn.execute("INSERT INTO bot_groups VALUES (?, ?)", (gid, json.dumps(rec)))
            if include_messages_table:
                o_conn.execute(
                    "CREATE TABLE bot_group_messages (sequence INTEGER, id TEXT, group_id TEXT, record TEXT)"
                )
                for seq, mid, gid, rec in (messages or []):
                    o_conn.execute(
                        "INSERT INTO bot_group_messages VALUES (?, ?, ?, ?)",
                        (seq, mid, gid, json.dumps(rec)),
                    )
            o_conn.commit()
            o_conn.close()

        if create_sess_db:
            s_conn = sqlite3.connect(root / "agent-session-domain.db")
            if include_journal_table:
                cols = [
                    ("session_id", "TEXT"),
                    ("assistant_prose", "INTEGER"),
                    ("turn_item_id", "TEXT"),
                    ("payload_json", "TEXT"),
                ]
                active_cols = [c for c in cols if c[0] != omit_journal_col]
                col_ddl = ", ".join(f"{name} {typ}" for name, typ in active_cols)
                s_conn.execute(f"CREATE TABLE journal_items ({col_ddl})")
                if omit_journal_col is None:
                    for sid, prose_flag, tid, pjson in (journal_rows or []):
                        s_conn.execute(
                            "INSERT INTO journal_items VALUES (?, ?, ?, ?)",
                            (sid, prose_flag, tid, pjson),
                        )
            s_conn.commit()
            s_conn.close()

        return cli.DoctorPaths(
            orca_bin="/nonexistent-orca-bin",
            cleannest_bin="/nonexistent-cleannest-bin",
            orca_support_dir=root,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "missing.toml",
            cleannest_metrics_db=root / "missing.sqlite3",
        )

    def test_group_reply_swallowed_filters_false_positives(self) -> None:
        now_ms = int(time.time() * 1000)
        recent_ts = now_ms - 10 * 60 * 1000
        stale_ts = now_ms - (7 * 3600 * 1000)

        op_normal = f"{recent_ts}-0000000000000001"
        op_mail = f"{recent_ts + 1000}-0000000000000002"
        op_noreply = f"{recent_ts + 2000}-0000000000000003"
        op_stale = f"{stale_ts}-0000000000000004"
        op_same_uuid = f"{recent_ts + 3000}-0000000000000005"
        op_too_late = f"{recent_ts + 4000}-0000000000000006"
        op_short_prose = f"{recent_ts + 5000}-0000000000000007"
        op_errored = f"{recent_ts + 6000}-0000000000000008"

        prose_long = json.dumps(
            {"body": {"blocks": [{"type": "text", "text": "Detailed group reply content that is well over twenty characters."}]}}
        )
        prose_noreply = json.dumps({"body": {"blocks": [{"type": "text", "text": "NO_REPLY"}]}})
        prose_short = json.dumps({"body": {"text": "Too short"}})

        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_swallowed_fixture(
                Path(td),
                groups=[("grp-1", {"name": "Core Ops", "replyMode": "coordinator", "members": []})],
                messages=[
                    # 1. Normal turn with reply text -> no finding
                    (
                        10,
                        "m1",
                        "grp-1",
                        {
                            "groupId": "grp-1",
                            "createdAt": recent_ts,
                            "turns": [
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-normal",
                                    "operationId": op_normal,
                                    "outcome": "success",
                                    "reply": "All systems healthy.",
                                }
                            ],
                        },
                    ),
                    # 2. Sub-bot mail reply with non-empty answer -> no finding
                    (
                        11,
                        "m2",
                        "grp-1",
                        {
                            "groupId": "grp-1",
                            "createdAt": recent_ts + 1000,
                            "turns": [
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-mail",
                                    "operationId": op_mail,
                                    "outcome": "success",
                                    "reply": None,
                                    "answer": "Sent mail response back to requester.",
                                }
                            ],
                        },
                    ),
                    # 3. Silent NO_REPLY turn -> no finding
                    (
                        12,
                        "m3",
                        "grp-1",
                        {
                            "groupId": "grp-1",
                            "createdAt": recent_ts + 2000,
                            "turns": [
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-noreply",
                                    "operationId": op_noreply,
                                    "outcome": "success",
                                    "reply": None,
                                }
                            ],
                        },
                    ),
                    # 4. Stale (> 6h old) swallowed turn -> no finding
                    (
                        13,
                        "m4",
                        "grp-1",
                        {
                            "groupId": "grp-1",
                            "createdAt": stale_ts,
                            "turns": [
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-stale",
                                    "operationId": op_stale,
                                    "outcome": "success",
                                    "reply": None,
                                }
                            ],
                        },
                    ),
                    # 5. Same UUID (not torn), delta > 5000ms, prose < 20 chars, errored/revoked -> no finding
                    (
                        14,
                        "m5",
                        "grp-1",
                        {
                            "groupId": "grp-1",
                            "createdAt": recent_ts + 3000,
                            "turns": [
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-same-uuid",
                                    "operationId": op_same_uuid,
                                    "outcome": "success",
                                    "reply": None,
                                },
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-too-late",
                                    "operationId": op_too_late,
                                    "outcome": "success",
                                    "reply": None,
                                },
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-short",
                                    "operationId": op_short_prose,
                                    "outcome": "success",
                                    "reply": None,
                                },
                                {
                                    "botId": "bot-1",
                                    "botName": "OpsBot",
                                    "sessionId": "sid-err",
                                    "operationId": op_errored,
                                    "outcome": "success",
                                    "reply": None,
                                    "error": "timeout",
                                },
                            ],
                        },
                    ),
                ],
                journal_rows=[
                    ("sid-normal", 1, f"legacy:{recent_ts + 12}-aaaaaaaaaaaaaaaa", prose_long),
                    ("sid-mail", 1, f"legacy:{recent_ts + 1015}-bbbbbbbbbbbbbbbb", prose_long),
                    ("sid-noreply", 1, f"legacy:{recent_ts + 2010}-cccccccccccccccc", prose_noreply),
                    ("sid-stale", 1, f"legacy:{stale_ts + 20}-dddddddddddddddd", prose_long),
                    ("sid-same-uuid", 1, f"legacy:{op_same_uuid}", prose_long),
                    ("sid-too-late", 1, f"legacy:{recent_ts + 4000 + 5001}-eeeeeeeeeeeeeeee", prose_long),
                    ("sid-short", 1, f"legacy:{recent_ts + 5015}-ffffffffffffffff", prose_short),
                    ("sid-err", 1, f"legacy:{recent_ts + 6015}-1111111111111111", prose_long),
                ],
            )
            dim, findings = cli._check_soul_and_groups(paths, lang="en")
            self.assertEqual(dim["id"], "soul_and_group_hygiene")
            self.assertEqual(dim["status"], "ok")
            self.assertEqual(findings, [])

    def test_group_reply_swallowed_detects_torn_uuid_deduplicates_and_redacts_prose(self) -> None:
        now_ms = int(time.time() * 1000)
        t1 = now_ms - 30 * 60 * 1000
        t2 = now_ms - 5 * 60 * 1000

        op1 = f"{t1}-1111111111111111"
        op2 = f"{t2}-2222222222222222"
        tid1 = f"{t1 + 5}-aaaaaaaaaaaaaaaa"
        tid2 = f"{t2 + 28}-bbbbbbbbbbbbbbbb"

        secret_prose_1 = "PRIVATE_PROSE_SENTINEL_ALPHA_SHOULD_NEVER_APPEAR_IN_FINDINGS"
        secret_prose_2_part_a = "PRIVATE_PROSE_SENTINEL_BETA_LINE_ONE"
        secret_prose_2_part_b = "PRIVATE_PROSE_SENTINEL_BETA_LINE_TWO_WITH_EXTRA_CHARS"
        expected_max_len = len(f"{secret_prose_2_part_a}\n{secret_prose_2_part_b}")

        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_swallowed_fixture(
                Path(td),
                profile_bots=[{"id": "bot-arch-id", "name": "Chief Architect", "folder": "chief-arch"}],
                groups=[("grp-dev", {"name": "Dev Council", "replyMode": "coordinator", "members": []})],
                messages=[
                    (
                        20,
                        "msg-1",
                        "grp-dev",
                        {
                            "groupId": "grp-dev",
                            "createdAt": t1,
                            "turns": [
                                {
                                    "botId": "bot-arch-id",
                                    "botName": "Chief Architect",
                                    "sessionId": "sid-arch",
                                    "operationId": op1,
                                    "outcome": "success",
                                    "reply": None,
                                    "answer": None,
                                }
                            ],
                        },
                    ),
                    (
                        21,
                        "msg-2",
                        "grp-dev",
                        {
                            "groupId": "grp-dev",
                            "createdAt": t2,
                            "turns": [
                                {
                                    "botId": "bot-arch-id",
                                    "botName": "Chief Architect",
                                    "sessionId": "sid-arch",
                                    "operationId": op2,
                                    "outcome": "success",
                                    "reply": None,
                                }
                            ],
                        },
                    ),
                ],
                journal_rows=[
                    # Same tid1 appears in two rows -> must deduplicate to 1 hit
                    (
                        "sid-arch",
                        1,
                        f"legacy:item1:{tid1}",
                        json.dumps({"body": {"markdown": secret_prose_1}}),
                    ),
                    (
                        "sid-arch",
                        1,
                        f"legacy:item2:{tid1}",
                        json.dumps({"body": {"content": "Duplicate row under same tid_op that is long enough."}}),
                    ),
                    # tid2 uses blocks[] joined by newline -> 2nd distinct hit
                    (
                        "sid-arch",
                        1,
                        f"legacy:item3:{tid2}",
                        json.dumps(
                            {
                                "body": {
                                    "blocks": [
                                        {"type": "text", "text": secret_prose_2_part_a},
                                        {"type": "text", "text": secret_prose_2_part_b},
                                    ]
                                }
                            }
                        ),
                    ),
                ],
            )

            dim_en, findings_en = cli._check_soul_and_groups(paths, lang="en")
            self.assertEqual(dim_en["status"], "warning")
            self.assertEqual(len(findings_en), 1)
            f_en = findings_en[0]
            self.assertEqual(f_en["id"], "group-reply-swallowed-chief-arch")
            self.assertEqual(f_en["dimension"], "soul_and_group_hygiene")
            self.assertEqual(f_en["severity"], "warning")
            self.assertIs(f_en["fixable"], False)
            self.assertIsNone(f_en["fixAction"])
            self.assertIsNone(f_en["fixLabel"])
            self.assertIn("Dev Council", f_en["title"])
            self.assertIn("Chief Architect", f_en["title"])
            self.assertIn("2", f_en["title"])
            self.assertIn("+5ms~+28ms", f_en["evidence"])
            self.assertIn(f"{expected_max_len} chars", f_en["evidence"])

            # Verify zh output and strict privacy redaction (zero prose leakage)
            dim_zh, findings_zh = cli._check_soul_and_groups(paths, lang="zh")
            self.assertEqual(len(findings_zh), 1)
            self.assertIn("+5ms~+28ms", findings_zh[0]["evidence"])
            self.assertIn(f"{expected_max_len} 字符", findings_zh[0]["evidence"])

            serialized = json.dumps({"en": [dim_en, findings_en], "zh": [dim_zh, findings_zh]}, ensure_ascii=False)
            self.assertNotIn("PRIVATE_PROSE_SENTINEL", serialized)
            self.assertNotIn("Duplicate row under same tid_op", serialized)

    def test_group_reply_swallowed_graceful_degradation_on_missing_schema(self) -> None:
        scenarios = [
            {"create_orch_db": False, "create_sess_db": False},
            {"create_orch_db": True, "create_sess_db": False},
            {"create_orch_db": False, "create_sess_db": True},
            {"include_bot_groups_table": False},
            {"include_messages_table": False},
            {"include_journal_table": False},
            {"omit_journal_col": "assistant_prose"},
            {"omit_journal_col": "turn_item_id"},
            {"omit_journal_col": "payload_json"},
        ]
        for cfg in scenarios:
            with self.subTest(cfg=cfg), tempfile.TemporaryDirectory() as td:
                paths = self._setup_group_swallowed_fixture(Path(td), **cfg)
                dim, findings = cli._check_soul_and_groups(paths, lang="en")
                self.assertEqual(dim["id"], "soul_and_group_hygiene")
                self.assertEqual(dim["status"], "ok")
                self.assertEqual(findings, [])

        # Also verify full run_audit succeeds cleanly with missing columns
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_swallowed_fixture(Path(td), omit_journal_col="turn_item_id")
            snap = cli.run_audit(paths, lang="en", include_fleet=False)
            self.assertEqual(len(snap["dimensions"]), 7)
            self.assertFalse(any(f["id"].startswith("group-reply-swallowed-") for f in snap["findings"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
