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

PANEL_DIR = Path(__file__).resolve().parents[1] / "panel"

# Node harness that loads the real panel/doctor.js in a bare vm context (no
# browser, no orca API) so its pure triage/render helpers can be exercised.
# It reports rendered HTML plus hit counts instead of asserting, keeping all
# expectations in the Python test.
_PANEL_RENDER_PROBE = r"""
'use strict'
const fs = require('node:fs')
const vm = require('node:vm')

const doctorPath = process.argv[2]
if (!doctorPath) {
  console.error('usage: node probe.cjs <panel/doctor.js>')
  process.exit(2)
}
const source = fs.readFileSync(doctorPath, 'utf8')
const PROSE = 'PRIVATE_PROSE_SENTINEL_DO_NOT_RENDER'
const noop = () => {}
const classList = { contains: () => false, toggle: noop, add: noop, remove: noop }

function makeContext(language) {
  const sandbox = {
    document: {
      documentElement: { classList, dataset: {}, lang: '' },
      getElementById: () => null,
      querySelectorAll: () => [],
      addEventListener: noop,
      removeEventListener: noop,
      visibilityState: 'visible',
    },
    navigator: { language },
    localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
    console,
    setInterval: () => 0,
    clearInterval: noop,
    setTimeout: noop,
    clearTimeout: noop,
  }
  vm.createContext(sandbox)
  const fixture = require('node:path').resolve(doctorPath, '../../tests/panel_dom.cjs')
  vm.runInContext(fs.readFileSync(fixture, 'utf8'), sandbox)
  vm.runInContext(source, sandbox, { filename: doctorPath })
  return sandbox
}

// Mirrors the shape of a group-reply-unposted finding; `prose`/`text`/
// `excerptText` are deliberate leak probes the panel must never print.
function finding(id, bot, excerptKb, severity) {
  return {
    id,
    dimension: 'soul_and_group_hygiene',
    severity: severity || 'warning',
    title: 'Group reply never landed',
    evidence: 'Journal has finished text and the room has no posted reply row.',
    fixable: false,
    fixAction: null,
    groupKey: 'group-reply-unposted',
    groupTitle: 'Lost group replies',
    hint: 'Copy a recover or jump command; the audit keeps the size and the owning bot only',
    summary: bot + ' · 1 unposted · excerpt ' + excerptKb + ' KB',
    safeSummary: bot + ' · 1 unposted · excerpt ' + excerptKb + ' KB',
    botName: bot,
    copyCommands: [],
    lostReply: {
      groupId: 'group-fixture',
      groupName: 'Fleet Room',
      missingReplyCount: 1,
      latest: { sessionId: 'session-fixture', turnId: '1', excerptKb, endedAt: 1, copyCommand: '', botName: bot },
    },
    steps: ['The member chat has the finished text, and the room has no posted reply for it.'],
    prose: PROSE,
    text: PROSE,
    excerptText: PROSE,
  }
}

function countOf(haystack, needle) {
  if (!needle) return 0
  let n = 0
  let i = haystack.indexOf(needle)
  while (i !== -1) {
    n += 1
    i = haystack.indexOf(needle, i + needle.length)
  }
  return n
}

const out = {}
for (const language of ['en-US', 'zh-CN']) {
  const ctx = makeContext(language)
  const singleTri = ctx.triageFindings({ findings: [finding('single-a', 'Fleet Bot A', 12.3)] })
  const multiTri = ctx.triageFindings({
    findings: [finding('multi-b', 'Fleet Bot B', 5.1), finding('multi-c', 'Fleet Bot C', 7.5)],
  })
  const singleLine = ctx.renderLostReply(singleTri.later[0]).outerHTML
  const multiLines = multiTri.later.map((g) => ctx.renderLostReply(g).outerHTML)
  const singleHtml = ctx.renderLaterTier(singleTri, {}).outerHTML
  const multiHtml = ctx.renderLaterTier(multiTri, {}).outerHTML

  const youSingleTri = ctx.triageFindings({ findings: [finding('you-single', 'Fleet Bot D', 3.2, 'error')] })
  const youMultiTri = ctx.triageFindings({
    findings: [finding('you-multi-e', 'Fleet Bot E', 2.5, 'error'), finding('you-multi-f', 'Fleet Bot F', 4.8, 'error')],
  })
  const youSingleLine = ctx.renderLostReply(youSingleTri.you[0]).outerHTML
  const youMultiLines = youMultiTri.you.map((g) => ctx.renderLostReply(g).outerHTML)
  const youSingleHtml = ctx.renderYouCard(youSingleTri.you[0], {}).outerHTML
  const youMultiHtml = ctx.renderYouCard(youMultiTri.you[0], {}).outerHTML

  out[language] = {
    single: {
      severity: singleTri.later[0] ? singleTri.later[0].severity : null,
      youCount: singleTri.you.length,
      laterCount: singleTri.later.length,
      itemCount: singleTri.later[0] ? singleTri.later[0].items.length : 0,
      line: singleLine,
      lineHits: countOf(singleHtml, singleLine),
      rowHits: countOf(singleHtml, 'class="tri-row-text"'),
      html: singleHtml,
    },
    multi: {
      laterCount: multiTri.later.length,
      itemCount: multiTri.later.reduce((s, g) => s + g.items.length, 0),
      lines: multiLines,
      lineHits: multiLines.map((line) => countOf(multiHtml, line)),
      rowHits: countOf(multiHtml, 'class="tri-row-text"'),
      html: multiHtml,
    },
    youSingle: { line: youSingleLine, lineHits: countOf(youSingleHtml, youSingleLine), html: youSingleHtml },
    youMulti: {
      lines: youMultiLines,
      lineHits: youMultiLines.map((line) => countOf(youMultiHtml, line)),
      html: youMultiHtml,
    },
    proseSentinel: PROSE,
  }
}
process.stdout.write(JSON.stringify(out))
"""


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
        self.assertEqual(
            cli._parse_cron_schedule("FREQ=DAILY;BYHOUR=9;BYMINUTE=30"),
            {"minutes": [30], "hourly": False, "hourSpec": "9"},
        )
        self.assertEqual(
            cli._parse_cron_schedule("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=17;BYMINUTE=30"),
            {"minutes": [30], "hourly": False, "hourSpec": "17"},
        )
        self.assertEqual(
            cli._parse_cron_schedule("FREQ=HOURLY;INTERVAL=2;BYMINUTE=20"),
            {"minutes": [20], "hourly": True, "hourSpec": "*/2"},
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

    def test_native_disk_cleanup_folds_stale_repos_and_workspace_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            stale = [{"id": "id-old", "displayName": "old-repo", "inactiveDays": 30, "path": "/tmp/old"}]
            cleanup = {"count": 2, "reclaimMb": 4.0, "names": ["demo/wt"]}

            def collect(ver: str) -> dict:
                with mock.patch.object(cli, "_read_orca_app_version", return_value=ver), mock.patch.object(
                    cli, "_collect_stale_git_repos", return_value=stale
                ), mock.patch.object(
                    cli, "_collect_cleanup_candidates", return_value=cleanup
                ), mock.patch.object(cli, "_collect_reclaimable_files", return_value=[]), mock.patch.object(
                    cli, "_collect_releasable_workers", return_value=[]
                ), mock.patch.object(cli, "_collect_reapable_orphan_pids", return_value=[]):
                    return cli._collect_performance_optimizer(paths, lang="en")

            folded = collect("1.4.308")
            folded_ids = {a["id"] for a in folded["autoActions"]}
            self.assertNotIn("hide_stale_repos", folded_ids)
            self.assertNotIn("run_workspace_cleanup", folded_ids)
            note = folded["metrics"]["nativeDiskCleanup"]
            self.assertTrue(note["active"])
            self.assertEqual(note["foldedStaleRepos"], 1)
            self.assertEqual(note["foldedCleanupCount"], 2)
            self.assertIn("1.4.308", note["note"])

            legacy = collect("1.4.307")
            legacy_ids = {a["id"] for a in legacy["autoActions"]}
            self.assertIn("hide_stale_repos", legacy_ids)
            self.assertNotIn("run_workspace_cleanup", legacy_ids)
            self.assertIn("run_workspace_cleanup", {a["id"] for a in legacy["manualActions"]})
            self.assertEqual(legacy["manualActions"][0]["preview"], cleanup)
            self.assertNotIn("action", legacy["manualActions"][0])
            self.assertFalse(legacy["metrics"]["nativeDiskCleanup"]["active"])

            with mock.patch.object(cli, "_orca_native_disk_cleanup_active", return_value=True), mock.patch.object(
                cli, "_collect_stale_git_repos", return_value=stale
            ), mock.patch.object(cli, "_collect_cleanup_candidates", return_value=cleanup), mock.patch.object(
                cli, "_collect_reclaimable_files", return_value=[]
            ), mock.patch.object(cli, "_collect_releasable_workers", return_value=[]), mock.patch.object(
                cli, "_collect_reapable_orphan_pids", return_value=[]
            ), mock.patch.object(cli, "_run_orca_json", return_value=(True, {"worktrees": []}, "")):
                skipped = cli.run_fix(paths, "optimize_all:safe", lang="en")
            self.assertTrue(skipped["ok"])
            self.assertEqual(skipped["steps"], [])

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

    def test_open_sqlite_ro_refuses_immutable_fallback_on_live_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "path?#.db"
            with sqlite3.connect(db_path) as conn:
                conn.execute("CREATE TABLE t (v INTEGER)")
            with mock.patch.object(cli.sqlite3, "connect",
                                   side_effect=sqlite3.OperationalError("restart in progress")) as connect:
                self.assertIsNone(cli._open_sqlite_ro(db_path))
            connect.assert_called_once_with(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=2.0)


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
                    # Same operation id with short prose stays quiet. Long same-op text is covered separately.
                    ("sid-same-uuid", 1, f"legacy:{op_same_uuid}", prose_short),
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

            # v1.3 structured fields: shared group key, manual steps, anonymized issue draft
            self.assertEqual(f_en["groupKey"], "group-reply-swallowed")
            self.assertTrue(f_en["summary"])
            self.assertTrue(f_en["hint"])
            self.assertGreaterEqual(len(f_en["steps"]), 2)
            draft = f_en["issueDraft"]
            self.assertIn("reply", draft["title"].lower())
            self.assertIn("| Group #1 | 2 |", draft["body"])
            draft_text = draft["title"] + draft["body"]
            self.assertNotIn("Dev Council", draft_text)
            self.assertNotIn("Chief Architect", draft_text)
            self.assertNotIn("PRIVATE_PROSE_SENTINEL", draft_text)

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

    def test_group_reply_lost_same_operation_offers_commands_without_leaking_prose(self) -> None:
        now_ms = int(time.time() * 1000)
        created = now_ms - 15 * 60 * 1000
        op = f"{created}-abcdefabcdefabcd"
        secret = "example-not-a-real-secret-only-for-testing-placeholder"
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_swallowed_fixture(
                Path(td),
                profile_bots=[{"id": "bot-9", "name": "Fleet Bot", "folder": "fleet-bot"}],
                groups=[("grp-9", {"name": "Fleet Room", "replyMode": "coordinator", "members": []})],
                messages=[
                    (
                        30,
                        "msg-9",
                        "grp-9",
                        {
                            "groupId": "grp-9",
                            "createdAt": created,
                            "turns": [
                                {
                                    "botId": "bot-9",
                                    "botName": "Fleet Bot",
                                    "sessionId": "sid-fleet",
                                    "operationId": op,
                                    "outcome": "success",
                                }
                            ],
                        },
                    )
                ],
                journal_rows=[
                    (
                        "sid-fleet",
                        1,
                        f"legacy:{op}",
                        json.dumps({"body": {"text": secret}}),
                    )
                ],
            )
            _dim, findings = cli._check_soul_and_groups(paths, lang="en")
            self.assertEqual(len(findings), 1)
            found = findings[0]
            self.assertEqual(found["botName"], "Fleet Bot")
            self.assertIn("Fleet Bot", found["safeSummary"])
            self.assertIn("missing room reply", found["safeSummary"])
            self.assertNotIn(secret, found["safeSummary"])
            cmds = {c["id"]: c["text"] for c in found["copyCommands"]}
            self.assertIn("recover-reply", cmds["recover"])
            self.assertIn("--session sid-fleet", cmds["recover"])
            self.assertIn(f"--operation {op}", cmds["recover"])
            self.assertEqual(cmds["jump"], "orca bot chats open sid-fleet --bot fleet-bot --focus")
            serialized = json.dumps(findings, ensure_ascii=False)
            self.assertNotIn(secret, serialized)
            recovered = cli.run_recover_reply(paths, "sid-fleet", [op])
            self.assertTrue(recovered["ok"])
            self.assertEqual(recovered["items"][0]["text"], secret)

    def test_unposted_reply_intent_compares_posted_rows_and_hides_prose(self) -> None:
        now_ms = int(time.time() * 1000)
        recent = now_ms - 15 * 60 * 1000
        stale = now_ms - 7 * 3600 * 1000
        secret = "placeholder-not-a-real-secret-only-for-testing-placeholder"
        long_prose = json.dumps({"body": {"text": secret + " and enough characters to pass the minimum."}})
        short_prose = json.dumps({"body": {"text": "short"}})
        noreply = json.dumps({"body": {"text": "NO_REPLY"}})
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "bots").mkdir()
            (root / "logs").mkdir()
            prof = root / "profiles" / "local-default"
            prof.mkdir(parents=True)
            p_conn = sqlite3.connect(prof / "profile-state.db")
            p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
            p_conn.execute(
                "INSERT INTO profile_state_documents VALUES ('bots', ?)",
                (
                    json.dumps(
                        [{"id": "bot-9", "name": "Fleet Bot", "folder": "fleet-bot", "agent": "codex"}]
                    ),
                ),
            )
            p_conn.commit()
            p_conn.close()

            o_conn = sqlite3.connect(root / "orchestration.db")
            o_conn.execute("CREATE TABLE bot_groups (id TEXT PRIMARY KEY, record TEXT)")
            o_conn.execute(
                "INSERT INTO bot_groups VALUES (?, ?)",
                (
                    "grp-9",
                    json.dumps(
                        {
                            "name": "Fleet Room",
                            "replyMode": "coordinator",
                            "members": [{"botId": "bot-9", "sessionId": "sid-fleet"}],
                        }
                    ),
                ),
            )
            o_conn.execute(
                "CREATE TABLE bot_group_messages (sequence INTEGER, id TEXT, group_id TEXT, record TEXT)"
            )
            o_conn.execute(
                """
                CREATE TABLE bot_group_reply_intents (
                    reply_order INTEGER PRIMARY KEY,
                    session_id TEXT,
                    turn_id TEXT,
                    group_id TEXT,
                    thread_id TEXT,
                    after_sequence INTEGER,
                    ended_at INTEGER
                )
                """
            )
            o_conn.execute(
                """
                CREATE TABLE bot_group_posted_replies (
                    id INTEGER PRIMARY KEY,
                    operation_id TEXT,
                    message_id TEXT,
                    group_id TEXT,
                    thread_id TEXT,
                    after_sequence INTEGER,
                    reply_order INTEGER,
                    turn_excerpt TEXT,
                    reply_tie INTEGER
                )
                """
            )
            o_conn.executemany(
                "INSERT INTO bot_group_reply_intents VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (1001, "sid-fleet", "turn-fleet-1", "grp-9", None, 20, recent),
                    (1002, "sid-landed", "turn-landed", "grp-9", None, 21, recent),
                    (1003, "sid-inflight", "turn-inflight", "grp-9", None, 22, 0),
                    (1004, "sid-stale", "turn-stale", "grp-9", None, 23, stale),
                    (1005, "sid-noreply", "turn-noreply", "grp-9", None, 24, recent),
                    (1006, "sid-short", "turn-short", "grp-9", None, 25, recent),
                ],
            )
            o_conn.execute(
                "INSERT INTO bot_group_posted_replies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (1, "op-landed", "msg-landed", "grp-9", "", 21, 1002, "", None),
            )
            o_conn.commit()
            o_conn.close()

            s_conn = sqlite3.connect(root / "agent-session-domain.db")
            s_conn.execute(
                """
                CREATE TABLE journal_items (
                    session_id TEXT,
                    assistant_prose INTEGER,
                    turn_item_id TEXT,
                    turn_id TEXT,
                    payload_json TEXT
                )
                """
            )
            s_conn.executemany(
                "INSERT INTO journal_items VALUES (?, 1, ?, ?, ?)",
                [
                    ("sid-fleet", "turn-fleet-1", "turn-fleet-1", long_prose),
                    ("sid-landed", "turn-landed", "turn-landed", long_prose),
                    ("sid-inflight", "turn-inflight", "turn-inflight", long_prose),
                    ("sid-stale", "turn-stale", "turn-stale", long_prose),
                    ("sid-noreply", "turn-noreply", "turn-noreply", noreply),
                    ("sid-short", "turn-short", "turn-short", short_prose),
                ],
            )
            s_conn.commit()
            s_conn.close()

            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            _dim, findings = cli._check_soul_and_groups(paths, lang="en")
            lost = [f for f in findings if str(f["id"]).startswith("group-reply-unposted-")]
            self.assertEqual(len(lost), 1)
            found = lost[0]
            self.assertEqual(found["botName"], "Fleet Bot")
            self.assertEqual(found["lostReply"]["missingReplyCount"], 1)
            self.assertEqual(found["lostReply"]["groupId"], "grp-9")
            self.assertEqual(found["lostReply"]["latest"]["sessionId"], "sid-fleet")
            self.assertEqual(found["lostReply"]["latest"]["turnId"], "turn-fleet-1")
            self.assertGreater(found["lostReply"]["latest"]["excerptKb"], 0)
            self.assertIn("excerpt", found["safeSummary"])
            self.assertNotIn(secret, found["safeSummary"])
            cmds = {c["id"]: c["text"] for c in found["copyCommands"]}
            self.assertIn("--session sid-fleet", cmds["recover"])
            self.assertIn("--operation turn-fleet-1", cmds["recover"])
            self.assertEqual(cmds["jump"], "orca bot chats open sid-fleet --bot fleet-bot --focus")
            serialized = json.dumps(findings, ensure_ascii=False)
            self.assertNotIn(secret, serialized)
            self.assertNotIn("Fleet Bot", found["issueDraft"]["title"] + found["issueDraft"]["body"])
            self.assertNotIn("Fleet Room", found["issueDraft"]["title"] + found["issueDraft"]["body"])
            recovered = cli.run_recover_reply(paths, "sid-fleet", ["turn-fleet-1"])
            self.assertTrue(recovered["ok"])
            self.assertEqual(recovered["items"][0]["text"], secret + " and enough characters to pass the minimum.")

    def _setup_group_bloat_fixture(
        self,
        root: Path,
        *,
        profile_bots: list[dict],
        groups: list[tuple[str, dict | str]] | None = None,
        journal_items: list[tuple[str, int, int, str]] | None = None,
        create_orch_db: bool = True,
        include_bot_groups_table: bool = True,
        include_output_blob_col: bool = True,
        support_subdir: str | None = None,
        orch_subdir: str | None = None,
    ) -> cli.DoctorPaths:
        sup_dir = root / support_subdir if support_subdir else root
        orch_dir = root / orch_subdir if orch_subdir else sup_dir
        prof_dir = sup_dir / "profiles" / "local-default"
        prof_dir.mkdir(parents=True, exist_ok=True)
        orch_dir.mkdir(parents=True, exist_ok=True)
        (root / "bots").mkdir(exist_ok=True)
        (sup_dir / "logs").mkdir(exist_ok=True)

        p_conn = sqlite3.connect(prof_dir / "profile-state.db")
        p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        p_conn.execute("CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)")
        p_conn.execute(
            "INSERT INTO profile_state_documents (domain, payload) VALUES ('bots', ?)",
            (json.dumps(profile_bots),),
        )
        p_conn.commit()
        p_conn.close()

        s_conn = sqlite3.connect(sup_dir / "agent-session-domain.db")
        if include_output_blob_col:
            s_conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB)")
        else:
            s_conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT)")
        s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
        for sid, payload_bytes, blob_bytes, sentinel in (journal_items or []):
            # Split across 2 rows when payload_bytes > 0 to exercise COUNT(*) and SUM(LENGTH(...))
            if payload_bytes > 0:
                prefix = f'{{"text":"{sentinel}:'
                suffix = '"}'
                half = max(len(prefix) + len(suffix) + 1, payload_bytes // 2)
                row1 = prefix + ("a" * max(0, half - len(prefix) - len(suffix))) + suffix
                rem = max(len(prefix) + len(suffix) + 1, payload_bytes - len(row1))
                row2 = prefix + ("b" * max(0, rem - len(prefix) - len(suffix))) + suffix
                rows_to_insert = [(row1, b"x" * blob_bytes), (row2, b"")]
            else:
                rows_to_insert = []
            for pjson, blob in rows_to_insert:
                if include_output_blob_col:
                    s_conn.execute("INSERT INTO journal_items VALUES (?, ?, ?)", (sid, pjson, blob))
                else:
                    s_conn.execute("INSERT INTO journal_items VALUES (?, ?)", (sid, pjson))
        s_conn.commit()
        s_conn.close()

        if create_orch_db:
            o_conn = sqlite3.connect(orch_dir / "orchestration.db")
            if include_bot_groups_table:
                o_conn.execute("CREATE TABLE bot_groups (id TEXT PRIMARY KEY, record TEXT)")
                for gid, rec in (groups or []):
                    raw = rec if isinstance(rec, str) else json.dumps(rec)
                    o_conn.execute("INSERT INTO bot_groups VALUES (?, ?)", (gid, raw))
            o_conn.commit()
            o_conn.close()

        return cli.DoctorPaths(
            orca_bin="/nonexistent-orca-bin",
            cleannest_bin="/nonexistent-cleannest-bin",
            orca_support_dir=sup_dir,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "missing.toml",
            cleannest_metrics_db=root / "missing.sqlite3",
        )

    def test_handoff_fallback_excludes_restricted_names_and_aliases_without_hiding_diagnostics(self) -> None:
        for name in ("metered-builder", " DSH ", "fOrGe"):
            for folder in ("bot", "ordinary"):
                with self.subTest(name=name, folder=folder), tempfile.TemporaryDirectory() as td:
                    bots = [{"name": name, "folder": folder}, {"name": "alias", "folder": name}]
                    paths = self._setup_group_bloat_fixture(Path(td), profile_bots=bots)
                    for home_only in (False, True):
                        _, _, vitals = cli._check_home_chat_bloat(paths, home_only=home_only)
                        self.assertIsNone(vitals["fallbackBotName"])
                        self.assertEqual(len(vitals["botChats"]), 2)

    def test_handoff_scan_preserves_dedicated_and_eligible_coordinator_priority(self) -> None:
        bots = [{"name": "Forge"}, {"name": "fleet-local"}, {"name": "lead-coordinator", "folder": "bot"},
                {"name": "orca-doctor"}]
        for count, expected in ((2, "fleet-local"), (3, "lead-coordinator"), (4, "lead-coordinator")):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as td:
                paths = self._setup_group_bloat_fixture(Path(td), profile_bots=bots[:count])
                _, _, vitals = cli._check_home_chat_bloat(paths)
                self.assertEqual(vitals["fallbackBotName"], expected)
                self.assertEqual(vitals["doctorBotName"], "orca-doctor" if count == 4 else None)

    def test_group_member_bloat_detects_warn_error_and_ignores_former_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_bloat_fixture(
                Path(td),
                profile_bots=[
                    {
                        "id": "bot-alpha-id",
                        "name": "AlphaBot",
                        "folder": "alpha-bot",
                        "agent": "antigravity",
                        "chatSessionId": "home-alpha-1",
                    },
                    {
                        "id": "bot-kimi-id",
                        "name": "BetaBot",
                        "folder": "beta-bot",
                        "agent": "kimi",
                        "chatSessionId": "home-kimi-1",
                    },
                ],
                groups=[
                    (
                        "grp11111-aaaa-1111-2222-333333333333",
                        {
                            "id": "grp11111-aaaa-1111-2222-333333333333",
                            "name": "Growth Ops",
                            "formerSessionIds": ["bot-group-member-former-huge-9999"],
                            "members": [
                                {"botId": "bot-alpha-id", "sessionId": "bot-group-member-alpha-err-0001"},
                                {"botId": "bot-kimi-id", "sessionId": "bot-group-member-kimi-warn-0002"},
                            ],
                            "threads": [
                                {
                                    "id": "th-active-1111",
                                    "name": "Launch Sprint",
                                    "members": [
                                        {"botId": "bot-alpha-id", "sessionId": "bot-group-member-thread-warn-0003"},
                                    ],
                                },
                                {
                                    "id": "th-arch-2222",
                                    "name": "Old Archive",
                                    "archived": True,
                                    "members": [
                                        {"botId": "bot-alpha-id", "sessionId": "bot-group-member-thread-arch-0004"},
                                    ],
                                },
                            ],
                        },
                    ),
                    (
                        "grp22222-bbbb-4444-5555-666666666666",
                        {
                            "id": "grp22222-bbbb-4444-5555-666666666666",
                            "name": "Trading Desk",
                            "members": [
                                {"botId": "bot-alpha-id", "sessionId": "bot-group-member-alpha-warn-0005"},
                                {"botId": "bot-kimi-id", "sessionId": "bot-group-member-kimi-ok-0006"},
                            ],
                        },
                    ),
                ],
                journal_items=[
                    ("home-alpha-1", 100 * 1024, 0, "HOME_SECRET"),
                    ("home-kimi-1", 80 * 1024, 0, "HOME_SECRET_2"),
                    # Active critical bloat (~4000 KB) + tool blob (~1200 KB)
                    ("bot-group-member-alpha-err-0001", 4000 * 1024, 1200 * 1024, "SECRET_ERR_PROSE"),
                    # Active warning bloat (~2000 KB)
                    ("bot-group-member-kimi-warn-0002", 2000 * 1024, 300 * 1024, "SECRET_WARN_PROSE"),
                    # Active thread warning bloat (~1600 KB)
                    ("bot-group-member-thread-warn-0003", 1600 * 1024, 0, "SECRET_THREAD_PROSE"),
                    # Archived thread (~5000 KB) -> MUST NOT alert
                    ("bot-group-member-thread-arch-0004", 5000 * 1024, 0, "SECRET_ARCH_THREAD"),
                    # Same bot in second group (~1800 KB) -> distinct finding ID
                    ("bot-group-member-alpha-warn-0005", 1800 * 1024, 0, "SECRET_G2_PROSE"),
                    # Healthy member (~500 KB) -> MUST NOT alert
                    ("bot-group-member-kimi-ok-0006", 500 * 1024, 0, "SECRET_OK_PROSE"),
                    # Archived in formerSessionIds (~9000 KB) -> MUST NOT alert
                    ("bot-group-member-former-huge-9999", 9000 * 1024, 3000 * 1024, "SECRET_FORMER_PROSE"),
                    # Unreferenced orphan bot-group-member-* (~8000 KB) -> MUST NOT alert
                    ("bot-group-member-orphan-unlinked-8888", 8000 * 1024, 0, "SECRET_ORPHAN_PROSE"),
                ],
            )

            dim, findings, vitals = cli._check_home_chat_bloat(paths, lang="zh")
            self.assertEqual(dim["id"], "home_chat_bloat")
            self.assertEqual(dim["status"], "error")

            f_by_id = {f["id"]: f for f in findings}
            # v1.9.1: one aggregated card per room instead of one flat card per member
            self.assertEqual(len(findings), 3)
            self.assertEqual(len(f_by_id), 3)
            self.assertIn("group-chat-bloat-grp11111", f_by_id)
            self.assertIn("group-chat-bloat-grp11111-tth-activ", f_by_id)
            self.assertIn("group-chat-bloat-grp22222", f_by_id)

            f_err = f_by_id["group-chat-bloat-grp11111"]
            self.assertEqual(f_err["severity"], "error")
            self.assertEqual(f_err["dimension"], "home_chat_bloat")
            self.assertIs(f_err["fixable"], False)
            self.assertIsNone(f_err["fixAction"])
            self.assertIsNone(f_err["fixLabel"])
            self.assertIn("Growth Ops", f_err["title"])
            self.assertIn("严重 1 席", f_err["title"])
            self.assertIn("偏高 1 席", f_err["title"])
            # Decimal-MB units: 4000 KB renders as 4.00 MB; blob 1200 KB is 30% of the session so it shows the share
            self.assertIn("4.00 MB", f_err["evidence"])
            self.assertIn("工具占 30%", f_err["evidence"])
            self.assertNotIn("3.4 MiB", json.dumps(f_err, ensure_ascii=False))
            self.assertIn("0 群内定时", f_err["evidence"])
            self.assertIn("移出群聊再重新加回", f_err["evidence"])
            self.assertIn("--chat new", f_err["evidence"])
            # The remove-and-re-add hint appears exactly once per card (no 7x repeated ban)
            self.assertEqual(f_err["hint"].count("移出再加回"), 1)
            self.assertEqual(len(f_err["steps"]), 1)
            self.assertIn("AlphaBot", f_err["steps"][0])
            self.assertEqual(f_err["summary"], "Growth Ops · 严重 1 席 · 偏高 1 席")
            self.assertEqual(f_err["metric"]["currentKb"], 4000.0)
            self.assertEqual(f_err["metric"]["limitKb"], 3500.0)
            gb = f_err["groupBloat"]
            self.assertEqual(gb["groupName"], "Growth Ops")
            self.assertEqual(gb["scope"], "group")
            self.assertEqual(gb["flaggedCount"], 2)
            self.assertEqual(gb["totalMembers"], 2)
            self.assertEqual(gb["memberNames"], ["AlphaBot", "BetaBot"])
            self.assertEqual(gb["errorCount"], 1)
            self.assertEqual(gb["warningCount"], 1)
            self.assertEqual(len(gb["members"]), 2)
            self.assertEqual(gb["members"][0]["botName"], "AlphaBot")
            self.assertEqual(gb["members"][0]["blobPct"], 30)
            self.assertEqual(gb["members"][1]["botName"], "BetaBot")
            self.assertEqual(gb["members"][1]["blobPct"], 15)
            self.assertEqual(gb["automations"], [])
            swap = f_err["copyCommands"][0]
            self.assertEqual(swap["label"], "复制换群名单")
            self.assertEqual(swap["text"], "【Growth Ops】新建群拉 2 人：AlphaBot、BetaBot")

            self.assertEqual(f_by_id["group-chat-bloat-grp11111-tth-activ"]["severity"], "warning")
            self.assertEqual(f_by_id["group-chat-bloat-grp22222"]["severity"], "warning")
            # Unique merge key per room -> exactly one triage card per group
            self.assertEqual(f_err["groupKey"], "group-chat-bloat:group-chat-bloat-grp11111")
            self.assertEqual(
                f_by_id["group-chat-bloat-grp11111-tth-activ"]["groupKey"],
                "group-chat-bloat:group-chat-bloat-grp11111-tth-activ",
            )
            self.assertEqual(
                f_by_id["group-chat-bloat-grp22222"]["groupKey"],
                "group-chat-bloat:group-chat-bloat-grp22222",
            )
            self.assertTrue(f_err["groupTitle"])
            self.assertTrue(f_err["hint"])

            # Verify zero leakage of chat prose & zero inclusion of former/orphan sessions
            serialized = json.dumps({"dim": dim, "findings": findings, "vitals": vitals}, ensure_ascii=False)
            self.assertNotIn("SECRET_", serialized)
            self.assertNotIn("former-huge", serialized)
            self.assertNotIn("orphan-unlinked", serialized)
            self.assertNotIn("thread-arch", serialized)

            # Verify telemetry.groupChats sorted descending and excludes former/orphan/archived
            gchats = vitals["groupChats"]
            self.assertEqual(len(gchats), 5)
            self.assertEqual(gchats[0]["kb"], 4000.0)
            self.assertEqual(gchats[0]["blobKb"], 1200.0)
            self.assertEqual(gchats[0]["blobPct"], 30)
            self.assertEqual(gchats[-1]["kb"], 500.0)
            self.assertEqual(gchats[-1]["status"], "ok")

    def test_home_chat_bloat_ranks_text_against_zstd_and_copies_new_chat(self) -> None:
        secret = "dummy-placeholder-testing-data"
        payload = json.dumps({"text": secret + ("x" * 40)})
        zstd_blob = b"\x28\xb5\x2f\xfd" + (b"z" * (500 * 1024))
        plain_blob = b"tool-plain" + (b"p" * (30 * 1024))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prof = root / "profiles" / "local-default"
            prof.mkdir(parents=True)
            (root / "bots").mkdir()
            (root / "logs").mkdir()
            p_conn = sqlite3.connect(prof / "profile-state.db")
            p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
            p_conn.execute(
                "INSERT INTO profile_state_documents VALUES ('bots', ?)",
                (
                    json.dumps(
                        [
                            {
                                "id": "bot-home",
                                "name": "Home Bot",
                                "folder": "home-bot",
                                "agent": "codex",
                                "chatSessionId": "home-sid-1",
                            }
                        ]
                    ),
                ),
            )
            p_conn.commit()
            p_conn.close()
            s_conn = sqlite3.connect(root / "agent-session-domain.db")
            s_conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB)")
            s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
            s_conn.execute("INSERT INTO journal_items VALUES (?, ?, ?)", ("home-sid-1", payload, zstd_blob))
            s_conn.execute("INSERT INTO journal_items VALUES (?, ?, ?)", ("home-sid-1", payload, plain_blob))
            s_conn.commit()
            s_conn.close()
            paths = cli.DoctorPaths(
                orca_bin="/nonexistent-orca-bin",
                cleannest_bin="/nonexistent-cleannest-bin",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            dim, findings, vitals = cli._check_home_chat_bloat(paths, lang="en")
            home_findings = [f for f in findings if str(f["id"]).startswith("chat-bloat-")]
            self.assertEqual(dim["status"], "warning")
            self.assertEqual(len(home_findings), 1)
            found = home_findings[0]
            self.assertIn("zstd=", found["evidence"])
            self.assertIn("textBlob=", found["evidence"])
            self.assertIn("stays in history", found["steps"][0])
            self.assertIn("orca bot new-chat --bot home-bot", found["copyCommands"][0]["text"])
            chat = vitals["botChats"][0]
            self.assertGreater(chat["kb"], chat["payloadKb"])
            self.assertGreater(chat["zstdKb"], chat["textBlobKb"])
            self.assertGreater(chat["blobShare"], 0.3)
            serialized = json.dumps({"dim": dim, "findings": findings, "vitals": vitals}, ensure_ascii=False)
            self.assertNotIn(secret, serialized)

    def test_rerun_automation_validates_id_guards_active_runs_and_reruns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            aid = "a6fbc83e-9cdd-4c1c-be11-b488102e1fcb"

            bad = cli.run_fix(paths, "rerun_automation:a6fbc83e", lang="en")
            self.assertFalse(bad["ok"])
            bad2 = cli.run_fix(paths, "rerun_automation:a6fbc83e-9cdd-4c1c-be11-b488102e1fcb;rm", lang="en")
            self.assertFalse(bad2["ok"])

            calls: list[list[str]] = []
            latest_status = {"value": "running"}

            def fake_orca(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                calls.append(args)
                if args[:2] == ["automations", "runs"]:
                    return True, {"runs": [{"status": latest_status["value"], "runNumber": 5}]}, ""
                if args[:2] == ["automations", "run"]:
                    return True, {"run": {"runNumber": 6, "status": "queued"}}, ""
                return False, None, "unexpected"

            with mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca):
                blocked = cli.run_fix(paths, f"rerun_automation:{aid}", lang="en")
            self.assertFalse(blocked["ok"])
            self.assertIn("in progress", blocked["message"])
            self.assertFalse(any(c[:2] == ["automations", "run"] for c in calls))

            calls.clear()
            latest_status["value"] = "dispatch_failed"
            with mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca):
                ok_res = cli.run_fix(paths, f"rerun_automation:{aid}", lang="zh")
            self.assertTrue(ok_res["ok"])
            self.assertIn("#6", ok_res["message"])
            self.assertIn(["automations", "run", "--id", aid, "--json"], calls)

    def test_failed_automation_finding_offers_rerun_fix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            aid = "11111111-2222-4333-8444-555555555555"

            def run_case(run_obj: dict[str, Any]) -> list[dict[str, Any]]:
                def fake_orca(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                    if args[:2] == ["automations", "list"]:
                        return True, {"automations": [{"id": aid, "name": "Daily Summary", "enabled": True, "on": [], "lastRunAt": "2026-12-10T08:00:00Z"}]}, ""
                    if args[:2] == ["automations", "runs"]:
                        return True, {"runs": [run_obj]}, ""
                    return True, {}, ""

                with mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca):
                    _dim, findings, _tele = cli._check_automation_health(paths, lang="en")
                return [f for f in findings if f["id"].startswith("auto-fail-")]

            fail = run_case({"id": "run-1", "runNumber": 5, "status": "dispatch_failed", "error": "Agent process exited with code 1"})
            self.assertEqual(len(fail), 1)
            self.assertEqual(fail[0]["id"], f"auto-fail-{aid}-5")
            self.assertEqual(fail[0]["legacyId"], f"auto-fail-{aid[:8]}-5")
            self.assertFalse(fail[0]["legacyIdAmbiguous"])
            self.assertTrue(fail[0]["fixable"])
            self.assertEqual(fail[0]["fixAction"], f"rerun_automation:{aid}")
            self.assertIn("Run #5", fail[0]["summary"])

            # Cancelled runs (including Orca's "Cancelled before Orca saw it finish." message) must not trigger failure alerts
            self.assertEqual(
                run_case({"id": "run-2", "runNumber": 6, "status": "dispatch_failed", "error": "Cancelled before Orca saw it finish."}),
                [],
            )
            self.assertEqual(
                run_case({"id": "run-3", "runNumber": 7, "status": "cancelled", "error": ""}),
                [],
            )

    def test_group_member_bloat_pi_vs_cloud_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_bloat_fixture(
                Path(td),
                profile_bots=[
                    {"id": "pi-1", "name": "LocalOk", "folder": "local-ok", "agent": "pi", "chatSessionId": "h-pi-1"},
                    {"id": "pi-2", "name": "LocalWarn", "folder": "local-warn", "agent": "pi", "chatSessionId": "h-pi-2"},
                    {"id": "pi-3", "name": "LocalErr", "folder": "local-err", "agent": "pi", "chatSessionId": "h-pi-3"},
                    {"id": "cloud-1", "name": "CloudBot", "folder": "cloud-bot", "agent": "antigravity", "chatSessionId": "h-cl-1"},
                ],
                groups=[
                    (
                        "grp-thresh-01",
                        {
                            "id": "grp-thresh-01",
                            "name": "Threshold Lab",
                            "members": [
                                {"botId": "pi-1", "sessionId": "bot-group-member-pi-ok"},
                                {"botId": "pi-2", "sessionId": "bot-group-member-pi-warn"},
                                {"botId": "pi-3", "sessionId": "bot-group-member-pi-err"},
                                {"botId": "cloud-1", "sessionId": "bot-group-member-cloud-ok"},
                            ],
                        },
                    )
                ],
                journal_items=[
                    ("bot-group-member-pi-ok", 750 * 1024, 0, "PI_OK"),
                    ("bot-group-member-pi-warn", 900 * 1024, 0, "PI_WARN"),
                    ("bot-group-member-pi-err", 1900 * 1024, 0, "PI_ERR"),
                    # 1200 KB is above pi warn (800 KB) but below cloud warn (1500 KB)
                    ("bot-group-member-cloud-ok", 1200 * 1024, 0, "CL_OK"),
                ],
            )
            dim, findings, _ = cli._check_home_chat_bloat(paths, lang="en")
            self.assertEqual(dim["status"], "error")
            # v1.9.1: both pi members live in one room -> one aggregated card
            self.assertEqual(len(findings), 1)
            f = findings[0]
            self.assertEqual(f["id"], "group-chat-bloat-grp-thre")
            self.assertEqual(f["severity"], "error")
            self.assertIn("1 critical · 1 high", f["title"])
            self.assertIn("LocalWarn (pi) high 900 KB", f["evidence"])
            self.assertIn("LocalErr (pi) critical 1.90 MB", f["evidence"])
            self.assertIn("limit 800 KB/1.80 MB", f["evidence"])
            # 1200 KB stays under the cloud warn threshold (1500 KB) -> not flagged
            self.assertNotIn("CloudBot", f["evidence"])
            self.assertEqual(f["groupBloat"]["flaggedCount"], 2)
            self.assertEqual(f["groupBloat"]["totalMembers"], 4)

    def test_group_member_bloat_graceful_degradation_and_case_fallback(self) -> None:
        base_bots = [{"id": "b1", "name": "Alpha", "folder": "alpha", "agent": "antigravity", "chatSessionId": "h1"}]

        # 1. Missing orchestration.db, missing table, empty groups, corrupt JSON, missing output_blob col
        degraded_cases = [
            {"create_orch_db": False},
            {"create_orch_db": True, "include_bot_groups_table": False},
            {"create_orch_db": True, "groups": []},
            {"create_orch_db": True, "groups": [("g-bad", "{not-json"), ("g-empty", {"name": "Empty"})]},
            {
                "create_orch_db": True,
                "include_output_blob_col": False,
                "groups": [("g-noblob", {"id": "g-noblob", "name": "NoBlob", "members": [{"botId": "b1", "sessionId": "bot-group-member-nb1"}]})],
                "journal_items": [("bot-group-member-nb1", 200 * 1024, 0, "OK")],
            },
        ]
        for cfg in degraded_cases:
            with self.subTest(cfg=cfg), tempfile.TemporaryDirectory() as td:
                paths = self._setup_group_bloat_fixture(Path(td), profile_bots=base_bots, **cfg)
                dim, findings, vitals = cli._check_home_chat_bloat(paths, lang="en")
                self.assertEqual(dim["id"], "home_chat_bloat")
                self.assertEqual(dim["status"], "warning")
                self.assertEqual(dim["homeChatScan"], "incomplete")
                self.assertEqual(dim["homeChatScanReason"], "missing_live_work")
                self.assertEqual(findings, [])
                self.assertIsNone(vitals["botChats"][0]["liveWork"])
                self.assertIn("botChats", vitals)
                self.assertIn("groupChats", vitals)

        # 2. Orca/orca case fallback when orchestration.db lives under lowercase sibling dir
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_bloat_fixture(
                Path(td),
                profile_bots=base_bots,
                support_subdir="Orca",
                orch_subdir="orca",
                groups=[
                    (
                        "g-case-1",
                        {
                            "id": "g-case-1",
                            "name": "CaseGroup",
                            "members": [{"botId": "b1", "sessionId": "bot-group-member-case-01"}],
                        },
                    )
                ],
                journal_items=[("bot-group-member-case-01", 1700 * 1024, 0, "CASE_SENTINEL")],
            )
            dim, findings, _ = cli._check_home_chat_bloat(paths, lang="en")
            self.assertEqual(dim["status"], "warning")
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["id"], "group-chat-bloat-g-case-1")

    def test_group_member_bloat_bilingual_and_full_audit_schema(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_bloat_fixture(
                Path(td),
                profile_bots=[
                    {
                        "id": "b-main",
                        "name": "CoordBot",
                        "folder": "bot",
                        "agent": "antigravity",
                        "chatSessionId": "home-main-1",
                    }
                ],
                groups=[
                    (
                        "grp33333-cccc-0000-0000-000000000000",
                        {
                            "id": "grp33333-cccc-0000-0000-000000000000",
                            "name": "Ops Briefing",
                            "members": [{"botId": "b-main", "sessionId": "bot-group-member-demo0001"}],
                        },
                    )
                ],
                journal_items=[
                    ("home-main-1", 120 * 1024, 0, "HOME_SAFE"),
                    ("bot-group-member-demo0001", 1720 * 1024, 700 * 1024, "GROUP_PRIVATE_TEXT"),
                ],
            )
            snap_zh = cli.run_audit(paths, lang="zh", include_fleet=False)
            snap_en = cli.run_audit(paths, lang="en", include_fleet=False)

            for snap in (snap_zh, snap_en):
                self.assertEqual(snap["summary"]["totalDimensions"], 7)
                self.assertEqual(len(snap["dimensions"]), 7)
                chat = next(d for d in snap["dimensions"] if d["id"] == "home_chat_bloat")
                self.assertEqual(chat["homeChatScan"], "incomplete")
                self.assertEqual(chat["homeChatScanReason"], "missing_live_work")
                self.assertNotEqual(chat["status"], "ok")
                self.assertEqual(len(snap["telemetry"]["botChats"]), 1)
                self.assertEqual(snap["telemetry"]["botChats"][0]["name"], "CoordBot")
                self.assertEqual(len(snap["telemetry"]["groupChats"]), 1)
                self.assertEqual(snap["telemetry"]["groupChats"][0]["groupName"], "Ops Briefing")

            f_zh = next(f for f in snap_zh["findings"] if f["id"] == "group-chat-bloat-grp33333")
            self.assertIn("Ops Briefing", f_zh["title"])
            self.assertEqual(f_zh["groupBloat"]["members"][0]["botName"], "CoordBot")
            self.assertIn("移出群聊再重新加回", f_zh["evidence"])
            self.assertIn("0 KB 新会话", f_zh["evidence"])
            self.assertIn("--chat new", f_zh["evidence"])

            f_en = next(f for f in snap_en["findings"] if f["id"] == "group-chat-bloat-grp33333")
            self.assertIn("Ops Briefing", f_en["title"])
            self.assertEqual(f_en["groupBloat"]["members"][0]["botName"], "CoordBot")
            self.assertIn("Remove the bot(s) from the group in Group Settings", f_en["evidence"])
            self.assertIn("0 KB", f_en["evidence"])
            self.assertIn("--chat new", f_en["evidence"])

            combined = json.dumps({"zh": snap_zh, "en": snap_en}, ensure_ascii=False)
            self.assertNotIn("GROUP_PRIVATE_TEXT", combined)
            self.assertNotIn("HOME_SAFE", combined)

    def _setup_frozen_group_fixture(
        self,
        root: Path,
        *,
        group_name: str,
        msg_records: list[tuple[str, dict[str, Any]]],
    ) -> cli.DoctorPaths:
        support_dir = root / "Orca"
        prof_dir = support_dir / "profiles" / "local-default"
        prof_dir.mkdir(parents=True, exist_ok=True)

        p_conn = sqlite3.connect(str(prof_dir / "profile-state.db"))
        p_conn.execute(
            "CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT, revision INTEGER, updated_at INTEGER, content_hash TEXT)"
        )
        p_conn.execute(
            "INSERT INTO profile_state_documents(domain, payload, revision, updated_at, content_hash) VALUES ('bots', '[]', 1, 0, 'h')"
        )
        p_conn.commit()
        p_conn.close()

        s_conn = sqlite3.connect(str(support_dir / "agent-session-domain.db"))
        s_conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT)")
        s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
        s_conn.commit()
        s_conn.close()

        o_conn = sqlite3.connect(str(support_dir / "orchestration.db"))
        o_conn.execute("CREATE TABLE bot_groups (id TEXT PRIMARY KEY, record TEXT NOT NULL)")
        o_conn.execute(
            "CREATE TABLE bot_group_messages (sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, group_id TEXT NOT NULL, record TEXT NOT NULL)"
        )
        o_conn.execute(
            "INSERT INTO bot_groups(id, record) VALUES (?, ?)",
            (
                "grp99999-aaaa-0000-0000-000000000000",
                json.dumps(
                    {
                        "id": "grp99999-aaaa-0000-0000-000000000000",
                        "name": group_name,
                        "members": [],
                        "formerSessionIds": ["bot-group-member-old001"],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        for mid, rec in msg_records:
            o_conn.execute(
                "INSERT INTO bot_group_messages(id, group_id, record) VALUES (?, ?, ?)",
                (mid, "grp99999-aaaa-0000-0000-000000000000", json.dumps(rec, ensure_ascii=False)),
            )
        o_conn.commit()
        o_conn.close()

        return cli.DoctorPaths(
            orca_bin="/usr/bin/false",
            cleannest_bin="/nonexistent",
            orca_support_dir=support_dir,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "config.toml",
            cleannest_metrics_db=root / "cleannest.sqlite3",
        )

    def test_group_frozen_payload_audit_and_anonymized_issue_draft(self) -> None:
        heavy_blob = "X" * (1100 * 1024)
        secret_sentinel = "CONFIDENTIAL_CHAT_LINE_DO_NOT_LEAK"
        records = [
            (
                f"m-{i}",
                {
                    "id": f"m-{i}",
                    "groupId": "grp99999-aaaa-0000-0000-000000000000",
                    "text": secret_sentinel,
                    "turns": [
                        {
                            "sessionId": "bot-group-member-old001",
                            "botName": "SecretBotName",
                            "reply": f"Reply {secret_sentinel}",
                            "frozenItems": [{"itemId": f"item-{i}", "body": {"kind": "tool", "output": heavy_blob}}]
                            if i < 4
                            else [],
                        }
                    ],
                },
            )
            for i in range(4)
        ]
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_frozen_group_fixture(Path(td), group_name="SecretWatermelonRoom", msg_records=records)
            # Pin the verified release so this case stays an error on hosts running a newer Orca.
            with mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.305"):
                findings, details = cli._check_group_frozen_payload_bloat(paths, lang="zh")
            self.assertEqual(len(findings), 1)
            f = findings[0]
            self.assertEqual(f["severity"], "error")
            self.assertFalse(f["fixable"])
            self.assertIsNone(f["fixAction"])
            self.assertNotIn("offlineAction", f)
            self.assertEqual(f["groupKey"], "group-frozen-bloat")
            self.assertIn("BridgeReplyUndeliverableError", f["evidence"])
            draft = f["issueDraft"]
            self.assertIsNotNone(draft)
            draft_txt = json.dumps(draft, ensure_ascii=False)
            self.assertNotIn("SecretWatermelonRoom", draft_txt)
            self.assertNotIn("SecretBotName", draft_txt)
            self.assertNotIn(secret_sentinel, draft_txt)
            self.assertNotIn(secret_sentinel, json.dumps({"f": findings, "d": details}, ensure_ascii=False))

    def test_group_frozen_payload_warning_tier(self) -> None:
        # Heavy frozenItems only on an older "load earlier" page: Mobile opens, scrolling back may fail -> warning
        def build(blob_kb: int) -> list[tuple[str, dict[str, Any]]]:
            return [
                (
                    "m-old-frozen",
                    {
                        "id": "m-old-frozen",
                        "groupId": "grp99999-aaaa-0000-0000-000000000000",
                        "text": "old",
                        "turns": [{"sessionId": "bot-group-member-old001", "frozenItems": [{"body": "W" * (blob_kb * 1024)}]}],
                    },
                )
            ] + [
                (
                    f"m-new-{i}",
                    {
                        "id": f"m-new-{i}",
                        "groupId": "grp99999-aaaa-0000-0000-000000000000",
                        "text": "hi",
                        "turns": [],
                    },
                )
                for i in range(41)
            ]

        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_frozen_group_fixture(Path(td), group_name="WarnGroup", msg_records=build(4300))
            with mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.305"):
                findings, _ = cli._check_group_frozen_payload_bloat(paths, lang="en")
            self.assertEqual(len(findings), 1)
            f = findings[0]
            self.assertEqual(f["severity"], "warning")
            self.assertEqual(f["groupKey"], "group-frozen-page-bloat")
            self.assertFalse(f["fixable"])
            self.assertNotIn("offlineAction", f)
            self.assertIn("exceeds 4 MiB", f["title"])
            self.assertGreaterEqual(f["metric"]["currentKb"], 4096.0)
            # Title number must match the meter (no "over limit" claim below the limit)
            self.assertGreaterEqual(f["metric"]["currentKb"], f["metric"]["limitKb"])

        # Total snapshot weight alone (older page 2.9 MiB below the 4 MiB Mobile limit) is a detail line, not a finding
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_frozen_group_fixture(Path(td), group_name="WarnGroup", msg_records=build(2900))
            findings, details = cli._check_group_frozen_payload_bloat(paths, lang="en")
            self.assertEqual(findings, [])
            self.assertTrue(details)

        # First-screen frozen payload at 2.7 MiB (below 3 MiB warn / 4 MiB limit) is not a false alarm
        with tempfile.TemporaryDirectory() as td:
            first_screen_ok = [
                (
                    f"m-fs-{i}",
                    {
                        "id": f"m-fs-{i}",
                        "groupId": "grp99999-aaaa-0000-0000-000000000000",
                        "text": "ok",
                        "turns": [{"sessionId": "bot-group-member-old001", "frozenItems": [{"body": "W" * (900 * 1024)}]}],
                    },
                )
                for i in range(3)
            ]
            paths = self._setup_frozen_group_fixture(Path(td), group_name="OkFirstScreen", msg_records=first_screen_ok)
            findings, details = cli._check_group_frozen_payload_bloat(paths, lang="en")
            self.assertEqual(findings, [])
            self.assertTrue(details)

    def test_group_frozen_first_screen_self_heal_and_version_gate(self) -> None:
        # 5 heavy frozen messages at the old end of the first screen: a few new messages push them off screen
        records: list[tuple[str, dict[str, Any]]] = []
        for i in range(5):
            records.append(
                (
                    f"m-heavy-{i}",
                    {
                        "id": f"m-heavy-{i}",
                        "groupId": "grp99999-aaaa-0000-0000-000000000000",
                        "text": "x",
                        "turns": [
                            {
                                "sessionId": "bot-group-member-old001",
                                "operationId": f"179699583684{i}-bd71ab2d7ebe7b43a8378270e1c6567c",
                                "frozenItems": [{"body": "F" * (900 * 1024)}],
                            }
                        ],
                    },
                )
            )
        records += [
            (
                f"m-{i}",
                {"id": f"m-{i}", "groupId": "grp99999-aaaa-0000-0000-000000000000", "text": "hi", "turns": []},
            )
            for i in range(25)
        ]
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_frozen_group_fixture(Path(td), group_name="HealGroup", msg_records=records)
            with mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.305"):
                findings, _ = cli._check_group_frozen_payload_bloat(paths, lang="zh")
            self.assertEqual(len(findings), 1)
            f = findings[0]
            self.assertEqual(f["severity"], "error")
            self.assertEqual(f["groupKey"], "group-frozen-bloat")
            self.assertIn("超手机端 4 MiB 上限", f["title"])
            joined = "\n".join(f["steps"])
            self.assertIn("继续聊约", joined)
            self.assertIn("HealGroup", joined)
            self.assertIn("别再移出", joined)
            self.assertIn("自动恢复", f["hint"])

            # Adding an older-page-only bloated group in the same scan keeps its groupKey separate
            o_conn = sqlite3.connect(str(paths.orca_support_dir / "orchestration.db"))
            o_conn.execute(
                "INSERT INTO bot_groups(id, record) VALUES (?, ?)",
                (
                    "grp88888-bbbb-0000-0000-000000000000",
                    json.dumps(
                        {
                            "id": "grp88888-bbbb-0000-0000-000000000000",
                            "name": "PageOnlyGroup",
                            "members": [],
                            "formerSessionIds": ["bot-group-member-old002"],
                        }
                    ),
                ),
            )
            o_conn.execute(
                "INSERT INTO bot_group_messages(id, group_id, record) VALUES (?, ?, ?)",
                (
                    "p-old-0",
                    "grp88888-bbbb-0000-0000-000000000000",
                    json.dumps(
                        {
                            "id": "p-old-0",
                            "groupId": "grp88888-bbbb-0000-0000-000000000000",
                            "text": "old",
                            "turns": [{"sessionId": "bot-group-member-old002", "frozenItems": [{"body": "W" * (4300 * 1024)}]}],
                        }
                    ),
                ),
            )
            for idx in range(41):
                o_conn.execute(
                    "INSERT INTO bot_group_messages(id, group_id, record) VALUES (?, ?, ?)",
                    (
                        f"p-new-{idx}",
                        "grp88888-bbbb-0000-0000-000000000000",
                        json.dumps({"id": f"p-new-{idx}", "groupId": "grp88888-bbbb-0000-0000-000000000000", "text": "ok", "turns": []}),
                    ),
                )
            o_conn.commit()
            o_conn.close()
            with mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.305"):
                mixed_findings, _ = cli._check_group_frozen_payload_bloat(paths, lang="zh")
            by_group_id = {x["id"]: x for x in mixed_findings}
            self.assertEqual(by_group_id["group-frozen-bloat-grp99999"]["groupKey"], "group-frozen-bloat")
            self.assertEqual(by_group_id["group-frozen-bloat-grp88888"]["groupKey"], "group-frozen-page-bloat")
            self.assertEqual(by_group_id["group-frozen-bloat-grp88888"]["severity"], "warning")

            # Newer Orca than Doctor verified: soften to warning and say so
            with mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.400"):
                findings_new, _ = cli._check_group_frozen_payload_bloat(paths, lang="zh")
            self.assertEqual(findings_new[0]["severity"], "warning")
            self.assertIn("1.4.400", findings_new[0]["steps"][0])

    def test_orca_version_gate_compare(self) -> None:
        self.assertFalse(cli._orca_newer_than_verified("1.4.305", "1.4.305"))
        self.assertFalse(cli._orca_newer_than_verified("1.4.299", "1.4.305"))
        self.assertTrue(cli._orca_newer_than_verified("1.4.306", "1.4.305"))
        self.assertTrue(cli._orca_newer_than_verified("1.5", "1.4.305"))
        self.assertFalse(cli._orca_newer_than_verified("unknown", "1.4.305"))

    def _setup_member_freeze_fixture(
        self,
        root: Path,
        *,
        member_turns_at: list[int],
        total_msgs: int,
        per_turn_kb: int,
        prior_frozen_kb: int = 0,
    ) -> cli.DoctorPaths:
        """One group, one bloated member whose turns sit at the given message indexes (0 = oldest)."""
        sup = root / "Orca"
        prof = sup / "profiles" / "local-default"
        prof.mkdir(parents=True, exist_ok=True)
        p_conn = sqlite3.connect(prof / "profile-state.db")
        p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        p_conn.execute("CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)")
        p_conn.execute(
            "INSERT INTO profile_state_documents (domain, payload) VALUES ('bots', ?)",
            (json.dumps([{"id": "b-heavy", "name": "HeavyBot", "folder": "heavy", "agent": "antigravity", "chatSessionId": "h-1"}]),),
        )
        p_conn.commit()
        p_conn.close()

        sid = "bot-group-member-heavy-0001"
        gid = "grpfreez-aaaa-0000-0000-000000000000"
        s_conn = sqlite3.connect(sup / "agent-session-domain.db")
        s_conn.execute(
            "CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB, turn_id TEXT, turn_item_id TEXT)"
        )
        s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
        ops = {}
        for idx in member_turns_at:
            op = f"{1796995800000 + idx}-{idx:032x}"
            ops[idx] = op
            s_conn.execute(
                "INSERT INTO journal_items VALUES (?, ?, ?, ?, ?)",
                (sid, '{"text":"' + "p" * (per_turn_kb * 1024) + '"}', b"", f"p:x:prompt%3A{op}", None),
            )
        s_conn.commit()
        s_conn.close()

        o_conn = sqlite3.connect(sup / "orchestration.db")
        o_conn.execute("CREATE TABLE bot_groups (id TEXT PRIMARY KEY, record TEXT)")
        o_conn.execute(
            "CREATE TABLE bot_group_messages (sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT, group_id TEXT, record TEXT)"
        )
        o_conn.execute(
            "INSERT INTO bot_groups VALUES (?, ?)",
            (gid, json.dumps({"id": gid, "name": "FreezeRoom", "members": [{"botId": "b-heavy", "sessionId": sid}]})),
        )
        for i in range(total_msgs):
            turns = []
            if i in ops:
                turns.append({"sessionId": sid, "operationId": ops[i], "reply": "ok"})
            if prior_frozen_kb and i >= total_msgs - 3:
                turns.append(
                    {
                        "sessionId": "bot-group-member-gone",
                        "operationId": f"{1796990000000 + i}-{i:032x}",
                        "revoked": True,
                        "frozenItems": [{"body": "Z" * (prior_frozen_kb * 1024 // 3)}],
                    }
                )
            o_conn.execute(
                "INSERT INTO bot_group_messages(id, group_id, record) VALUES (?, ?, ?)",
                (f"m-{i}", gid, json.dumps({"id": f"m-{i}", "groupId": gid, "text": "t", "turns": turns})),
            )
        o_conn.commit()
        o_conn.close()
        return cli.DoctorPaths(
            orca_bin="/nonexistent-orca-bin",
            cleannest_bin="/nonexistent-cleannest-bin",
            orca_support_dir=sup,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "missing.toml",
            cleannest_metrics_db=root / "missing.sqlite3",
        )

    def test_group_member_bloat_never_advises_removal_that_would_break_mobile(self) -> None:
        # 20 heavy turns (~90 KB each, ~1.8 MiB) all inside the newest 40 messages -> removal would overflow Mobile
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_member_freeze_fixture(
                Path(td), member_turns_at=list(range(40, 60)), total_msgs=60, per_turn_kb=90
            )
            _dim, findings, _ = cli._check_home_chat_bloat(paths, lang="zh")
            f = next(x for x in findings if x["id"].startswith("group-chat-bloat-"))
            self.assertEqual(f["freezeCheck"]["state"], "unsafe")
            self.assertTrue(f["groupKey"].startswith("group-chat-bloat-freeze-risk"))
            # Exactly one red do-not-remove instruction, on the card hint; 0-schedule room omits schedule migration
            self.assertEqual(f["hint"].count("别移出单个 Bot"), 1)
            self.assertNotIn("先迁走群内定时", f["hint"])
            self.assertIn("建新群拉同批 Bot", f["hint"])
            self.assertGreaterEqual(f["freezeCheck"]["projectedKb"], cli.GROUP_FREEZE_SAFE_LAST40_KB)
            joined = "\n".join(f["steps"])
            self.assertIn("别移出", joined)
            self.assertIn("新建群组", joined)
            self.assertNotIn("移出再加回", joined)
            self.assertNotIn("移出群聊再重新加回", f["evidence"])

    def test_group_member_bloat_advises_removal_when_turns_are_off_screen(self) -> None:
        # Same heavy session, but every turn is older than the newest 40 messages -> freezing cannot reach Mobile
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_member_freeze_fixture(
                Path(td), member_turns_at=list(range(0, 20)), total_msgs=80, per_turn_kb=90
            )
            _dim, findings, _ = cli._check_home_chat_bloat(paths, lang="zh")
            f = next(x for x in findings if x["id"].startswith("group-chat-bloat-"))
            self.assertEqual(f["freezeCheck"]["state"], "safe")
            self.assertTrue(f["groupKey"].startswith("group-chat-bloat:"))
            self.assertIn("移出「HeavyBot」再加回", f["steps"][0])
            self.assertIn("安全", f["steps"][0])

    def test_group_member_bloat_blocks_removal_when_room_already_overflows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_member_freeze_fixture(
                Path(td), member_turns_at=list(range(0, 20)), total_msgs=80, per_turn_kb=90, prior_frozen_kb=4400
            )
            _dim, findings, _ = cli._check_home_chat_bloat(paths, lang="en")
            f = next(x for x in findings if x["id"].startswith("group-chat-bloat-"))
            self.assertEqual(f["freezeCheck"]["state"], "unsafe")
            self.assertIn("do not remove", f["steps"][0])
            self.assertIn("4.40 MB", f["steps"][0])
            frozen = [x for x in findings if x["id"].startswith("group-frozen-bloat-")]
            self.assertEqual(len(frozen), 1)

    def test_group_member_bloat_cross_scans_in_group_schedules(self) -> None:
        aid_a = "05a2b06d-5981-4d24-87e5-331ed2c950a4"
        aid_b = "77cc31f0-aaaa-4d24-87e5-331ed2c950a4"
        aid_c = "99dd52e1-bbbb-4d24-87e5-331ed2c950a4"
        with tempfile.TemporaryDirectory() as td:
            paths = self._setup_group_bloat_fixture(
                Path(td),
                profile_bots=[
                    {"id": "b1", "name": "ToolBot", "folder": "tool-bot", "agent": "antigravity", "chatSessionId": "h1"},
                    {"id": "b2", "name": "HeavyBot", "folder": "heavy-bot", "agent": "antigravity", "chatSessionId": "h2"},
                    {"id": "b3", "name": "MultiBot", "folder": "multi-bot", "agent": "antigravity", "chatSessionId": "h3"},
                ],
                groups=[
                    (
                        "grpsched-aaaa-1111-2222-333333333333",
                        {
                            "id": "grpsched-aaaa-1111-2222-333333333333",
                            "name": "Schedule Room",
                            "members": [{"botId": "b1", "sessionId": "bot-group-member-tool-0001"}],
                        },
                    ),
                    (
                        "grpplain-bbbb-1111-2222-333333333333",
                        {
                            "id": "grpplain-bbbb-1111-2222-333333333333",
                            "name": "Plain Room",
                            "members": [{"botId": "b2", "sessionId": "bot-group-member-heavy-0002"}],
                        },
                    ),
                    (
                        "grpmulti-cccc-1111-2222-333333333333",
                        {
                            "id": "grpmulti-cccc-1111-2222-333333333333",
                            "name": "Multi Room",
                            "members": [{"botId": "b3", "sessionId": "bot-group-member-multi-0003"}],
                        },
                    ),
                ],
                journal_items=[
                    # 6700 KB session with a 4700 KB tool blob -> 70% tool output share
                    ("bot-group-member-tool-0001", 6700 * 1024, 4700 * 1024, "TOOL_SECRET"),
                    ("bot-group-member-heavy-0002", 2000 * 1024, 0, "HEAVY_SECRET"),
                    ("bot-group-member-multi-0003", 1600 * 1024, 0, "MULTI_SECRET"),
                ],
            )
            autos_payload = {
                "automations": [
                    {
                        "id": aid_a,
                        "name": "Daily Report " + "sk-" + "abcdef1234567890zz",
                        "enabled": True,
                        "bot": {"runsIn": "chat", "chat": {"sessionId": "bot-group-member-tool-0001", "title": "Schedule Room"}},
                    },
                    {
                        "id": aid_b,
                        "name": "Multi Watch One",
                        "enabled": True,
                        "bot": {"runsIn": "chat", "chat": {"sessionId": "bot-group-member-multi-0003"}},
                    },
                    {
                        "id": aid_c,
                        "name": "Multi Watch Two",
                        "enabled": True,
                        "bot": {"runsIn": "chat", "chat": {"sessionId": "bot-group-member-multi-0003"}},
                    },
                    {
                        "id": "77777777-1111-4d24-87e5-331ed2c950a4",
                        "name": "Already moved off group",
                        "enabled": True,
                        "bot": {"runsIn": "new", "chat": {"sessionId": "bot-group-member-tool-0001"}},
                    },
                    {
                        "id": "99999999-1111-4d24-87e5-331ed2c950a4",
                        "name": "Disabled one",
                        "enabled": False,
                        "bot": {"runsIn": "chat", "chat": {"sessionId": "bot-group-member-tool-0001"}},
                    },
                    {
                        "id": "88888888-1111-4d24-87e5-331ed2c950a4",
                        "name": "Home chat one",
                        "enabled": True,
                        "bot": {"runsIn": "chat", "chat": {"sessionId": "h1"}},
                    },
                ]
            }

            def fake(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                if args[:2] == ["automations", "list"]:
                    return True, autos_payload, ""
                return False, None, "unexpected"

            with mock.patch.object(cli, "_run_orca_json", side_effect=fake):
                _dim, findings, _vitals = cli._check_home_chat_bloat(paths, lang="zh")
                _dim_en, findings_en, _vitals_en = cli._check_home_chat_bloat(paths, lang="en")

            self.assertEqual(len(findings), 3)
            by_name = {f["groupBloat"]["groupName"]: f for f in findings}
            sched = by_name["Schedule Room"]
            plain = by_name["Plain Room"]
            multi = by_name["Multi Room"]

            # Dark-mine detection: 1 enabled in-group schedule, redacted name, short id
            self.assertEqual(sched["groupBloat"]["automations"], [
                {"id": aid_a, "shortId": "05a2b06d", "name": "Daily Report <REDACTED>"},
            ])
            self.assertIn("群内定时 1 条", sched["evidence"])
            self.assertIn("05a2b06d", sched["evidence"])
            self.assertIn("直接删旧群会断流", sched["evidence"])
            self.assertNotIn("sk-abcdef", sched["evidence"])
            # Single bound automation -> allowlisted self-heal action + real command, no <id> placeholder
            self.assertTrue(sched["fixable"])
            self.assertEqual(sched["fixAction"], f"move_automation_runs_in:{aid_a}")
            self.assertEqual(sched["fixLabel"], "迁走群内定时")
            self.assertIn(f"迁走群内定时：orca automations edit {aid_a} --runs-in new", "\n".join(sched["steps"]))
            self.assertIn("【Schedule Room】新建群拉 1 人：ToolBot", sched["copyCommands"][0]["text"])
            self.assertIn("需先迁定时（1）：", sched["copyCommands"][0]["text"])
            self.assertIn(f"orca automations edit {aid_a} --runs-in new", sched["copyCommands"][0]["text"])
            self.assertNotIn("<id>", "\n".join(sched["steps"]))
            # Tool output share surfaces in the main view (blob is part of the session total)
            self.assertEqual(sched["groupBloat"]["members"][0]["blobPct"], 70)
            self.assertIn("工具占 70%", sched["evidence"])

            # >= 2 bound schedules -> no single fix action, but a copy-all move-commands button
            self.assertEqual([a["shortId"] for a in multi["groupBloat"]["automations"]], ["77cc31f0", "99dd52e1"])
            self.assertFalse(multi["fixable"])
            self.assertIsNone(multi["fixAction"])
            self.assertEqual(len(multi["copyCommands"]), 2)
            self.assertEqual(multi["copyCommands"][1]["label"], "复制全部迁移定时命令")
            self.assertEqual(
                multi["copyCommands"][1]["text"],
                f"orca automations edit {aid_b} --runs-in new\norca automations edit {aid_c} --runs-in new",
            )
            multi_steps = "\n".join(multi["steps"])
            self.assertIn(f"orca automations edit {aid_b} --runs-in new", multi_steps)
            self.assertIn(f"orca automations edit {aid_c} --runs-in new", multi_steps)
            self.assertNotIn("<id>", multi_steps)

            # No bound schedule -> explicit zero note, no fix action, and the minimal swap list never mentions schedules
            self.assertIn("0 群内定时", plain["evidence"])
            self.assertEqual(plain["groupBloat"]["automations"], [])
            self.assertEqual(plain["groupBloat"]["memberNames"], ["HeavyBot"])
            self.assertFalse(plain["fixable"])
            self.assertIsNone(plain["fixAction"])
            plain_swap = plain["copyCommands"][0]["text"]
            self.assertEqual(plain_swap, "【Plain Room】新建群拉 1 人：HeavyBot")
            self.assertNotIn("定时", plain_swap)
            self.assertNotIn("迁走群内定时", "\n".join(plain["steps"]))
            plain_swap_en = next(f for f in findings_en if f["groupBloat"]["groupName"] == "Plain Room")["copyCommands"][0]["text"]
            self.assertEqual(plain_swap_en, "[Plain Room] New group (1 bot): HeavyBot")
            self.assertNotIn("schedule", plain_swap_en.lower())
            sched_en = next(f for f in findings_en if f["groupBloat"]["groupName"] == "Schedule Room")
            self.assertIn("1 in-group schedule:", sched_en["evidence"])
            self.assertNotIn("schedule(s)", sched_en["evidence"])
            multi_en = next(f for f in findings_en if f["groupBloat"]["groupName"] == "Multi Room")
            self.assertIn("2 in-group schedules:", multi_en["evidence"])

            serialized = json.dumps(findings, ensure_ascii=False)
            self.assertNotIn("TOOL_SECRET", serialized)
            self.assertNotIn("HEAVY_SECRET", serialized)
            self.assertNotIn("MULTI_SECRET", serialized)

    def test_blob_pct_divides_by_total_without_double_counting(self) -> None:
        # Regression: the denominator must be the session total, never total + blob again
        self.assertEqual(cli._blob_pct(3000, 2000), 67)
        self.assertNotEqual(cli._blob_pct(3000, 2000), 40)
        self.assertEqual(cli._blob_pct(35377, 24723), 70)
        self.assertEqual(cli._blob_pct(0, 0), 0)
        self.assertEqual(cli._blob_pct(100, 300), 100)  # clamped to 0-100
        self.assertEqual(cli._blob_pct(1000, 0), 0)

    def test_move_automation_runs_in_fix_moves_group_schedule(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            aid = "05a2b06d-5981-4d24-87e5-331ed2c950a4"
            sid = "bot-group-member-278a7ff2-727a-4519-90ee-fff3e98f5e50"

            # Short ids and junk targets fail closed
            self.assertFalse(cli.run_fix(paths, "move_automation_runs_in:05a2b06d", lang="en")["ok"])
            self.assertFalse(cli.run_fix(paths, "move_automation_runs_in:", lang="en")["ok"])

            def show_fake(auto):
                def fake(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                    if args[:2] == ["automations", "show"]:
                        return True, {"automation": auto}, ""
                    return False, None, "unexpected"
                return fake

            bound_auto = {"id": aid, "name": "Daily Report", "enabled": True,
                          "bot": {"runsIn": "chat", "chat": {"sessionId": sid}}}
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_fake(bound_auto)), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, "{}", "")) as run_cmd:
                res = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="zh")
            self.assertTrue(res["ok"])
            self.assertIn("迁到新会话", res["message"])
            edit_args = run_cmd.call_args[0][0]
            self.assertEqual(edit_args[:3], ["orca", "automations", "edit"])
            self.assertIn("--runs-in", edit_args)
            self.assertEqual(edit_args[edit_args.index("--runs-in") + 1], "new")

            # Not bound to a group member session -> fail closed
            home_auto = {"id": aid, "name": "Home", "enabled": True,
                         "bot": {"runsIn": "chat", "chat": {"sessionId": "home-chat-1"}}}
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_fake(home_auto)), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, "{}", "")) as run_cmd:
                res = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="en")
            self.assertFalse(res["ok"])
            self.assertEqual(run_cmd.call_count, 0)

            # Already running in a new session -> idempotent success
            moved_auto = {"id": aid, "name": "Daily Report", "enabled": True,
                          "bot": {"runsIn": "new", "chat": {"sessionId": sid}}}
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_fake(moved_auto)):
                res = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="zh")
            self.assertTrue(res["ok"])
            self.assertIn("已在新会话", res["message"])

            # Edit failure keeps the card actionable with the full command and no truncated ellipsis
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_fake(bound_auto)), \
                 mock.patch.object(cli, "_run_cmd", return_value=(1, "", "boom")):
                res = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="zh")
            self.assertFalse(res["ok"])
            self.assertIn(f"orca automations edit {aid} --runs-in new", res["message"])

            # JSON envelope {"ok": false} also fails closed even when rc == 0
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_fake(bound_auto)), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, '{"ok": false, "error": {"message": "denied"}}', "")):
                res = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="en")
            self.assertFalse(res["ok"])
            self.assertIn("denied", res["message"])
            self.assertIn(f"orca automations edit {aid} --runs-in new", res["message"])

    def test_move_group_automations_batch_fix_guards_and_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            a1 = "11111111-5981-4d24-87e5-331ed2c950a4"
            a2 = "22222222-5981-4d24-87e5-331ed2c950a4"
            a3 = "33333333-5981-4d24-87e5-331ed2c950a4"
            sid1 = "bot-group-member-aaaa1111-727a-4519-90ee-fff3e98f5e50"
            sid2 = "bot-group-member-bbbb2222-727a-4519-90ee-fff3e98f5e50"

            # Reject invalid, empty, duplicate, and over-limit targets before calling CLI
            self.assertFalse(cli.run_fix(paths, "move_group_automations:", lang="en")["ok"])
            self.assertFalse(cli.run_fix(paths, f"move_group_automations:{a1},bad-id", lang="en")["ok"])
            self.assertFalse(cli.run_fix(paths, f"move_group_automations:{a1},{a1}", lang="en")["ok"])
            too_many = ",".join(f"000000{i:02d}-5981-4d24-87e5-331ed2c950a4" for i in range(21))
            self.assertFalse(cli.run_fix(paths, f"move_group_automations:{too_many}", lang="en")["ok"])

            autos_map = {
                a1: {"id": a1, "name": "Job One", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": sid1}}},
                a2: {"id": a2, "name": "Job Two", "enabled": True, "bot": {"runsIn": "new", "chat": {"sessionId": sid2}}},
                a3: {"id": a3, "name": "Job Three", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": sid2}}},
            }

            def show_map(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                if args[:2] == ["automations", "show"] and "--id" in args:
                    aid = args[args.index("--id") + 1]
                    if aid in autos_map:
                        return True, {"automation": autos_map[aid]}, ""
                return False, None, "not found"

            # Happy path: moves chat-bound items and skips already-new item idempotently
            with mock.patch.object(cli, "_run_orca_json", side_effect=show_map), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, '{"ok": true}', "")) as run_cmd:
                res = cli.run_fix(paths, f"move_group_automations:{a1},{a2},{a3}", lang="zh")
            self.assertTrue(res["ok"])
            self.assertEqual(res["movedCount"], 2)
            self.assertEqual(res["alreadyNewCount"], 1)
            self.assertEqual(res["movedIds"], [a1, a3])
            self.assertEqual(run_cmd.call_count, 2)
            self.assertIn("已安全迁走 2 个群内定时", res["message"])

            # Preflight rejection: one non-group-member automation aborts the entire batch with 0 edits
            autos_bad = {
                **autos_map,
                a3: {"id": a3, "name": "Home Job", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": "home-chat-9"}}},
            }

            def show_bad(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                aid = args[args.index("--id") + 1]
                return True, {"automation": autos_bad[aid]}, ""

            with mock.patch.object(cli, "_run_orca_json", side_effect=show_bad), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, '{"ok": true}', "")) as run_cmd:
                res = cli.run_fix(paths, f"move_group_automations:{a1},{a3}", lang="en")
            self.assertFalse(res["ok"])
            self.assertEqual(run_cmd.call_count, 0)

            # Partial failure: fail closed immediately on second edit and report progress truthfully
            autos_three = {
                a1: {"id": a1, "name": "Job One", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": sid1}}},
                a2: {"id": a2, "name": "Job Two", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": sid2}}},
                a3: {"id": a3, "name": "Job Three", "enabled": True, "bot": {"runsIn": "chat", "chat": {"sessionId": sid2}}},
            }

            def show_three(_paths: cli.DoctorPaths, args: list[str], timeout: int = 12):
                aid = args[args.index("--id") + 1]
                return True, {"automation": autos_three[aid]}, ""

            with mock.patch.object(cli, "_run_orca_json", side_effect=show_three), \
                 mock.patch.object(cli, "_run_cmd", side_effect=[(0, '{"ok": true}', ""), (1, "", "rate limit")]) as run_cmd:
                res = cli.run_fix(paths, f"move_group_automations:{a1},{a2},{a3}", lang="zh")
            self.assertFalse(res["ok"])
            self.assertEqual(run_cmd.call_count, 2)  # stopped before a3
            self.assertEqual(res["movedCount"], 1)
            self.assertEqual(res["movedIds"], [a1])
            self.assertEqual(res["failedId"], a2)
            self.assertIn("已安全迁移 1 个", res["message"])
            self.assertIn(f"orca automations edit {a2} --runs-in new", res["message"])

    def test_cli_strictly_readonly_for_orca_sqlite(self) -> None:
        src_path = Path(cli.__file__)
        src = src_path.read_text(encoding="utf-8")
        # Every sqlite3.connect call inside the CLI runtime must be a read-only ?mode=ro URI
        connect_lines = [line.strip() for line in src.splitlines() if "sqlite3.connect(" in line]
        self.assertGreaterEqual(len(connect_lines), 1)
        for line in connect_lines:
            self.assertIn("mode=ro", line, f"Non-readonly sqlite3.connect detected: {line}")
        for forbidden in (
            "UPDATE bot_group_messages",
            "UPDATE profile_state_documents",
            "PRAGMA wal_checkpoint",
            'tell application "Orca" to quit',
            "tune-settings",
            "prune-group-frozen",
            "_write_profile_settings_offline",
            "_prune_group_frozen_offline",
        ):
            self.assertNotIn(forbidden, src)

    def test_collect_orca_usage_stats_readonly_and_excludes_pr_urls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = cli.DoctorPaths(
                orca_bin="orca",
                cleannest_bin="/nonexistent",
                orca_support_dir=root,
                orca_bots_dir=root / "bots",
                codex_config_path=root / "missing.toml",
                cleannest_metrics_db=root / "missing.sqlite3",
            )
            self.assertIsNone(cli._collect_orca_usage_stats(paths, now_ms=1_800_000_000_000))

            stats_file = root / "orca-stats.json"
            stats_file.write_text("{corrupt json", encoding="utf-8")
            self.assertIsNone(cli._collect_orca_usage_stats(paths, now_ms=1_800_000_000_000))

            first_ms = 1_796_577_261_602
            now_ms = first_ms + int(5.15 * 86_400_000)
            stats_file.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "aggregates": {
                            "totalAgentsSpawned": 2628,
                            "totalPRsCreated": 23,
                            "totalAgentTimeMs": 2_644_029_729,
                            "countedPRs": ["https://github.com/private-org/secret-repo/pull/99"],
                            "firstEventAt": first_ms,
                        },
                    }
                ),
                encoding="utf-8",
            )
            res = cli._collect_orca_usage_stats(paths, now_ms=now_ms)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertEqual(res["humanDays"], 5.15)
            self.assertEqual(res["agentDays"], 30.6)
            self.assertEqual(res["parallelRatio"], 5.94)
            self.assertEqual(res["totalAgentsSpawned"], 2628)
            self.assertEqual(res["totalPRsCreated"], 23)
            dumped = json.dumps(res)
            self.assertNotIn("secret-repo", dumped)
            self.assertNotIn("countedPRs", dumped)

    def test_panel_doctor_surfaces_lost_reply_summary_in_warning_tier(self) -> None:
        """panel/doctor.js must show the lost-reply excerpt on the card face.

        Regression for the v1.5.0 release-gate P1: ``renderLostReply(g)`` was only
        mounted in ``renderYouCard`` (the error tier) while every
        ``group-reply-unposted`` finding is emitted with ``severity: "warning"``
        and therefore renders through ``renderLaterTier``.  A single-item card
        must show the summary line once, a merged card must not repeat it on top
        of ``renderRows``, and no message prose may reach the rendered HTML.
        """
        doctor_js = PANEL_DIR / "doctor.js"
        self.assertTrue(doctor_js.is_file(), f"missing {doctor_js}")
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required to execute panel/doctor.js")

        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "panel_render_probe.cjs"
            probe.write_text(_PANEL_RENDER_PROBE, encoding="utf-8")
            proc = subprocess.run(
                [node, str(probe), str(doctor_js)],
                capture_output=True,
                text=True,
                timeout=120,
            )
        self.assertEqual(proc.returncode, 0, f"panel render probe failed: {proc.stderr}")
        report = json.loads(proc.stdout)
        self.assertEqual(sorted(report), ["en-US", "zh-CN"])

        sentinel = report["en-US"]["proseSentinel"]
        self.assertEqual(report["zh-CN"]["proseSentinel"], sentinel)

        for language, checks in report.items():
            with self.subTest(language=language):
                single = checks["single"]
                # `group-reply-unposted` is a warning: triage routes it to the
                # later tier and never to the error card.
                self.assertEqual(single["severity"], "warning")
                self.assertEqual(single["youCount"], 0)
                self.assertEqual(single["laterCount"], 1)
                self.assertEqual(single["itemCount"], 1)
                # The expected line is the real renderer output, so the zh/en
                # wording can never drift away from the assertion.
                self.assertTrue(single["line"].startswith('<p class="tri-hint">'))
                self.assertTrue(single["line"].endswith("12.3 KB</p>"))
                self.assertEqual(single["lineHits"], 1)
                self.assertEqual(single["rowHits"], 0)
                self.assertNotIn("tri-rows", single["html"])
                self.assertIn("finding-evidence-fold", single["html"])

                multi = checks["multi"]
                self.assertEqual(multi["laterCount"], 1)
                self.assertEqual(multi["itemCount"], 2)
                self.assertEqual(len(multi["lines"]), 1)
                # The line still renders in isolation, so the item-count guard
                # is what keeps a merged card from double-reporting the lead.
                self.assertTrue(multi["lines"][0].startswith('<p class="tri-hint">'))
                self.assertEqual(multi["lineHits"], [0])
                self.assertEqual(multi["rowHits"], 2)
                self.assertIn("finding-evidence-fold", multi["html"])

                you_single = checks["youSingle"]
                self.assertTrue(you_single["line"].startswith('<p class="tri-hint">'))
                self.assertEqual(you_single["lineHits"], 1)

                you_multi = checks["youMulti"]
                self.assertEqual(len(you_multi["lines"]), 1)
                self.assertTrue(you_multi["lines"][0].startswith('<p class="tri-hint">'))
                self.assertEqual(you_multi["lineHits"], [0])

                for surface in ("single", "multi", "youSingle", "youMulti"):
                    self.assertNotIn(sentinel, checks[surface]["html"], f"{language} {surface} leaked prose")


class BotLayerLedgerTests(unittest.TestCase):
    """3-layer config, 24h context ledger, generic mismatches, and pool hygiene."""

    def _paths(self, root: Path) -> cli.DoctorPaths:
        return cli.DoctorPaths(
            orca_bin="/nonexistent-orca-bin",
            cleannest_bin="/nonexistent-cleannest-bin",
            orca_support_dir=root,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "missing.toml",
            cleannest_metrics_db=root / "missing.sqlite3",
        )

    def _build(self, root: Path, *, turn_column: bool) -> tuple[cli.DoctorPaths, int, str]:
        now_ms = 1_700_000_000_000
        secret = "example-data-only-tests"
        probe_email = "person" + "@" + "example.com"
        probe_path = "/Users/example/private"
        (root / "bots").mkdir()
        (root / "logs").mkdir()
        prof = root / "profiles" / "local-default"
        prof.mkdir(parents=True)
        bots = [
            {
                "id": "coord-bot-id",
                "name": "coord-bot",
                "folder": "coord-bot",
                "agent": "antigravity",
                "chatSessionId": "home-coord",
                "launch": {"options": {"model": "gemini-pro-orchestrator-argon", "effort": "high"}},
            },
            {
                "id": "review-guard-id",
                "name": "review-guard",
                "folder": "review-guard",
                "agent": "antigravity",
                "chatSessionId": "home-review",
                "launch": {"options": {"model": "gemini-pro-orchestrator", "effort": "medium"}},
            },
            {
                "id": "batch-runner-id",
                "name": "batch runner",
                "folder": "batch-runner",
                "agent": "opencode",
                "chatSessionId": "home-batch",
                "launch": {"options": {"model": "opencode-local", "effort": "max"}},
            },
            {
                "id": "local-scout-id",
                "name": "local-scout",
                "folder": "local-scout",
                "agent": "grok",
                "chatSessionId": "home-scout",
                "launch": {"options": {"effort": "low"}},
            },
            {
                "id": "drift-bot-id",
                "name": "drift-bot",
                "folder": "drift-bot",
                "agent": "claude",
                "chatSessionId": "home-drift",
                "launch": {"options": {"model": "claude-sonnet-5", "effort": "high"}},
            },
            {
                "id": "array-bot-id",
                "name": "array-bot",
                "folder": "array-bot",
                "agent": "deepseek",
                "chatSessionId": "home-array",
                "launch": {"options": {"model": '["deepseek-official","deepseek-flash"]', "effort": "low"}},
            },
            {
                "id": "qwen-bot-id",
                "name": "qwen-bot",
                "folder": "qwen-bot",
                "agent": "pi",
                "chatSessionId": "home-qwen",
                "launch": {"options": {"model": "mlx-local/lab/Qwen4-35B-Instruct-Q4-mtp", "effort": "low"}},
            },
            {
                "id": "path-owner-id",
                "name": "path-owner",
                "folder": "path-owner",
                "agent": "pi",
                "chatSessionId": "home-path",
                "launch": {"options": {"model": "pi-local", "effort": "low"}},
            },
            {
                "id": "ws-owner-id",
                "name": "ws-owner",
                "folder": "ws-owner",
                "agent": "pi",
                "folderWorkspaceId": "ws-42",
                "chatSessionId": "home-ws",
                "launch": {"options": {"model": "pi-ws", "effort": "low"}},
            },
        ]
        newer = [
            {
                "id": "newer-agent-id",
                "name": "newer-agent",
                "folder": "newer-agent",
                "agent": "kimi",
                "launch": {"options": {"model": "kimi-k2", "effort": "low"}},
            }
        ]
        p_conn = sqlite3.connect(prof / "profile-state.db")
        p_conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        p_conn.execute("CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)")
        p_conn.execute("INSERT INTO profile_state_documents VALUES ('bots', ?)", (json.dumps(bots),))
        p_conn.execute("INSERT INTO profile_state_documents VALUES ('botsNewerAgents', ?)", (json.dumps(newer),))
        p_conn.execute(
            "INSERT INTO profile_state_document_parts VALUES ('bots', 'dup', ?)",
            (json.dumps({"id": "coord-bot-id", "name": "SHOULD_NOT_REPLACE", "agent": "grok"}),),
        )
        p_conn.execute(
            "INSERT INTO profile_state_document_parts VALUES ('botsNewerAgents', 'parts-only', ?)",
            (
                json.dumps(
                    {
                        "id": "parts-only-id",
                        "name": "parts-only",
                        "folder": "parts-only",
                        "agent": "kimi",
                        "launch": {"options": {"model": "kimi-k2", "effort": "low"}},
                    }
                ),
            ),
        )
        p_conn.commit()
        p_conn.close()

        s_conn = sqlite3.connect(root / "agent-session-domain.db")
        if turn_column:
            s_conn.execute(
                "CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB, kind TEXT, turn_completed_at INTEGER)"
            )
        else:
            s_conn.execute("CREATE TABLE journal_items (session_id TEXT, payload_json TEXT, output_blob BLOB)")
        s_conn.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")

        def rec(model: str = "", effort: str = "", provider: str = "", **extra: object) -> str:
            options: dict[str, object] = {}
            if model:
                options["model"] = model
            if effort:
                options["effort"] = effort
            if provider:
                options["provider"] = provider
            payload: dict[str, object] = {"options": options}
            payload.update(extra)
            return json.dumps(payload)

        records = {
            "home-coord": rec("gemini-pro-orchestrator-argon", "high"),
            "home-review": rec("gemini-pro-orchestrator", "medium"),
            "home-batch": rec("opencode-local", "max"),
            "home-drift": rec("claude-opus-5", "high"),
            "home-array": rec("deepseek-flash", "low"),
            "home-qwen": rec("mlx-local/lab/Qwen4-35B-Instruct-Q4-mtp", "low"),
            "home-path": rec(
                "pi-local",
                "low",
                location={"workspaceId": "ws-42"},
                instructionsKey="not-a-bot-path",
            ),
            "sess-path": rec(instructionsKey="/.orca/bots/path-owner"),
            "sess-ws": rec(location={"workspaceId": "ws-42"}),
            "sess-free": rec(provider="pi"),
            "sess-mail": rec(provider=probe_email, location={"path": probe_path}),
        }
        for sid, raw in records.items():
            s_conn.execute("INSERT INTO agent_session_records VALUES (?, ?)", (sid, raw))

        def report(tokens: int) -> str:
            return json.dumps(
                {"body": {"text": f"{secret} {probe_path}", "contextUsage": {"used": {"kind": "report", "usedTokens": tokens}}}}
            )

        def estimate(inp: int, out: int) -> str:
            return json.dumps(
                {
                    "body": {
                        "text": f"{secret} {probe_path}",
                        "contextUsage": {"used": {"kind": "estimate", "usage": {"inputTokens": inp, "outputTokens": out}}},
                    }
                }
            )

        recent = now_ms - 60_000
        stale = now_ms - 86_400_000 - 5_000
        rows: list[tuple[str, str, str, int]] = [
            ("home-coord", report(1000), "turn", recent),
            ("home-coord", report(5000), "turn", recent),
            ("home-coord", "{not-json", "turn", recent),
            ("home-coord", report(99999), "turn", stale),
            ("home-coord", report(88888), "message", recent),
            ("home-batch", estimate(30, 12), "turn", recent),
            ("home-drift", estimate(0, 0), "turn", recent),
            ("home-drift", estimate(0, 0), "turn", recent),
            ("home-drift", estimate(0, 0), "turn", recent),
            ("home-path", report(7), "turn", recent),
            ("sess-path", report(10), "turn", recent),
            ("sess-path", report(10), "turn", recent),
            ("sess-ws", estimate(5, 5), "turn", recent),
            ("sess-free", estimate(20, 0), "turn", recent),
            ("sess-free", estimate(20, 0), "turn", recent),
            ("sess-free", estimate(20, 0), "turn", recent),
            ("sess-free", estimate(20, 0), "turn", recent),
            ("sess-mail", report(3), "turn", recent),
        ]
        for _ in range(20):
            rows.append(("home-review", report(100), "turn", recent))
        if turn_column:
            s_conn.executemany(
                "INSERT INTO journal_items (session_id, payload_json, kind, turn_completed_at) VALUES (?, ?, ?, ?)",
                rows,
            )
        else:
            s_conn.executemany(
                "INSERT INTO journal_items (session_id, payload_json) VALUES (?, ?)",
                [(sid, payload) for sid, payload, _kind, _ts in rows],
            )
        s_conn.commit()
        s_conn.close()
        return self._paths(root), now_ms, secret

    def _audit(self, root: Path, *, turn_column: bool):
        paths, now_ms, secret = self._build(root, turn_column=turn_column)
        with mock.patch.object(cli.time, "time", return_value=now_ms / 1000.0):
            dim, findings, vitals = cli._check_home_chat_bloat(paths, lang="en")
        return dim, findings, vitals, secret

    def test_three_layer_extraction_tokens_and_generic_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dim, findings, vitals, secret = self._audit(Path(td), turn_column=True)
        self.assertEqual(dim["id"], "home_chat_bloat")
        self.assertEqual(dim["status"], "warning")
        chats = {row["name"]: row for row in vitals["botChats"]}
        self.assertNotIn("SHOULD_NOT_REPLACE", chats)
        self.assertEqual(sum(1 for row in vitals["botChats"] if row["botId"] == "coord-bot-id"), 1)
        self.assertIn("newer-agent", chats)
        self.assertIn("parts-only", chats)
        self.assertEqual(chats["newer-agent"]["launchModel"], "kimi-k2")

        coord = chats["coord-bot"]
        self.assertEqual(coord["launchModel"], "gemini-pro-orchestrator-argon")
        self.assertEqual(coord["modelLabel"], "Orchestrator (Argon)")
        self.assertEqual(coord["launchEffort"], "high")
        self.assertEqual(coord["activeModel"], "gemini-pro-orchestrator-argon")
        self.assertEqual(coord["activeEffort"], "high")
        self.assertEqual(coord["turns24h"], 3)
        self.assertEqual(coord["contextTokens24h"], 6000)
        self.assertEqual(coord["peakContextTokens24h"], 5000)
        self.assertEqual(coord["tokenReportKind"], "reported")
        self.assertEqual([m["id"] for m in coord["mismatches"]], ["deprecated_argon"])
        self.assertIn("gemini-pro-orchestrator-neon", coord["mismatches"][0]["suggestedCommand"])
        self.assertIn("--bot 'coord-bot'", coord["mismatches"][0]["suggestedCommand"])

        review = chats["review-guard"]
        self.assertEqual(review["modelLabel"], "Orchestrator (Carbon)")
        self.assertEqual(review["turns24h"], 20)
        self.assertEqual(review["contextTokens24h"], 2000)
        self.assertEqual([m["id"] for m in review["mismatches"]], ["high_freq_heavy_carbon"])

        batch = chats["batch runner"]
        self.assertEqual(batch["turns24h"], 1)
        self.assertEqual(batch["contextTokens24h"], 42)
        self.assertEqual(batch["tokenReportKind"], "estimated")
        self.assertEqual([m["id"] for m in batch["mismatches"]], ["extreme_effort_overkill"])
        self.assertIn("--bot 'batch runner' --effort medium", batch["mismatches"][0]["suggestedCommand"])

        scout = chats["local-scout"]
        self.assertEqual(scout["turns24h"], 0)
        self.assertEqual(scout["tokenReportKind"], "idle")
        self.assertEqual(scout["launchModel"], "")
        self.assertEqual([m["id"] for m in scout["mismatches"]], ["unlocked_model"])
        self.assertIn("--model <pinned-model>", scout["mismatches"][0]["suggestedCommand"])

        drift = chats["drift-bot"]
        self.assertEqual(drift["turns24h"], 3)
        self.assertEqual(drift["contextTokens24h"], 0)
        self.assertEqual(drift["tokenReportKind"], "turns_only")
        self.assertEqual(drift["activeModel"], "claude-opus-5")
        self.assertEqual([m["id"] for m in drift["mismatches"]], ["home_model_drift"])
        self.assertEqual(drift["mismatches"][0]["layer"], "drift")
        self.assertIn("--model claude-sonnet-5", drift["mismatches"][0]["suggestedCommand"])

        array = chats["array-bot"]
        self.assertEqual(array["launchModel"], '["deepseek-official","deepseek-flash"]')
        self.assertEqual(array["modelLabel"], "deepseek-flash")
        self.assertEqual(array["mismatches"], [])

        self.assertEqual(chats["qwen-bot"]["modelLabel"], "Qwen4-35B-mtp")
        self.assertEqual(chats["qwen-bot"]["mismatches"], [])

        path = chats["path-owner"]
        self.assertEqual(path["turns24h"], 3)
        self.assertEqual(path["contextTokens24h"], 27)
        self.assertEqual(path["tokenReportKind"], "reported")
        self.assertEqual(path["mismatches"], [])

        ws = chats["ws-owner"]
        self.assertEqual(ws["turns24h"], 1)
        self.assertEqual(ws["contextTokens24h"], 10)
        self.assertEqual(ws["tokenReportKind"], "estimated")

        workers = {row["provider"]: row for row in vitals["unassignedWorkers24h"]}
        self.assertEqual(workers["pi"]["sessions24h"], 1)
        self.assertEqual(workers["pi"]["turns24h"], 4)
        self.assertEqual(workers["pi"]["contextTokens24h"], 80)
        self.assertEqual(workers["pi"]["tokenReportKind"], "estimated")
        self.assertEqual(workers["unknown"]["turns24h"], 1)
        self.assertEqual(workers["unknown"]["contextTokens24h"], 3)
        self.assertNotIn("person", json.dumps(workers))

        ledger = vitals["tokenLedgerSummary"]
        self.assertEqual(ledger["windowHours"], 24)
        self.assertEqual(ledger["totalBotTurns24h"], 31)
        self.assertEqual(ledger["totalBotContextTokens24h"], 8079)
        self.assertEqual(ledger["totalWorkerTurns24h"], 5)
        self.assertEqual(ledger["totalWorkerContextTokens24h"], 83)
        self.assertEqual(ledger["mismatchBotCount"], 5)
        self.assertEqual(ledger["mismatchTotalCount"], 5)

        layer_findings = [f for f in findings if f.get("groupKey") == "bot-3layer-mismatch"]
        self.assertEqual(len(layer_findings), 1)
        found = layer_findings[0]
        self.assertEqual(found["dimension"], "home_chat_bloat")
        self.assertEqual(found["severity"], "warning")
        self.assertFalse(found["fixable"])
        joined = "\n".join(cmd["text"] for cmd in found["copyCommands"])
        self.assertIn("orca bot set --bot 'coord-bot' --model gemini-pro-orchestrator-neon", joined)
        self.assertIn("orca bot set --bot 'batch runner' --effort medium", joined)
        self.assertIn("--model <pinned-model>", joined)
        blob = json.dumps({"dim": dim, "findings": findings, "vitals": vitals}, ensure_ascii=False)
        self.assertNotIn(secret, blob)
        self.assertNotIn("/Users/", blob)

    def test_missing_turn_completed_at_yields_zero_turns(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dim, findings, vitals, secret = self._audit(Path(td), turn_column=False)
        self.assertNotIn("unreadable", dim["summary"].lower())
        chats = {row["name"]: row for row in vitals["botChats"]}
        self.assertEqual(chats["review-guard"]["turns24h"], 0)
        self.assertEqual(chats["coord-bot"]["contextTokens24h"], 0)
        self.assertNotIn("high_freq_heavy_carbon", [m["id"] for m in chats["review-guard"]["mismatches"]])
        self.assertIn("deprecated_argon", [m["id"] for m in chats["coord-bot"]["mismatches"]])
        self.assertIn("extreme_effort_overkill", [m["id"] for m in chats["batch runner"]["mismatches"]])
        self.assertIn("unlocked_model", [m["id"] for m in chats["local-scout"]["mismatches"]])
        self.assertIn("home_model_drift", [m["id"] for m in chats["drift-bot"]["mismatches"]])
        self.assertEqual(vitals["unassignedWorkers24h"], [])
        self.assertEqual(vitals["tokenLedgerSummary"]["totalBotTurns24h"], 0)
        self.assertTrue(any(f.get("groupKey") == "bot-3layer-mismatch" for f in findings))
        self.assertNotIn(secret, json.dumps(vitals))

    def test_public_labels_block_custom_home_and_standard_user_paths(self) -> None:
        with mock.patch.object(Path, "home", return_value=Path("/data/example")):
            for label in ("/data/example", "plan /DATA/example/private", "/Users/example/private",
                          r"C:\Users\example\private", "api_key", "Bearer", "storage_state",
                          "authProvenance", "token", "sk-", "user@example.invalid"):
                with self.subTest(label=label):
                    self.assertEqual(cli._public_label(label), "")
            self.assertEqual(cli._public_label("provider/model"), "provider/model")
        with mock.patch.object(Path, "home", return_value=Path("/")):
            self.assertEqual(cli._public_label("provider/model"), "provider/model")

    def test_provider_pools_strip_private_fields_and_skip_missing_bin(self) -> None:
        probe_email = "person" + "@" + "example.com"
        probe_token = "sk-" + "live-secret"
        probe_user = "oauth-" + "user-999"
        raw = {
            "rateLimits": [
                {
                    "provider": "grok",
                    "planType": "pro",
                    "sessionUsedPct": 0,
                    "weeklyUsedPct": 1.9,
                    "monthlyUsedPct": 4,
                    "accountCount": 2,
                    "activePoolPct": 10,
                    "status": "ok",
                    "email": probe_email,
                    "userId": probe_user,
                    "authProvenance": "storage_state:secret",
                    "accountName": "Owner Name",
                    "token": probe_token,
                    "accounts": [{"email": probe_email, "name": "Owner Name"}],
                },
                {"provider": probe_email, "weeklyUsedPct": 9, "token": probe_token},
            ],
            "accounts": [{"email": probe_email, "token": probe_token}],
        }
        cleaned = cli._sanitize_provider_pools(raw)
        blob = json.dumps(cleaned)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0]["provider"], "grok")
        self.assertEqual(cleaned[0]["weeklyUsedPct"], 1.9)
        self.assertEqual(cleaned[0]["accountCount"], 2)
        self.assertNotIn("email", cleaned[0])
        self.assertNotIn(probe_email, blob)
        self.assertNotIn(probe_token, blob)
        self.assertNotIn(probe_user, blob)
        self.assertNotIn("Owner Name", blob)
        self.assertNotIn("storage_state", blob)
        self.assertNotIn("authProvenance", blob)

        paths = self._paths(Path("."))
        self.assertEqual(cli._collect_provider_pools(paths), [])
        with mock.patch.object(cli, "_orca_bin_available", return_value=True), mock.patch.object(
            cli, "_run_orca_json", return_value=(True, raw, "")
        ) as called:
            again = cli._collect_provider_pools(paths)
        self.assertEqual(again[0]["provider"], "grok")
        self.assertEqual(called.call_args.args[1], ["account", "list", "--json"])
        self.assertEqual(called.call_args.kwargs["timeout"], 4.5)
        self.assertNotIn(probe_email, json.dumps(again))

    def test_nested_rate_limits_skip_targets_and_keep_balance(self) -> None:
        probe_email = "person" + "@" + "example.com"
        probe_account = "acct-" + "hidden"
        raw = {
            "rateLimits": {
                "grok": {
                    "provider": "grok",
                    "planType": "pro",
                    "status": "ok",
                    "session": {"usedPercent": 0, "resetsAt": 1},
                    "weekly": {"usedPercent": 2.5},
                    "email": probe_email,
                },
                "deepseek": {
                    "provider": "deepseek",
                    "status": "ok",
                    "prepaidBalance": {
                        "available": True,
                        "entries": [
                            {
                                "currencyCode": "CNY",
                                "total": 12.5,
                                "granted": 1,
                                "email": probe_email,
                            }
                        ],
                    },
                },
                "antigravity": {
                    "provider": "antigravity",
                    "status": "ok",
                    "session": {"usedPercent": 11},
                    "weekly": {"usedPercent": 8},
                    "buckets": [{"name": "weekly", "usedPercent": 8, "email": probe_email}],
                },
                "gemini": {"provider": "gemini", "status": "unavailable", "session": None, "weekly": None},
                "kimi": {"provider": "kimi", "status": "unavailable", "weekly": {"usedPercent": 3}},
                "claudeTarget": {"runtime": "local", "wslDistro": ""},
                "codexTarget": {"runtime": "local"},
                "antigravityTarget": {"runtime": "local"},
                "inactiveClaudeAccounts": [],
                "minimaxCookieConfigured": True,
                "antigravityAccounts": [
                    {"email": probe_email, "accountId": probe_account, "authProvenance": "storage_state:secret", "active": True},
                    {"email": probe_email, "accountId": probe_account, "active": False},
                ],
            }
        }
        cleaned = {row["provider"]: row for row in cli._sanitize_provider_pools(raw)}
        self.assertEqual(set(cleaned), {"grok", "deepseek", "antigravity", "kimi"})
        self.assertEqual(cleaned["grok"]["sessionUsedPct"], 0)
        self.assertEqual(cleaned["grok"]["weeklyUsedPct"], 2.5)
        self.assertNotIn("balanceText", cleaned["grok"])
        self.assertEqual(cleaned["deepseek"]["balanceText"], "CNY 12.5")
        self.assertIsNone(cleaned["deepseek"]["weeklyUsedPct"])
        self.assertEqual(cleaned["antigravity"]["accountCount"], 2)
        self.assertEqual(cleaned["antigravity"]["sessionUsedPct"], 11)
        self.assertEqual(cleaned["antigravity"]["activePoolPct"], 11)
        self.assertEqual(cleaned["kimi"]["weeklyUsedPct"], 3)
        blob = json.dumps(cleaned)
        self.assertNotIn(probe_email, blob)
        self.assertNotIn(probe_account, blob)
        self.assertNotIn("authProvenance", blob)
        self.assertNotIn("storage_state", blob)
        self.assertNotIn("claudeTarget", blob)
        self.assertNotIn("wslDistro", blob)

    def test_folder_prefix_workspace_id_attributes_child_session(self) -> None:
        bare = "11111111-2222-3333-4444-555555555555"
        other = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        bots = [
            {
                "id": "batch-runner-id",
                "name": "batch-runner",
                "folder": "batch-runner",
                "agent": "opencode",
                "chatSessionId": "home-batch",
                "folderWorkspaceId": bare,
            },
            {
                "id": "review-guard-id",
                "name": "review-guard",
                "folder": "review-guard",
                "agent": "codex",
                "chatSessionId": "home-review",
                "folderWorkspaceId": "folder:" + other,
            },
        ]
        records = {
            "home-batch": {"options": {"model": "opencode-local"}, "location": {"workspaceId": "folder:" + other}},
            "child-batch": {
                "location": {"workspaceId": "folder:" + bare},
                "lastRunPlacement": {"workspaceId": "folder:" + bare},
            },
            "child-review": {"lastRunPlacement": {"workspaceId": other}},
            "stranger": {"location": {"workspaceId": "folder:bbbbbbbb-cccc-dddd-eeee-ffffffffffff"}},
        }
        owner = cli._attribute_bot_sessions(bots, records)
        self.assertEqual(owner["home-batch"], 0)
        self.assertEqual(owner["child-batch"], 0)
        self.assertEqual(owner["child-review"], 1)
        self.assertNotIn("stranger", owner)
        self.assertEqual(cli._normalize_workspace_id("folder:" + bare), bare)
        self.assertEqual(cli._normalize_workspace_id(bare), bare)

    def test_short_folder_does_not_steal_longer_bot_path(self) -> None:
        bots = [
            {
                "id": "bot",
                "name": "bot",
                "folder": "bot",
                "agent": "pi",
                "chatSessionId": "home-bot",
            },
            {
                "id": "bot-helper-id",
                "name": "bot-helper",
                "folder": "bot-helper",
                "agent": "pi",
                "chatSessionId": "home-helper",
            },
        ]
        helper_note = "/.orca/bots/bot-helper/memory/note.md"
        records = {
            "home-bot": {"options": {"model": "pi-local"}},
            "home-helper": {"options": {"model": "pi-local"}},
            "child-helper": {"instructionsKey": helper_note},
            "child-win": {"location": {"path": "C:\\.orca\\bots\\bot-helper\\memory\\note.md"}},
            "child-short": {"instructionsKey": "/.orca/bots/bot/memory/note.md"},
        }
        owner = cli._attribute_bot_sessions(bots, records)
        self.assertEqual(owner["child-helper"], 1)
        self.assertEqual(owner["child-win"], 1)
        self.assertEqual(owner["child-short"], 0)
        self.assertNotEqual(owner.get("child-helper"), 0)
        named = [
            {"id": "orca", "folder": "orca", "chatSessionId": "home-orca"},
            {"id": "orca-doctor", "folder": "orca-doctor", "chatSessionId": "home-doc"},
        ]
        named_owner = cli._attribute_bot_sessions(named, {"mention": {"instructionsKey": "pinned orca-doctor"}})
        self.assertEqual(named_owner["mention"], 1)

    def test_audit_stays_on_seven_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths, now_ms, secret = self._build(Path(td), turn_column=True)
            with mock.patch.object(cli.time, "time", return_value=now_ms / 1000.0):
                snap = cli.run_audit(paths, lang="en", include_fleet=False)
        self.assertEqual(snap["summary"]["totalDimensions"], 7)
        self.assertEqual(
            [d["id"] for d in snap["dimensions"]],
            [
                "runtime_watchdog",
                "home_chat_bloat",
                "automation_health",
                "plugin_health",
                "soul_and_group_hygiene",
                "mcp_privilege_boundary",
                "mac_vitals_and_orphans",
            ],
        )
        self.assertTrue(any(f.get("groupKey") == "bot-3layer-mismatch" for f in snap["findings"]))
        self.assertIn("tokenLedgerSummary", snap["telemetry"])
        self.assertEqual(snap["telemetry"]["tokenLedgerSummary"]["windowHours"], 24)
        rendered = json.dumps(snap)
        self.assertNotIn(secret, json.dumps(snap["telemetry"]["botChats"]))
        self.assertNotIn(str(Path.home()), rendered)
        self.assertNotIn("/Users/", rendered)


class TestV201SmartDoctorBackend(unittest.TestCase):
    def _make_paths(self, root: Path) -> cli.DoctorPaths:
        return cli.DoctorPaths(
            orca_bin="orca",
            cleannest_bin="/nonexistent",
            orca_support_dir=root,
            orca_bots_dir=root / "bots",
            codex_config_path=root / "missing.toml",
            cleannest_metrics_db=root / "missing.sqlite3",
        )

    def test_v201_rc1_json_stdout_error_unpacker_eliminates_exit_1(self) -> None:
        # Orca CLI prints structured JSON errors to stdout with rc=1 and empty stderr
        fake_key = "sk-" + "secret1234567890"
        err_json = json.dumps({
            "ok": False,
            "error": {
                "code": "FORBIDDEN",
                "message": f"Only the human owner or that room seat own bot can edit a group-room automation {fake_key}",
            },
        })
        ok, res, _rt, msg, code = cli._parse_orca_cli_output(1, err_json, "")
        self.assertFalse(ok)
        self.assertIsNone(res)
        self.assertEqual(code, "FORBIDDEN")
        self.assertIn("Only the human owner", msg)
        self.assertNotIn(fake_key, msg)
        self.assertNotEqual(msg.strip(), "exit 1")

        # Mixed warning preamble + JSON object on stdout with rc=1
        mixed = "Warning: deprecated flag\n" + json.dumps({
            "ok": False,
            "error": {"code": "INVALID_COMBO", "message": "thread results require events when runs-in is new"},
        })
        ok2, _, _, msg2, code2 = cli._parse_orca_cli_output(1, mixed, "")
        self.assertFalse(ok2)
        self.assertEqual(code2, "INVALID_COMBO")
        self.assertIn("thread results require events", msg2)

        # Cancel-run and dedupe also unpack stdout JSON when rc=1 and stderr=""
        aid = "05a2b06d-5981-4d24-87e5-331ed2c950a4"
        rid = "733b1f33-6355-4624-a50d-ec3ab5455466"
        with tempfile.TemporaryDirectory() as td:
            paths = self._make_paths(Path(td))
            stuck_run = {"id": rid, "automationId": aid, "status": "dispatched", "startedAt": cli._now_ms() - 95 * 60 * 1000}
            with mock.patch.object(cli, "_run_orca_json", return_value=(True, {"runs": [stuck_run]}, "")), \
                 mock.patch.object(cli, "_run_cmd", return_value=(1, json.dumps({"ok": False, "error": {"code": "RUN_LOCKED", "message": "Run already finalizing"}}), "")):
                cancel_res = cli.run_fix(paths, f"cancel_stuck_automation_run:{aid}:{rid}", lang="zh")
            self.assertFalse(cancel_res["ok"])
            self.assertEqual(cancel_res.get("errorCode"), "RUN_LOCKED")
            self.assertIn("Run already finalizing", cancel_res["message"])
            self.assertNotIn("exit 1", cancel_res["message"])

    def test_v201_group_schedule_permission_delegation_and_results_to_thread_guard(self) -> None:
        aid = "05a2b06d-5981-4d24-87e5-331ed2c950a4"
        sid = "bot-group-member-278a7ff2-727a-4519-90ee-fff3e98f5e50"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = self._make_paths(root)
            # Seed minimal read-only profile-state.db mapping botId -> botName
            prof_dir = root / "profiles" / "local-default"
            prof_dir.mkdir(parents=True)
            conn = sqlite3.connect(prof_dir / "profile-state.db")
            try:
                conn.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
                conn.execute(
                    "INSERT INTO profile_state_documents VALUES (?, ?)",
                    ("bots", json.dumps([{"id": "bot-owner-01", "name": "OpsBot", "folder": "ops-bot"}])),
                )
                conn.commit()
            finally:
                conn.close()

            # 1) resultsTo=thread + rrule schedule -> command adds `--results-to chat`
            thread_sched_auto = {
                "id": aid,
                "name": "Daily Digest",
                "enabled": True,
                "rrule": "FREQ=DAILY;BYHOUR=9;BYMINUTE=5",
                "bot": {"botId": "bot-owner-01", "runsIn": "chat", "resultsTo": "thread", "chat": {"sessionId": sid}},
            }
            with mock.patch.object(cli, "_run_orca_json", return_value=(True, {"automation": thread_sched_auto}, "")), \
                 mock.patch.object(cli, "_run_cmd", return_value=(0, '{"ok": true}', "")) as run_cmd:
                res_ok = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="zh")
            self.assertTrue(res_ok["ok"])
            called_cmd = run_cmd.call_args[0][0]
            self.assertIn("--runs-in", called_cmd)
            self.assertIn("--results-to", called_cmd)
            self.assertEqual(called_cmd[called_cmd.index("--results-to") + 1], "chat")

            # 2) Permission denied on rc=1 stdout JSON -> structured delegationSuggested + targetBot
            perm_stdout = json.dumps({
                "ok": False,
                "error": {
                    "code": "PERMISSION_DENIED",
                    "message": "Only the human owner or that room seat own bot can edit this group room automation",
                },
            })
            chat_sched_auto = {
                "id": aid,
                "name": "Morning Brief",
                "enabled": True,
                "rrule": "FREQ=DAILY;BYHOUR=9;BYMINUTE=5",
                "bot": {"botId": "bot-owner-01", "runsIn": "chat", "resultsTo": "chat", "chat": {"sessionId": sid}},
            }
            with mock.patch.object(cli, "_run_orca_json", return_value=(True, {"automation": chat_sched_auto}, "")), \
                 mock.patch.object(cli, "_run_cmd", return_value=(1, perm_stdout, "")):
                res_perm = cli.run_fix(paths, f"move_automation_runs_in:{aid}", lang="zh")
            self.assertFalse(res_perm["ok"])
            self.assertTrue(res_perm.get("delegationSuggested"))
            self.assertEqual(res_perm.get("targetBot"), "OpsBot")
            self.assertEqual(res_perm.get("errorCode"), "PERMISSION_DENIED")
            self.assertIn("Only the human owner", res_perm.get("reason", ""))
            self.assertIn("AI 管家", res_perm.get("humanMessage", ""))
            self.assertNotIn("exit 1", res_perm.get("message", ""))

    def test_v201_smart_heal_all_partial_success_delegation_and_allowlist_guard(self) -> None:
        aid1 = "11111111-5981-4d24-87e5-331ed2c950a4"
        aid2 = "22222222-5981-4d24-87e5-331ed2c950a4"
        rid1 = "733b1f33-6355-4624-a50d-ec3ab5455466"
        with tempfile.TemporaryDirectory() as td:
            paths = self._make_paths(Path(td))
            # Reject unsafe actions fail-closed
            for unsafe in ("open_clean_tab:sid-12345678", "stop_external_worker:ctx_abcd:term_1234", "run_workspace_cleanup:auto"):
                rejected = cli.run_smart_heal(paths, lang="zh", actions=[unsafe])
                self.assertFalse(rejected["ok"])
                self.assertEqual(rejected["failedCount"], 1)
                self.assertEqual(rejected["steps"][0]["errorCode"], "ALLOWLIST_REJECTED")

            # Invalid scope via run_fix fails closed
            self.assertFalse(cli.run_fix(paths, "smart_heal_all:everything", lang="en")["ok"])

            # Mixed outcome: 1 succeeded + 1 delegated (permission boundary) + 1 failed
            def fake_run_fix(_paths: cli.DoctorPaths, act: str, lang: str = "zh") -> dict[str, Any]:
                if act.startswith("cancel_stuck_automation_run:"):
                    return {"ok": True, "action": act, "message": "已取消停滞运行"}
                if act.startswith("move_automation_runs_in:"):
                    return {
                        "ok": False,
                        "action": act,
                        "delegationSuggested": True,
                        "targetBot": "OpsBot",
                        "errorCode": "PERMISSION_DENIED",
                        "reason": "Only room seat owner can edit",
                        "humanMessage": "受群权限保护，建议交由 OpsBot 代迁",
                        "message": "受群权限保护",
                    }
                return {"ok": False, "action": act, "errorCode": "RATE_LIMIT", "reason": "Provider quota busy", "message": "重跑失败"}

            with mock.patch.object(cli, "run_fix", side_effect=fake_run_fix):
                out = cli.run_smart_heal(
                    paths,
                    lang="zh",
                    actions=[
                        f"cancel_stuck_automation_run:{aid1}:{rid1}",
                        f"move_automation_runs_in:{aid2}",
                        f"rerun_automation:{aid1}",
                    ],
                )
            self.assertFalse(out["ok"])
            self.assertEqual(out["totalCount"], 3)
            self.assertEqual(out["succeededCount"], 1)
            self.assertEqual(out["delegatedCount"], 1)
            self.assertEqual(out["failedCount"], 1)
            self.assertEqual([s["status"] for s in out["steps"]], ["succeeded", "delegated", "failed"])
            self.assertEqual(len(out["delegatedItems"]), 1)
            self.assertEqual(out["delegatedItems"][0]["targetBot"], "OpsBot")


if __name__ == "__main__":
    unittest.main(verbosity=2)
