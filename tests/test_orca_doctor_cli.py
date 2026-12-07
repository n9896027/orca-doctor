#!/usr/bin/env python3
"""Unit tests for orca_doctor_cli.py."""

from __future__ import annotations

import json
import os
import shutil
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
