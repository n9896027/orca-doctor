from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
from unittest import mock
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("meter", ROOT / "skills/orca-doctor/scripts/token_usage_meter.py")
meter = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(meter)


class TokenUsageMeterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.index = self.home / "state/index.json"
        self.addCleanup(self.tmp.cleanup)

    def write_jsonl(self, rel, rows):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def test_all_json_engines_and_deduplication(self):
        self.write_jsonl(".codex/sessions/a/b/c.jsonl", [
            {"payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 40, "cached_input_tokens": 99}}}},
            {"payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 100, "output_tokens": 10}}}},
        ])
        agy = self.write_jsonl(".gemini/antigravity/brain/uuid/.system_generated/logs/transcript.jsonl", [
            {"timestamp": 1_700_000_000_000, "usage": {"input_tokens": 10, "cache_read_tokens": 4, "output_tokens": 6}},
        ])
        self.write_jsonl(".claude/projects/p/a.jsonl", [
            {"id": "m1", "timestamp": 1_700_000_000_000, "message": {"usage": {"input_tokens": 8, "cache_read_input_tokens": 2, "cache_creation_input_tokens": 1, "output_tokens": 3}}},
            {"id": "m1", "message": {"usage": {"input_tokens": 8, "output_tokens": 3}}},
        ])
        self.write_jsonl(".pi/agent/sessions/s.jsonl", [{"message": {"timestamp": 1_700_000_100_000, "usage": {"totalTokens": 7}}}])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_700_000_200_000)
        self.assertEqual(result["totalTokens"], 100 + 20 + 14 + 7)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "codex")["totalTokens"], 100)
        self.assertFalse(next(x for x in result["engines"] if x["id"] == "other")["estimatedTokens"] is False)
        self.assertTrue(agy.exists())

    def test_opencode_read_only_session_only(self):
        path = self.home / ".local/share/opencode/opencode.db"
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as db:
            db.execute("create table session(tokens_input integer, tokens_output integer, tokens_reasoning integer, tokens_cache_read integer, tokens_cache_write integer, created_at integer)")
            db.execute("create table account(secret text)")
            db.execute("insert into session values (10, 20, 3, 4, 5, 1700000000000)")
            db.execute("insert into account values ('private')")
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_700_000_100_000)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "opencode")["totalTokens"], 42)

    def test_orca_other_filters_native_providers_and_estimates(self):
        path = self.home / "Library/Application Support/orca/agent-session-domain.db"
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as db:
            db.execute("create table agent_session_records(session_id text, record_json text)")
            db.execute("create table journal_items(session_id text, wire_bytes integer, turn_completed_at text)")
            db.executemany("insert into agent_session_records values (?,?)", [("g", json.dumps({"provider": "grok"})), ("c", json.dumps({"provider": "codex"}))])
            db.executemany("insert into journal_items values (?,?,?)", [("g", 41, "2024-01-01T00:00:00Z"), ("c", 1000, "2024-01-01T00:00:00Z")])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_700_000_200_000)
        row = next(x for x in result["engines"] if x["id"] == "other")
        self.assertEqual(row["totalTokens"], 10)
        self.assertTrue(row["estimatedTokens"])

    def test_orca_other_window_uses_chat_state_when_wire_rows_have_null_time(self):
        path = self.home / "Library/Application Support/orca/agent-session-domain.db"
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as db:
            db.execute("create table agent_session_records(session_id text, record_json text)")
            db.execute("create table journal_items(session_id text, wire_bytes integer, turn_completed_at text)")
            db.execute("create table journal_chat_state(session_id text, last_activity_at text)")
            db.execute("insert into agent_session_records values (?,?)", ("g", json.dumps({"source": "kimi"})))
            db.execute("insert into journal_items values (?,?,NULL)", ("g", 400))
            db.execute("insert into journal_chat_state values (?,?)", ("g", "2024-12-20T00:00:00Z"))
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_735_689_600_000)
        row = next(x for x in result["engines"] if x["id"] == "other")
        self.assertEqual(row["window30dTokens"], 100)

    def test_nested_usage_inherits_parent_timestamp(self):
        now = 1_735_689_600_000
        self.write_jsonl(".gemini/antigravity/brain/uuid/.system_generated/logs/transcript.jsonl", [{
            "created_at": "2024-12-20T00:00:00Z", "usage": {"input_tokens": 100, "output_tokens": 10},
        }])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=now)
        self.assertEqual(result["window30dTokens"], 110)

    def test_nested_new_session_files_detected_immediately(self):
        now = 1_735_689_600_000
        codex_root = self.home / ".codex/sessions"
        agy_root = self.home / "Library/Application Support/orca/agy-sessions"
        old_codex = self.write_jsonl(".codex/sessions/2026/12/23/a.jsonl", [{"payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 100}}}, "timestamp": now}])
        old_agy = self.write_jsonl("Library/Application Support/orca/agy-sessions/acct1/brain/uuid1/.system_generated/logs/transcript.jsonl", [{"created_at": now, "usage": {"input_tokens": 100, "output_tokens": 10}}])
        meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=now)
        codex_stat = codex_root.stat()
        agy_stat = agy_root.stat()
        self.write_jsonl(".codex/sessions/2026/12/23/b.jsonl", [{"payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 500}}}, "timestamp": now}])
        self.write_jsonl("Library/Application Support/orca/agy-sessions/acct1/brain/uuid2/.system_generated/logs/transcript.jsonl", [{"created_at": now, "usage": {"input_tokens": 1000, "output_tokens": 100}}])
        os.utime(codex_root, ns=(codex_stat.st_atime_ns, codex_stat.st_mtime_ns))
        os.utime(agy_root, ns=(agy_stat.st_atime_ns, agy_stat.st_mtime_ns))
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=now)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "codex")["totalTokens"], 600)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "antigravity")["totalTokens"], 1210)
        self.assertTrue(old_codex.exists() and old_agy.exists())

    def test_iso_timestamps_and_rolling_window_ignore_old_history(self):
        now = 1_735_689_600_000  # 2025-01-01
        self.write_jsonl(".pi/agent/sessions/a.jsonl", [
            {"timestamp": "2024-08-01T00:00:00Z", "message": {"usage": {"totalTokens": 900}}},
            {"timestamp": "2024-12-20T00:00:00Z", "message": {"usage": {"totalTokens": 100}}},
        ])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=now)
        self.assertEqual(result["totalTokens"], 1000)
        self.assertEqual(result["window30dTokens"], 100)
        self.assertGreaterEqual(result["activeSpanDays"], 3.0)

    def test_claude_streaming_same_id_keeps_max_frame(self):
        self.write_jsonl(".claude/projects/p/a.jsonl", [
            {"id": "same", "timestamp": 1_735_000_000_000, "message": {"usage": {"input_tokens": 2, "output_tokens": 3}}},
            {"id": "same", "timestamp": 1_735_000_001_000, "message": {"usage": {"input_tokens": 20, "output_tokens": 30}}},
        ])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_735_000_100_000)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "claude")["totalTokens"], 50)

    def test_agy_fixed_depth_dual_root_same_uuid_dedupes(self):
        row = {"timestamp": 1_735_000_000_000, "usage": {"input_tokens": 10, "cache_read_tokens": 2, "output_tokens": 3}}
        self.write_jsonl("Library/Application Support/orca/agy-sessions/account/brain/same/.system_generated/logs/transcript.jsonl", [row])
        self.write_jsonl(".gemini/antigravity/brain/same/.system_generated/logs/transcript.jsonl", [row])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_735_000_100_000)
        self.assertEqual(next(x for x in result["engines"] if x["id"] == "antigravity")["totalTokens"], 15)

    def test_index_schema_v3_and_atomic_hot_hit(self):
        self.write_jsonl(".pi/agent/sessions/a.jsonl", [{"timestamp": 1_735_000_000_000, "message": {"usage": {"totalTokens": 4}}}])
        meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_735_000_100_000)
        self.assertEqual(json.loads(self.index.read_text())["schemaVersion"], 3)

    def test_run_audit_uses_paths_home_for_index(self):
        scripts_dir = str(ROOT / "skills/orca-doctor/scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        cli_spec = importlib.util.spec_from_file_location("token_meter_cli_test", ROOT / "skills/orca-doctor/scripts/orca_doctor_cli.py")
        cli = importlib.util.module_from_spec(cli_spec)
        assert cli_spec and cli_spec.loader
        sys.modules["token_meter_cli_test"] = cli
        cli_spec.loader.exec_module(cli)
        paths = cli.DoctorPaths("/nonexistent", "/nonexistent", self.home, self.home, self.home / "config", self.home / "db", home=self.home)
        cli.run_audit(paths, include_fleet=False)
        self.assertTrue((self.home / ".local/state/orca-doctor/token-usage-index.json").is_file())

    def test_index_hit_and_mtime_change(self):
        path = self.write_jsonl(".pi/agent/sessions/a.jsonl", [{"message": {"usage": {"totalTokens": 4}}}])
        first = meter.collect_machine_token_usage(self.home, index_path=self.index)
        second = meter.collect_machine_token_usage(self.home, index_path=self.index)
        self.assertEqual(first["totalTokens"], second["totalTokens"])
        path.write_text(path.read_text() + json.dumps({"message": {"usage": {"totalTokens": 6}}}) + "\n")
        self.assertEqual(meter.collect_machine_token_usage(self.home, index_path=self.index)["totalTokens"], 10)

    def test_budget_sets_partial_and_next_pass_resumes(self):
        for i in range(5):
            self.write_jsonl(f".pi/agent/sessions/{i}.jsonl", [{"message": {"usage": {"totalTokens": 1}}}])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, time_budget_sec=0)
        self.assertTrue(result["partial"])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, time_budget_sec=10)
        self.assertFalse(result["partial"])
        self.assertEqual(result["totalTokens"], 5)

    def test_tier_boundaries_and_short_sample(self):
        self.assertEqual(meter.grade_for_monthly(35_000_000_000), "SSS")
        self.assertEqual(meter.grade_for_monthly(15_700_000_000), "SS")
        self.assertEqual(meter.grade_for_monthly(3_000_000_000), "S")
        self.assertEqual(meter.grade_for_monthly(600_000_000), "A")
        self.assertEqual(meter.grade_for_monthly(100_000_000), "B")
        self.assertEqual(meter.grade_for_monthly(10_000_000), "C")
        self.assertEqual(meter.tier_for_monthly(30_000_000_000), {
            "zh": "SSS级 全时无人舰队 · 全球 Top <0.01%",
            "en": "SSS-Tier 24/7 Unattended Fleet · Global Top <0.01%",
        })
        self.assertEqual(meter.tier_for_monthly(8_000_000_000), {
            "zh": "SS级 自治舰队 · 全球 Top 0.01%–0.1%",
            "en": "SS-Tier Autonomous Fleet · Global Top 0.01%–0.1%",
        })
        self.assertEqual(meter.tier_for_monthly(1_500_000_000), {
            "zh": "S级 多路并行编排 · 全球 Top 0.1%–1%",
            "en": "S-Tier Parallel Orchestrator · Global Top 0.1%–1%",
        })
        self.assertEqual(meter.tier_for_monthly(300_000_000), {
            "zh": "A级 重度开发单兵 · 全球 Top 1%–5%",
            "en": "A-Tier Heavy Agentic Builder · Global Top 1%–5%",
        })
        self.assertEqual(meter.tier_for_monthly(50_000_000), {
            "zh": "B级 日常编码主力 · 全球 Top 5%–25%",
            "en": "B-Tier Daily Coding Mainstay · Global Top 5%–25%",
        })
        self.assertEqual(meter.tier_for_monthly(49_999_999), {
            "zh": "C级 轻度对话辅助 · 全球常规 75%",
            "en": "C-Tier Light Chat & Assist · Global Mainstream 75%",
        })
        self.write_jsonl(".pi/agent/sessions/a.jsonl", [{"timestamp": 1_700_000_000_000, "message": {"usage": {"totalTokens": 30}}}])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=1_700_000_001_000)
        self.assertTrue(result["samplePeriodShort"])
        self.assertEqual(result["activeSpanDays"], 3.0)

    def test_peak_daily_splits_codex_cross_day_deltas(self):
        day1 = 1_735_603_200_000  # 2024-12-21 local afternoon
        day2 = day1 + 86_400_000
        self.write_jsonl(".codex/sessions/a.jsonl", [
            {"timestamp": day1, "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 100}}}},
            {"timestamp": day2, "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 350}}}},
        ])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=day2 + 1000)
        self.assertEqual(result["peakDailyTokens"], 250)
        self.assertEqual(result["peakDailyDate"], meter._local_day(day2))
        self.assertEqual(result["peakDailyYi"], 0.0)

    def test_peak_daily_dedupes_message_ids_and_returns_grade_scale(self):
        ts = 1_735_603_200_000
        self.write_jsonl(".claude/projects/p/a.jsonl", [
            {"id": "m1", "timestamp": ts, "message": {"usage": {"input_tokens": 10, "output_tokens": 5}}},
            {"id": "m1", "timestamp": ts, "message": {"usage": {"input_tokens": 30, "output_tokens": 15}}},
        ])
        result = meter.collect_machine_token_usage(self.home, index_path=self.index, now_ms=ts + 1000)
        self.assertEqual(result["peakDailyTokens"], 45)
        self.assertEqual(result["gradeScale"], ["SSS", "SS", "S", "A", "B", "C"])

    def test_static_runtime_and_panel_contract(self):
        release = (ROOT / "scripts/release_pipeline.py").read_text(encoding="utf-8")
        panel = (ROOT / "panel/doctor.js").read_text(encoding="utf-8")
        self.assertIn("skills/orca-doctor/scripts/token_usage_meter.py", release)
        self.assertIn("machineTokenUsage", panel)
        self.assertIn("machineTokenEngineNames", panel)

    def test_cli_help_does_not_write_bytecode_without_environment_override(self):
        scripts = self.home / "scripts"
        shutil.copytree(
            ROOT / "skills/orca-doctor/scripts",
            scripts,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        env = os.environ.copy()
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        cli = scripts / "orca_doctor_cli.py"
        result = subprocess.run(
            ["python3", str(cli), "--help"],
            cwd=scripts,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        generated = [path for path in scripts.rglob("*") if path.name == "__pycache__" or path.suffix == ".pyc"]
        self.assertEqual(generated, [])


if __name__ == "__main__":
    unittest.main()
