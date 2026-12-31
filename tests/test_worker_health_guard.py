"""Tests for worker early-failure, stale in-progress item, and default model/quota route health checks."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CLI_PATH = ROOT / "skills" / "orca-doctor" / "scripts" / "orca_doctor_cli.py"
WH_PATH = ROOT / "skills" / "orca-doctor" / "scripts" / "worker_health.py"
PRECHECK_PATH = ROOT / "scripts" / "orca-doctor-precheck.py"
SCRIPTS_DIR = str(CLI_PATH.parent)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cli = _load_module("orca_doctor_cli_wh_test", CLI_PATH)
wh = _load_module("orca_doctor_worker_health_test", WH_PATH)
precheck = _load_module("orca_doctor_precheck_wh_test", PRECHECK_PATH)

NOW_MS = 1_798_681_200_000  # 2026-12-31 09:40:00 +08:00 (2026-12-31T01:40:00Z)
HOUR_MS = 3_600_000
MIN_MS = 60_000


def _iso_utc(ms: int) -> str:
    import datetime

    dt = datetime.datetime.fromtimestamp(ms / 1000.0, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _init_mock_env(root: Path) -> dict[str, Path]:
    support = root / "orca-support"
    prof_dir = support / "profiles" / "local-default"
    prof_dir.mkdir(parents=True, exist_ok=True)
    oc_dir = root / ".local" / "share" / "opencode"
    oc_log_dir = oc_dir / "log"
    oc_cfg_dir = root / ".config" / "opencode"
    oc_log_dir.mkdir(parents=True, exist_ok=True)
    oc_cfg_dir.mkdir(parents=True, exist_ok=True)

    orch_db = support / "orchestration.db"
    with sqlite3.connect(orch_db) as c:
        c.execute(
            """CREATE TABLE dispatch_contexts (
                id TEXT PRIMARY KEY, task_id TEXT, status TEXT, last_failure TEXT,
                termination_reason TEXT, assignee_orca_session_id TEXT,
                dispatched_at TEXT, completed_at TEXT, created_at TEXT, last_heartbeat_at TEXT
            )"""
        )
        c.execute(
            """CREATE TABLE worker_dispatches (
                dispatch_id TEXT PRIMARY KEY, state TEXT, stage TEXT, last_error TEXT,
                worktree_id TEXT, updated_at TEXT, start_options TEXT
            )"""
        )

    sess_db = support / "agent-session-domain.db"
    with sqlite3.connect(sess_db) as c:
        c.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
        c.execute(
            "CREATE TABLE journal_items (session_id TEXT, ordinal INTEGER, kind TEXT, payload_json TEXT)"
        )

    items_db = support / "bot-items.sqlite"
    with sqlite3.connect(items_db) as c:
        c.execute(
            """CREATE TABLE items (
                uid TEXT PRIMARY KEY, number INTEGER, owner_bot_id TEXT, chat_id TEXT,
                title TEXT, status TEXT, created_at INTEGER, updated_at INTEGER, last_activity_at INTEGER
            )"""
        )
        c.execute(
            "CREATE TABLE item_links (item_uid TEXT, kind TEXT, ref TEXT, added_event INTEGER)"
        )
        c.execute(
            "CREATE TABLE item_events (id INTEGER PRIMARY KEY, item_uid TEXT, kind TEXT, actor TEXT, data TEXT, created_at INTEGER)"
        )

    prof_db = prof_dir / "profile-state.db"
    with sqlite3.connect(prof_db) as c:
        c.execute("CREATE TABLE profile_state_documents (domain TEXT PRIMARY KEY, payload TEXT)")
        c.execute("CREATE TABLE profile_state_document_parts (domain TEXT, part_key TEXT, payload TEXT)")
        c.execute(
            "INSERT INTO profile_state_documents VALUES ('bots', ?)",
            (
                json.dumps(
                    [
                        {
                            "id": "bot-builder-1",
                            "name": "worker-bot",
                            "folder": "worker-bot",
                            "agent": "opencode",
                            "folderWorkspaceId": "ws-builder-1",
                            "paused": False,
                            "launch": {"model": "zhipuai-coding-plan/glm-5.4"},
                        },
                        {
                            "id": "bot-grok-1",
                            "name": "pool-bot",
                            "folder": "pool-bot",
                            "agent": "grok",
                            "folderWorkspaceId": "ws-grok-1",
                            "paused": False,
                            "launch": {"model": "grok-4.7"},
                        },
                    ]
                ),
            ),
        )

    oc_db = oc_dir / "opencode.db"
    with sqlite3.connect(oc_db) as c:
        c.execute(
            """CREATE TABLE session (
                id TEXT PRIMARY KEY, directory TEXT, model TEXT,
                time_created INTEGER, time_updated INTEGER, tokens_output INTEGER
            )"""
        )
        c.execute(
            "CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT)"
        )
        c.execute(
            "CREATE TABLE part (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT)"
        )

    return {
        "home": root,
        "support": support,
        "orch_db": orch_db,
        "sess_db": sess_db,
        "items_db": items_db,
        "prof_db": prof_db,
        "oc_db": oc_db,
        "oc_log_dir": oc_log_dir,
        "oc_cfg_dir": oc_cfg_dir,
    }


def _run_checks(
    env: dict[str, Path],
    *,
    now_ms: int = NOW_MS,
    lang: str = "zh",
    active_wt_paths: set[str] | None = None,
    enabled_automations: list[dict] | None = None,
    quota_ledger_path: Path | None = None,
):
    paths = cli.DoctorPaths(
        orca_bin="/nonexistent/orca",
        cleannest_bin="/nonexistent/cleannest",
        orca_support_dir=env["support"],
        orca_bots_dir=env["home"] / ".orca" / "bots",
        codex_config_path=env["home"] / ".codex" / "config.toml",
        cleannest_metrics_db=env["home"] / "metrics.sqlite3",
        home=env["home"],
        opencode_db_path=env["oc_db"],
        opencode_log_dir=env["oc_log_dir"],
        opencode_config_dir=env["oc_cfg_dir"],
        quota_ledger_path=quota_ledger_path,
    )
    wh_findings, wh_details, route_errs, healthy_prov = wh.check_worker_and_item_health(
        orca_support_dir=paths.orca_support_dir,
        opencode_db_path=paths.opencode_db_path,
        opencode_log_dir=paths.opencode_log_dir,
        now_ms=now_ms,
        lang=lang,
        active_worktree_paths=active_wt_paths or set(),
        enabled_automations=enabled_automations or [],
        open_sqlite_ro=cli._open_sqlite_ro,
        resolve_support_file=lambda *parts: cli._resolve_support_file(paths, *parts),
        load_profile_bots=cli._load_profile_bots,
        is_protected_path=cli.is_protected_path,
        redact_text=cli.redact_text,
        home=paths.home,
    )
    mr_findings, mr_details = wh.check_model_route_health(
        opencode_config_dir=paths.opencode_config_dir,
        quota_ledger_path=paths.quota_ledger_path,
        enabled_automations=enabled_automations or [],
        recent_route_errors=route_errs,
        healthy_provider_ts=healthy_prov,
        now_ms=now_ms,
        lang=lang,
        open_sqlite_ro=cli._open_sqlite_ro,
        resolve_support_file=lambda *parts: cli._resolve_support_file(paths, *parts),
        load_profile_bots=cli._load_profile_bots,
        read_launch_model=cli._read_launch_model,
        is_protected_path=cli.is_protected_path,
        redact_text=cli.redact_text,
        home=paths.home,
    )
    return wh_findings, mr_findings, wh_details, mr_details


class WorkerHealthGuardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.env = _init_mock_env(Path(self._tmp.name))

    def test_healthy_environment_is_completely_silent_in_zh_and_en(self):
        (self.env["oc_cfg_dir"] / "opencode.jsonc").write_text(
            '// Default model\n{\n  "model": "zhipuai-coding-plan/glm-5.4",\n}\n',
            encoding="utf-8",
        )
        with sqlite3.connect(self.env["oc_db"]) as c:
            c.execute(
                "INSERT INTO session VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "ses_healthy_1",
                    str(self.env["home"] / "proj"),
                    json.dumps({"providerID": "zhipuai-coding-plan", "id": "glm-5.4"}),
                    NOW_MS - 30 * MIN_MS,
                    NOW_MS - 5 * MIN_MS,
                    4200,
                ),
            )
        for lang in ("zh", "en"):
            wh_f, mr_f, _, _ = _run_checks(self.env, lang=lang)
            self.assertEqual(wh_f, [], f"Expected 0 worker/item findings in {lang}")
            self.assertEqual(mr_f, [], f"Expected 0 model route findings in {lang}")

    def test_reproduces_opencode_quota_crash_and_6h_stale_item(self):
        crash_start = NOW_MS - 6 * HOUR_MS
        crash_err = crash_start + 5_200
        ws_path = f"{self.env['home']}/.orca/workspace/sample-vote-page-20261231"

        # opencode.jsonc still pointing at exhausted provider
        (self.env["oc_cfg_dir"] / "opencode.jsonc").write_text(
            '/* default config */\n{\n  "model": "opencode-go/deepseek-v4.1-flash",\n}\n',
            encoding="utf-8",
        )
        # opencode.db session lived 5s with 0 output tokens
        with sqlite3.connect(self.env["oc_db"]) as c:
            c.execute(
                "INSERT INTO session VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "ses_early_fail_01",
                    str(self.env["home"]),
                    json.dumps({"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}),
                    crash_start,
                    crash_start + 50,
                    0,
                ),
            )
            c.execute(
                "INSERT INTO part VALUES (?, ?, ?, ?)",
                (
                    "prt_1",
                    "ses_early_fail_01",
                    crash_start + 10,
                    json.dumps({"type": "text", "text": f"Build feature inside `{ws_path}/`"}),
                ),
            )
        # opencode.log records AI_APICallError 5 seconds after start
        (self.env["oc_log_dir"] / "opencode.log").write_text(
            f'timestamp={_iso_utc(crash_err)} level=ERROR run=run_sample01 message="stream error" '
            'providerID=opencode-go modelID=deepseek-v4.1-flash session.id=ses_early_fail_01 '
            'small=false agent=build mode=primary '
            'error.error="AI_APICallError: OpenCode Go usage limit reached (monthly, resets in 8d 9h)."\n',
            encoding="utf-8",
        )
        # item #101 stays working for 6h with no further progress
        with sqlite3.connect(self.env["items_db"]) as c:
            c.execute(
                "INSERT INTO items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "uid-101",
                    101,
                    "bot-builder-1",
                    "chat-101",
                    "Sample vote page task",
                    "working",
                    crash_start - 3_000,
                    crash_start + 5_000,
                    crash_start + 5_000,
                ),
            )
            c.execute(
                "INSERT INTO item_events VALUES (?, ?, ?, ?, ?, ?)",
                (
                    1,
                    "uid-101",
                    "status",
                    "bot",
                    json.dumps({"note": f"Started opencode worker in {ws_path}"}),
                    crash_start + 5_000,
                ),
            )

        wh_f, mr_f, _, _ = _run_checks(self.env, lang="zh")
        wh_ids = {f["id"]: f for f in wh_f}
        self.assertTrue(any(fid.startswith("worker-early-failure-") for fid in wh_ids), wh_ids)
        early = next(f for fid, f in wh_ids.items() if fid.startswith("worker-early-failure-"))
        self.assertEqual(early["severity"], "error")
        self.assertIn("额度耗尽", early["title"])
        self.assertIn("5s", early["evidence"])

        self.assertIn("item-dead-worker-101", wh_ids)
        self.assertEqual(wh_ids["item-dead-worker-101"]["severity"], "error")
        self.assertIn("#101", wh_ids["item-dead-worker-101"]["title"])

        self.assertTrue(any(f["id"].startswith("model-route-unhealthy-") for f in mr_f), mr_f)
        self.assertEqual(mr_f[0]["severity"], "error")
        self.assertIn("opencode-go", mr_f[0]["title"])

    def test_detects_auth_failed_and_model_route_errors_on_dispatches(self):
        t1 = NOW_MS - 40 * MIN_MS
        t2 = NOW_MS - 30 * MIN_MS
        with sqlite3.connect(self.env["orch_db"]) as c:
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "ctx_auth_fail",
                    "task_a",
                    "failed",
                    "HTTP 401 unauthorized: invalid_api_key",
                    None,
                    "sess-auth",
                    _iso_utc(t1),
                    _iso_utc(t1 + 4_000),
                    _iso_utc(t1),
                    None,
                ),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_auth_fail", "failed", "settled", "", "wt-auth", _iso_utc(t1 + 4_000), "{}"),
            )
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "ctx_model_err",
                    "task_m",
                    "failed",
                    "ProviderModelNotFoundError: model not found",
                    None,
                    "sess-model",
                    _iso_utc(t2),
                    _iso_utc(t2 + 3_000),
                    _iso_utc(t2),
                    None,
                ),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_model_err", "failed", "settled", "", "wt-model", _iso_utc(t2 + 3_000), "{}"),
            )
        with sqlite3.connect(self.env["sess_db"]) as c:
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                (
                    "sess-auth",
                    json.dumps(
                        {
                            "provider": "openai",
                            "options": {"model": "openai/gpt-bad"},
                            "createdAt": t1,
                            "updatedAt": t1 + 4_000,
                            "lastTurn": {"state": "settled", "outcome": "failure"},
                        }
                    ),
                ),
            )
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                (
                    "sess-model",
                    json.dumps(
                        {
                            "provider": "custom-prov",
                            "options": {"model": "custom-prov/missing-model"},
                            "createdAt": t2,
                            "updatedAt": t2 + 3_000,
                            "lastTurn": {"state": "settled", "outcome": "failure"},
                        }
                    ),
                ),
            )

        wh_f, _, _, _ = _run_checks(self.env, lang="en")
        by_ev = {f["evidence"]: f for f in wh_f}
        self.assertEqual(len(wh_f), 2)
        self.assertTrue(any("category=auth_failed" in ev and f["severity"] == "error" for ev, f in by_ev.items()))
        self.assertTrue(any("category=model_route_error" in ev and f["severity"] == "error" for ev, f in by_ev.items()))

    def test_suppresses_early_failure_when_recovered_by_new_worker_or_item_done(self):
        fail_ts = NOW_MS - 3 * HOUR_MS
        recover_ts = NOW_MS - 20 * MIN_MS
        with sqlite3.connect(self.env["orch_db"]) as c:
            # Case 1: item recovered by newer healthy worker
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_old_fail", "t1", "failed", "quota exceeded", None, "s1", _iso_utc(fail_ts), _iso_utc(fail_ts + 5000), _iso_utc(fail_ts), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_old_fail", "failed", "settled", "", "wt-rec", _iso_utc(fail_ts + 5000), "{}"),
            )
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_new_ok", "t2", "dispatched", None, None, "s2", _iso_utc(recover_ts), None, _iso_utc(recover_ts), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_new_ok", "ready", "input_accepted", None, "wt-rec", _iso_utc(recover_ts), "{}"),
            )
            # Case 2: item already done
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_done_fail", "t3", "failed", "401 unauthorized", None, "s3", _iso_utc(fail_ts), _iso_utc(fail_ts + 3000), _iso_utc(fail_ts), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_done_fail", "failed", "settled", "", "wt-done", _iso_utc(fail_ts + 3000), "{}"),
            )
        with sqlite3.connect(self.env["sess_db"]) as c:
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                ("s2", json.dumps({"createdAt": recover_ts, "updatedAt": NOW_MS - 10_000, "lastTurn": {"state": "open"}})),
            )
        with sqlite3.connect(self.env["items_db"]) as c:
            c.execute("INSERT INTO items VALUES ('u1', 101, 'bot-builder-1', 'c1', 'Recovered task', 'working', ?, ?, ?)", (fail_ts, recover_ts, recover_ts))
            c.execute("INSERT INTO item_links VALUES ('u1', 'dispatch', 'ctx_old_fail', 1)")
            c.execute("INSERT INTO item_links VALUES ('u1', 'dispatch', 'ctx_new_ok', 2)")
            c.execute("INSERT INTO items VALUES ('u2', 102, 'bot-builder-1', 'c2', 'Done task', 'done', ?, ?, ?)", (fail_ts, recover_ts, recover_ts))
            c.execute("INSERT INTO item_links VALUES ('u2', 'dispatch', 'ctx_done_fail', 3)")

        wh_f, _, _, _ = _run_checks(self.env)
        self.assertEqual(wh_f, [])

    def test_active_in_progress_and_passive_statuses_never_false_alarm_while_stale_items_do(self):
        with sqlite3.connect(self.env["items_db"]) as c:
            # Active working item (recent open turn) -> NO alert
            c.execute("INSERT INTO items VALUES ('u-act', 201, 'bot-builder-1', 'c-act', 'Active work', 'working', ?, ?, ?)", (NOW_MS - 4 * HOUR_MS, NOW_MS - 4 * HOUR_MS, NOW_MS - 4 * HOUR_MS))
            c.execute("INSERT INTO item_links VALUES ('u-act', 'dispatch', 'ctx_live', 1)")
            # Passive statuses (waiting / needs_you / planned / done / canceled) -> NO alert
            for idx, st in enumerate(("waiting", "needs_you", "needs-you", "planned", "done", "canceled"), start=202):
                c.execute("INSERT INTO items VALUES (?, ?, 'bot-builder-1', ?, ?, ?, ?, ?, ?)", (f"u-{st}", idx, f"c-{st}", f"Passive {st}", st, NOW_MS - 20 * HOUR_MS, NOW_MS - 20 * HOUR_MS, NOW_MS - 20 * HOUR_MS))
            # Automation-backed tracking item -> NO alert
            c.execute("INSERT INTO items VALUES ('u-auto', 210, 'bot-builder-1', 'c-auto', 'Recurring watch', 'working', ?, ?, ?)", (NOW_MS - 10 * HOUR_MS, NOW_MS - 10 * HOUR_MS, NOW_MS - 10 * HOUR_MS))
            c.execute("INSERT INTO item_links VALUES ('u-auto', 'automation', 'auto-enabled-1', 1)")
            # Truly stale recent in_progress item (4h silent) -> warning
            c.execute("INSERT INTO items VALUES ('u-stale', 211, 'bot-builder-1', 'c-stale', 'Silently stuck', 'in_progress', ?, ?, ?)", (NOW_MS - 4 * HOUR_MS, NOW_MS - 4 * HOUR_MS, NOW_MS - 4 * HOUR_MS))
            # Legacy >72h stale items (2 items) -> 1 aggregated warning
            c.execute("INSERT INTO items VALUES ('u-leg1', 212, 'bot-builder-1', 'c-leg1', 'Old 1', 'working', ?, ?, ?)", (NOW_MS - 100 * HOUR_MS, NOW_MS - 100 * HOUR_MS, NOW_MS - 100 * HOUR_MS))
            c.execute("INSERT INTO items VALUES ('u-leg2', 213, 'bot-builder-1', 'c-leg2', 'Old 2', 'working', ?, ?, ?)", (NOW_MS - 120 * HOUR_MS, NOW_MS - 120 * HOUR_MS, NOW_MS - 120 * HOUR_MS))

        with sqlite3.connect(self.env["orch_db"]) as c:
            c.execute("INSERT INTO dispatch_contexts VALUES ('ctx_live', 'tl', 'dispatched', NULL, NULL, 's-live', ?, NULL, ?, NULL)", (_iso_utc(NOW_MS - 3 * HOUR_MS), _iso_utc(NOW_MS - 3 * HOUR_MS)))
            c.execute("INSERT INTO worker_dispatches VALUES ('ctx_live', 'ready', 'input_accepted', NULL, 'wt-live', ?, '{}')", (_iso_utc(NOW_MS - 5 * MIN_MS),))
        with sqlite3.connect(self.env["sess_db"]) as c:
            c.execute("INSERT INTO agent_session_records VALUES ('s-live', ?)", (json.dumps({"createdAt": NOW_MS - 3 * HOUR_MS, "updatedAt": NOW_MS - 60_000, "lastTurn": {"state": "open"}}),))

        wh_f, _, _, _ = _run_checks(
            self.env,
            enabled_automations=[{"id": "auto-enabled-1", "name": "Watch", "enabled": True, "agentId": "pi"}],
        )
        ids = {f["id"] for f in wh_f}
        self.assertEqual(ids, {"item-stale-in-progress-211", "item-legacy-stale-summary"})

    def test_default_model_route_check_alerts_when_pointing_to_exhausted_provider_and_clears_after_switch(self):
        err_ts = NOW_MS - 2 * HOUR_MS
        (self.env["oc_log_dir"] / "opencode.log").write_text(
            f'timestamp={_iso_utc(err_ts)} level=ERROR run=aa11bb22 message="stream error" '
            'providerID=opencode-go modelID=deepseek-v4.1-flash session.id=ses_old_1 '
            'error.error="AI_APICallError: OpenCode Go usage limit reached"\n',
            encoding="utf-8",
        )
        cfg_file = self.env["oc_cfg_dir"] / "opencode.jsonc"
        # Include a synthetic credential key in config to verify parser never surfaces it.
        fake_key = "sk-" + "dummySecretValue999999"
        cfg_file.write_text(
            f'{{\n  // active default\n  "model": "opencode-go/deepseek-v4.1-flash",\n  "apiKey": "{fake_key}",\n}}\n',
            encoding="utf-8",
        )

        _, mr_f, _, _ = _run_checks(self.env)
        self.assertEqual(len(mr_f), 1)
        self.assertEqual(mr_f[0]["severity"], "error")
        self.assertNotIn(fake_key, json.dumps(mr_f))

        # Switching default model to healthy provider clears the finding completely.
        cfg_file.write_text('{"model": "zhipuai-coding-plan/glm-5.4"}\n', encoding="utf-8")
        _, mr_f_after, _, _ = _run_checks(self.env)
        self.assertEqual(mr_f_after, [])

    def test_quota_ledger_flags_disabled_or_stop_threshold_routes_and_skips_when_unset(self):
        ledger_file = self.env["home"] / "quota-ledger.json"
        ledger_file.write_text(
            json.dumps(
                {
                    "bots": [
                        {
                            "id": "bot:pool-bot",
                            "name": "pool-bot",
                            "engine": "grok",
                            "model": "grok-4.7",
                            "enabled": True,
                            "remaining_pct": 2.0,
                            "stop_threshold_pct": 20.0,
                        },
                        {
                            "id": "bot:disabled-pool",
                            "name": "disabled-pool",
                            "engine": "opencode",
                            "model": "legacy-prov/model-x",
                            "enabled": False,
                            "remaining_pct": 100.0,
                            "stop_threshold_pct": 5.0,
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.env["oc_cfg_dir"] / "opencode.json").write_text(
            json.dumps({"model": "legacy-prov/model-x"}), encoding="utf-8"
        )
        autos = [
            {"id": "a1", "name": "Daily Grok Job", "enabled": True, "agentId": "grok", "workspaceId": "folder:ws-grok-1"}
        ]

        # Without ledger configured -> silent (no observed errors)
        _, mr_none, _, _ = _run_checks(self.env, enabled_automations=autos, quota_ledger_path=None)
        self.assertEqual(mr_none, [])

        # Missing ledger path -> silent
        _, mr_missing, _, _ = _run_checks(
            self.env, enabled_automations=autos, quota_ledger_path=self.env["home"] / "does-not-exist.json"
        )
        self.assertEqual(mr_missing, [])

        # With ledger configured -> detects BOTH disabled default model and stop-threshold pool
        _, mr_hit, _, _ = _run_checks(self.env, enabled_automations=autos, quota_ledger_path=ledger_file)
        self.assertEqual(len(mr_hit), 2)
        titles = " ".join(f["title"] for f in mr_hit)
        self.assertIn("legacy-prov/model-x", titles)
        self.assertIn("grok-4.7", titles)

    def test_redacts_secrets_and_bearer_tokens_in_error_findings(self):
        fail_ts = NOW_MS - 20 * MIN_MS
        fake_sk = "sk-" + "abcDEF1234567890xyz"
        fake_bearer = "Bearer " + "eyJhbGciOiJIUzI1NiJ9.secretpayload"
        with sqlite3.connect(self.env["orch_db"]) as c:
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "ctx_secret_leak",
                    "t_sec",
                    "failed",
                    f"401 unauthorized key={fake_sk} header={fake_bearer}",
                    None,
                    "s_sec",
                    _iso_utc(fail_ts),
                    _iso_utc(fail_ts + 2_000),
                    _iso_utc(fail_ts),
                    None,
                ),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_secret_leak", "failed", "settled", "", "wt-sec", _iso_utc(fail_ts + 2_000), "{}"),
            )

        wh_f, _, _, _ = _run_checks(self.env)
        self.assertEqual(len(wh_f), 1)
        dumped = json.dumps(wh_f, ensure_ascii=False)
        self.assertNotIn(fake_sk, dumped)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", dumped)
        self.assertIn("<REDACTED>", dumped)

    def test_manifest_adds_no_new_capabilities_and_precheck_forwards_quota_ledger(self):
        manifest = json.loads((ROOT / "orca-plugin.json").read_text(encoding="utf-8"))
        cap_kinds = [c["kind"] for c in manifest.get("capabilities", [])]
        self.assertEqual(
            cap_kinds,
            ["workspace:read", "agent:read", "storage:own", "settings:own", "notifications:show"],
        )
        # Ensure precheck forwards ORCA_DOCTOR_QUOTA_LEDGER cleanly without hardcoded private paths.
        precheck_src = PRECHECK_PATH.read_text(encoding="utf-8")
        self.assertNotIn("fleet-route", precheck_src)
        self.assertNotIn("/Users/", precheck_src)

        captured_env = {}

        def fake_run(cmd, **kwargs):
            captured_env.update(kwargs.get("env") or {})
            return mock.Mock(stdout=json.dumps({"findings": [], "telemetry": {}, "vitals": {}}), returncode=0)

        with mock.patch.object(precheck.subprocess, "run", side_effect=fake_run):
            res = precheck.run_doctor_audit(timeout=5, quota_ledger="/tmp/custom-ledger.json")
        self.assertIsInstance(res, dict)
        self.assertEqual(captured_env.get("ORCA_DOCTOR_QUOTA_LEDGER"), "/tmp/custom-ledger.json")

    def test_run_audit_end_to_end_integrates_worker_item_and_route_findings_in_zh_and_en(self):
        crash_start = NOW_MS - 4 * HOUR_MS
        (self.env["oc_cfg_dir"] / "opencode.jsonc").write_text(
            '{"model": "opencode-go/deepseek-v4.1-flash"}\n', encoding="utf-8"
        )
        (self.env["oc_log_dir"] / "opencode.log").write_text(
            f'timestamp={_iso_utc(crash_start + 4_000)} level=ERROR run=e2e12345 message="stream error" '
            'providerID=opencode-go modelID=deepseek-v4.1-flash session.id=ses_e2e_crash '
            'error.error="AI_APICallError: OpenCode Go usage limit reached"\n',
            encoding="utf-8",
        )
        with sqlite3.connect(self.env["oc_db"]) as c:
            c.execute(
                "INSERT INTO session VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "ses_e2e_crash",
                    str(self.env["home"] / "repo-a"),
                    json.dumps({"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}),
                    crash_start,
                    crash_start + 4_000,
                    0,
                ),
            )
        paths = cli.DoctorPaths(
            orca_bin="/nonexistent/orca",
            cleannest_bin="/nonexistent/cleannest",
            orca_support_dir=self.env["support"],
            orca_bots_dir=self.env["home"] / ".orca" / "bots",
            codex_config_path=self.env["home"] / ".codex" / "config.toml",
            cleannest_metrics_db=self.env["home"] / "metrics.sqlite3",
            home=self.env["home"],
            opencode_db_path=self.env["oc_db"],
            opencode_log_dir=self.env["oc_log_dir"],
            opencode_config_dir=self.env["oc_cfg_dir"],
            quota_ledger_path=None,
        )

        def fake_orca_json(_paths, args, timeout=12):
            if args[:2] == ["status", "--json"]:
                return True, {"app": {"running": True, "pid": 123}, "runtime": {"reachable": True, "state": "ready"}, "graph": {"state": "ready"}}, ""
            if args[:2] == ["automations", "list"]:
                return True, {"automations": []}, ""
            if args[:2] == ["worktree", "ps"]:
                return True, {"worktrees": []}, ""
            return False, None, ""

        for lang in ("zh", "en"):
            with mock.patch.object(cli, "_now_ms", return_value=NOW_MS), \
                 mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca_json), \
                 mock.patch.object(cli, "run_auto_slim", return_value={"enabled": True, "diskFreeBeforeGiB": 50, "reclaimableBytes": 0, "warnings": []}):
                snap = cli.run_audit(paths, lang=lang, include_fleet=False, skip_machine_tokens=True)
            self.assertEqual(snap["schemaVersion"], 1)
            self.assertEqual(snap["language"], lang)
            self.assertEqual(len(snap["dimensions"]), 7)
            fids = {f["id"] for f in snap["findings"]}
            self.assertTrue(any(x.startswith("worker-early-failure-") for x in fids), fids)
            self.assertTrue(any(x.startswith("model-route-unhealthy-") for x in fids), fids)
            dims = {d["id"]: d["status"] for d in snap["dimensions"]}
            self.assertEqual(dims["runtime_watchdog"], "error")
            self.assertEqual(dims["automation_health"], "error")

    def test_p1_1_multi_provider_ledger_does_not_false_alarm_healthy_opencode_automation(self):
        ledger_file = self.env["home"] / "multi-prov-ledger.json"
        ledger_file.write_text(
            json.dumps(
                {
                    "bots": [
                        {
                            "id": "bot:healthy-oc",
                            "name": "healthy-oc",
                            "engine": "opencode",
                            "model": "zhipuai-coding-plan/glm-5.4",
                            "enabled": True,
                            "remaining_pct": 100.0,
                            "stop_threshold_pct": 5.0,
                        },
                        {
                            "id": "bot:exhausted-oc",
                            "name": "exhausted-oc",
                            "engine": "opencode",
                            "model": "opencode-go/deepseek-v4.1-flash",
                            "enabled": False,
                            "remaining_pct": 0.0,
                            "stop_threshold_pct": 5.0,
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.env["oc_cfg_dir"] / "opencode.jsonc").write_text(
            '{"model": "zhipuai-coding-plan/glm-5.4"}\n', encoding="utf-8"
        )
        healthy_autos = [
            {"id": "auto-oc-1", "name": "Healthy Inherited OC Job", "enabled": True, "agentId": "opencode"},
            {
                "id": "auto-oc-2",
                "name": "Healthy Explicit OC Job",
                "enabled": True,
                "agentId": "opencode",
                "model": "zhipuai-coding-plan/glm-5.4",
            },
        ]
        _, mr_healthy, _, _ = _run_checks(self.env, enabled_automations=healthy_autos, quota_ledger_path=ledger_file)
        self.assertEqual(mr_healthy, [])

        # An automation explicitly targeting the disabled/exhausted pool MUST still be caught.
        mixed_autos = healthy_autos + [
            {
                "id": "auto-oc-bad",
                "name": "Bad Provider OC Job",
                "enabled": True,
                "agentId": "opencode",
                "model": "opencode-go/deepseek-v4.1-flash",
            }
        ]
        _, mr_mixed, _, _ = _run_checks(self.env, enabled_automations=mixed_autos, quota_ledger_path=ledger_file)
        self.assertEqual(len(mr_mixed), 1)
        self.assertIn("Bad Provider OC Job", mr_mixed[0]["evidence"])
        self.assertNotIn("Healthy Inherited OC Job", mr_mixed[0]["evidence"])

    def test_p1_2_completed_or_long_running_dispatch_with_stale_last_failure_not_early_crash(self):
        t_old_fail = NOW_MS - 5 * HOUR_MS
        t_start = NOW_MS - 4 * HOUR_MS
        t_end = NOW_MS - 1 * HOUR_MS  # 3h (10800s) runtime
        with sqlite3.connect(self.env["orch_db"]) as c:
            # Earlier real startup crash on wt-long that gets superseded by the completed healthy dispatch
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_early_before", "t0", "failed", "429 rate limit exceeded", None, "s0", _iso_utc(t_old_fail), _iso_utc(t_old_fail + 4_000), _iso_utc(t_old_fail), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_early_before", "failed", "settled", "", "wt-long", _iso_utc(t_old_fail + 4_000), "{}"),
            )
            # Completed 3h healthy dispatch with stale retried last_failure
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_completed_retry", "t1", "completed", "429 rate limit exceeded", None, "s1", _iso_utc(t_start), _iso_utc(t_end), _iso_utc(t_start), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_completed_retry", "succeeded", "settled", "", "wt-long", _iso_utc(t_end), "{}"),
            )
            # Long-running 3h dispatch that actually failed at the end (must NOT be labeled startup crash,
            # but SHOULD still feed provider quota error into Capability 3).
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_long_fail", "t2", "failed", "quota exceeded", None, "s2", _iso_utc(t_start), _iso_utc(t_end), _iso_utc(t_start), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_long_fail", "failed", "settled", "", "wt-other", _iso_utc(t_end), "{}"),
            )
        with sqlite3.connect(self.env["sess_db"]) as c:
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                ("s1", json.dumps({"provider": "prov-ok", "options": {"model": "prov-ok/m1"}, "createdAt": t_start, "updatedAt": t_end, "lastTurn": {"state": "settled", "outcome": "success"}})),
            )
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                ("s2", json.dumps({"provider": "prov-bad", "options": {"model": "prov-bad/m2"}, "createdAt": t_start, "updatedAt": t_end, "lastTurn": {"state": "settled", "outcome": "failure"}})),
            )
        (self.env["oc_cfg_dir"] / "opencode.jsonc").write_text('{"model": "prov-bad/m2"}\n', encoding="utf-8")

        wh_f, mr_f, _, _ = _run_checks(self.env, lang="zh")
        self.assertEqual([f for f in wh_f if f["id"].startswith("worker-early-failure-")], [])
        self.assertEqual(len(mr_f), 1)
        self.assertIn("prov-bad/m2", mr_f[0]["title"])

    def test_p1_3_item_recovered_by_completed_healthy_worker_suppresses_item_dead_worker(self):
        fail_ts = NOW_MS - 3 * HOUR_MS
        ok_start = NOW_MS - 40 * MIN_MS
        ok_done = NOW_MS - 10 * MIN_MS
        ws_path = f"{self.env['home']}/.orca/workspace/recovered-ws-01"

        with sqlite3.connect(self.env["orch_db"]) as c:
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_fail_1", "t1", "failed", "quota exceeded", None, "s_f1", _iso_utc(fail_ts), _iso_utc(fail_ts + 4_000), _iso_utc(fail_ts), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_fail_1", "failed", "settled", "", "wt-item-rec", _iso_utc(fail_ts + 4_000), "{}"),
            )
            c.execute(
                "INSERT INTO dispatch_contexts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("ctx_ok_2", "t2", "completed", None, None, "s_ok2", _iso_utc(ok_start), _iso_utc(ok_done), _iso_utc(ok_start), None),
            )
            c.execute(
                "INSERT INTO worker_dispatches VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ctx_ok_2", "succeeded", "settled", None, "wt-item-rec", _iso_utc(ok_done), "{}"),
            )
        with sqlite3.connect(self.env["sess_db"]) as c:
            c.execute(
                "INSERT INTO agent_session_records VALUES (?, ?)",
                ("s_ok2", json.dumps({"createdAt": ok_start, "updatedAt": ok_done, "lastTurn": {"state": "settled", "outcome": "success"}})),
            )
        with sqlite3.connect(self.env["items_db"]) as c:
            # Case A: item linked to old failed dispatch + newer completed healthy dispatch
            c.execute("INSERT INTO items VALUES ('u-rec-a', 301, 'bot-builder-1', 'c-a', 'Recovered by completed worker', 'working', ?, ?, ?)", (fail_ts, fail_ts, fail_ts))
            c.execute("INSERT INTO item_links VALUES ('u-rec-a', 'dispatch', 'ctx_fail_1', 1)")
            c.execute("INSERT INTO item_links VALUES ('u-rec-a', 'dispatch', 'ctx_ok_2', 2)")
            # Case B: item matched via workspace hint where a newer healthy OpenCode session already succeeded
            c.execute("INSERT INTO items VALUES ('u-rec-b', 302, 'bot-builder-1', 'c-b', 'Recovered via workspace hint', 'working', ?, ?, ?)", (fail_ts, fail_ts, fail_ts))
            c.execute("INSERT INTO item_events VALUES (10, 'u-rec-b', 'status', 'bot', ?, ?)", (json.dumps({"note": f"Started in {ws_path}"}), fail_ts))
        with sqlite3.connect(self.env["oc_db"]) as c:
            c.execute("INSERT INTO session VALUES ('ses_old_bad', ?, ?, ?, ?, ?)", (str(self.env["home"]), json.dumps({"providerID": "opencode-go", "id": "m1"}), fail_ts, fail_ts + 3_000, 0))
            c.execute("INSERT INTO part VALUES ('p1', 'ses_old_bad', ?, ?)", (fail_ts + 100, json.dumps({"text": f"Work in {ws_path}"})))
            c.execute("INSERT INTO session VALUES ('ses_new_good', ?, ?, ?, ?, ?)", (str(self.env["home"]), json.dumps({"providerID": "zhipuai-coding-plan", "id": "glm-5.4"}), ok_start, ok_done, 5500))
            c.execute("INSERT INTO part VALUES ('p2', 'ses_new_good', ?, ?)", (ok_start + 100, json.dumps({"text": f"Resume in {ws_path}/README.md"})))
        (self.env["oc_log_dir"] / "opencode.log").write_text(
            f'timestamp={_iso_utc(fail_ts + 3_000)} level=ERROR run=r01 message="stream error" '
            'providerID=opencode-go modelID=m1 session.id=ses_old_bad error.error="usage limit reached"\n',
            encoding="utf-8",
        )

        wh_f, _, _, _ = _run_checks(self.env)
        ids = {f["id"] for f in wh_f}
        self.assertNotIn("item-dead-worker-301", ids)
        self.assertNotIn("item-dead-worker-302", ids)
        self.assertFalse(any(fid.startswith("worker-early-failure-") for fid in ids), ids)

    def test_p1_4_dirty_non_int_null_data_and_run_audit_exception_isolation(self):
        # Dirty SQLite types + null IDs must never crash either check.
        with sqlite3.connect(self.env["oc_db"]) as c:
            c.execute("INSERT INTO session VALUES ('ses_dirty', ?, 'm1', ?, ?, 'not-an-int')", (str(self.env["home"]), NOW_MS - 10_000, NOW_MS - 5_000))
        with sqlite3.connect(self.env["items_db"]) as c:
            c.execute("INSERT INTO items VALUES ('u-dirty', 401, 'bot-builder-1', 'c-d', 'Dirty', 'working', ?, ?, ?)", (NOW_MS - 10_000, NOW_MS - 10_000, NOW_MS - 10_000))
            c.execute("INSERT INTO item_links VALUES ('u-dirty', 'dispatch', 'ctx_d', 'not-an-int')")
        with sqlite3.connect(self.env["prof_db"]) as c:
            c.execute("UPDATE profile_state_documents SET payload=? WHERE domain='bots'", (json.dumps([{"id": None, "name": None, "agent": "opencode", "paused": False}]),))
        wh_f, mr_f, _, _ = _run_checks(
            self.env,
            enabled_automations=[{"id": None, "name": None, "enabled": True, "agentId": "opencode"}],
        )
        self.assertIsInstance(wh_f, list)
        self.assertIsInstance(mr_f, list)

        # run_audit must isolate exceptions from both checks, redact errors, and ignore env ledger when paths.quota_ledger_path is None.
        fake_sk = "sk-" + "isolatedErrKey12345678"
        paths = cli.DoctorPaths(
            orca_bin="/nonexistent/orca",
            cleannest_bin="/nonexistent/cleannest",
            orca_support_dir=self.env["support"],
            orca_bots_dir=self.env["home"] / ".orca" / "bots",
            codex_config_path=self.env["home"] / ".codex" / "config.toml",
            cleannest_metrics_db=self.env["home"] / "metrics.sqlite3",
            home=self.env["home"],
            opencode_db_path=self.env["oc_db"],
            opencode_log_dir=self.env["oc_log_dir"],
            opencode_config_dir=self.env["oc_cfg_dir"],
            quota_ledger_path=None,
        )

        def fake_orca_json(_paths, args, timeout=12):
            if args[:2] == ["status", "--json"]:
                return True, {"app": {"running": True, "pid": 1}, "runtime": {"reachable": True, "state": "ready"}, "graph": {"state": "ready"}}, ""
            if args[:2] == ["automations", "list"]:
                return True, {"automations": []}, ""
            if args[:2] == ["worktree", "ps"]:
                return True, {"worktrees": []}, ""
            return False, None, ""

        with mock.patch.object(cli, "_now_ms", return_value=NOW_MS), \
             mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca_json), \
             mock.patch.object(cli, "run_auto_slim", return_value={"enabled": True, "diskFreeBeforeGiB": 50, "reclaimableBytes": 0, "warnings": []}), \
             mock.patch.object(cli._WORKER_HEALTH, "check_worker_and_item_health", side_effect=RuntimeError(f"boom {fake_sk}")), \
             mock.patch.object(cli._WORKER_HEALTH, "check_model_route_health", side_effect=RuntimeError(f"route boom {fake_sk}")):
            snap = cli.run_audit(paths, lang="en", include_fleet=False, skip_machine_tokens=True)
        fids = {f["id"] for f in snap["findings"]}
        self.assertIn("worker-health-scan-incomplete", fids)
        self.assertIn("model-route-scan-incomplete", fids)
        dumped = json.dumps(snap)
        self.assertNotIn(fake_sk, dumped)

        # P2-1: Explicit DoctorPaths(quota_ledger_path=None) must NOT be bypassed by ORCA_DOCTOR_QUOTA_LEDGER env.
        seen_ledger = {}

        def capture_route(**kwargs):
            seen_ledger["path"] = kwargs.get("quota_ledger_path")
            return [], []

        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_QUOTA_LEDGER": str(self.env["home"] / "env-ledger.json")}), \
             mock.patch.object(cli, "_now_ms", return_value=NOW_MS), \
             mock.patch.object(cli, "_run_orca_json", side_effect=fake_orca_json), \
             mock.patch.object(cli, "run_auto_slim", return_value={"enabled": True, "diskFreeBeforeGiB": 50, "reclaimableBytes": 0, "warnings": []}), \
             mock.patch.object(cli._WORKER_HEALTH, "check_worker_and_item_health", return_value=([], [], {}, {})), \
             mock.patch.object(cli._WORKER_HEALTH, "check_model_route_health", side_effect=capture_route):
            cli.run_audit(paths, lang="en", include_fleet=False, skip_machine_tokens=True)
        self.assertIsNone(seen_ledger["path"])

    def test_p1_5_redacts_json_keys_cookies_basic_auth_dynamic_names_and_blocks_symlinks_oversize(self):
        # 1. redact_text covers JSON-quoted keys, Cookie header, Authorization: Basic, sk-, Bearer.
        fake_sk = "sk-" + "redactCheck1234567890"
        sample = (
            '{"api_key": "superSecretVal99"} '
            "Cookie: session=abc123secret; csrf=xyz987 "
            "Authorization: Basic dXNlcjpwYXNzMTIzNA== "
            f"{fake_sk}"
        )
        redacted = cli.redact_text(sample)
        for secret in ("superSecretVal99", "abc123secret", "dXNlcjpwYXNzMTIzNA==", fake_sk):
            self.assertNotIn(secret, redacted)
        self.assertIn("<REDACTED>", redacted)

        # 2. Dynamic names (model / ledger pool / automation name) containing sk-... are redacted in findings.
        ledger_file = self.env["home"] / "dyn-name-ledger.json"
        ledger_file.write_text(
            json.dumps(
                {
                    "bots": [
                        {
                            "id": "bot:dyn",
                            "name": f"pool-{fake_sk}",
                            "engine": "opencode",
                            "model": f"bad-prov/{fake_sk}",
                            "enabled": False,
                            "remaining_pct": 0.0,
                            "stop_threshold_pct": 5.0,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (self.env["oc_cfg_dir"] / "opencode.json").write_text(
            json.dumps({"model": f"bad-prov/{fake_sk}"}), encoding="utf-8"
        )
        autos = [{"id": "a-sec", "name": f"Job {fake_sk}", "enabled": True, "agentId": "opencode", "model": f"bad-prov/{fake_sk}"}]
        _, mr_f, _, mr_det = _run_checks(self.env, enabled_automations=autos, quota_ledger_path=ledger_file)
        self.assertEqual(len(mr_f), 1)
        self.assertNotIn(fake_sk, json.dumps({"f": mr_f, "d": mr_det}))
        self.assertIn("<REDACTED>", json.dumps(mr_f))

        # 3. Symlinked config/log/ledger parent dirs and >2 MiB files are refused.
        real_dir = self.env["home"] / "real-target"
        real_dir.mkdir()
        (real_dir / "opencode.json").write_text('{"model": "bad-prov/x"}\n', encoding="utf-8")
        sym_cfg = self.env["home"] / "sym-config"
        sym_cfg.symlink_to(real_dir, target_is_directory=True)
        self.assertEqual(
            wh.read_opencode_default_models(sym_cfg, is_protected_path=cli.is_protected_path, home=self.env["home"]),
            [],
        )
        sym_ledger_parent = self.env["home"] / "sym-ledger-dir"
        sym_ledger_parent.symlink_to(real_dir, target_is_directory=True)
        (real_dir / "ledger.json").write_text(json.dumps({"bots": [{"name": "x", "enabled": False}]}), encoding="utf-8")
        self.assertEqual(
            wh._read_quota_ledger(sym_ledger_parent / "ledger.json", is_protected_path=cli.is_protected_path, home=self.env["home"]),
            [],
        )
        # Oversize (>2 MiB) config and ledger files are refused.
        big_dir = self.env["home"] / "big-dir"
        big_dir.mkdir()
        big_cfg = big_dir / "opencode.json"
        big_cfg.write_text('{"model": "bad/x", "pad": "' + ("a" * (2 * 1024 * 1024 + 64)) + '"}', encoding="utf-8")
        self.assertEqual(
            wh.read_opencode_default_models(big_dir, is_protected_path=cli.is_protected_path, home=self.env["home"]),
            [],
        )
        big_ledger = big_dir / "big-ledger.json"
        big_ledger.write_text('{"bots": [], "pad": "' + ("b" * (2 * 1024 * 1024 + 64)) + '"}', encoding="utf-8")
        self.assertEqual(
            wh._read_quota_ledger(big_ledger, is_protected_path=cli.is_protected_path, home=self.env["home"]),
            [],
        )

    def test_p2_narrow_model_error_soft_deleted_links_exact_worktree_bom_jsonc_and_missing_tok_col(self):
        # P2-2: transient 502/timeout AI_APICallError must not classify as model_route_error.
        self.assertIsNone(wh.classify_worker_error("AI_APICallError: 502 Bad Gateway"))
        self.assertIsNone(wh.classify_worker_error("AI_RetryError: ETIMEDOUT connecting to upstream"))
        self.assertEqual(wh.classify_worker_error("ProviderModelNotFoundError: model not found"), "model_route_error")

        # P2-3: exact worktree segment matching avoids short name collisions like "app" inside "my-app-v2".
        self.assertFalse(wh._worktree_matches("id::/tmp/ws/my-app-v2", name="app"))
        self.assertTrue(wh._worktree_matches("id::/tmp/ws/app", name="app"))
        self.assertTrue(wh._worktree_matches("id::/tmp/ws/my-app-v2", full_path="/tmp/ws/my-app-v2"))

        # P2-3: active_item_links filters out soft-unlinked dead dispatches.
        fail_ts = NOW_MS - 3 * HOUR_MS
        with sqlite3.connect(self.env["orch_db"]) as c:
            c.execute("INSERT INTO dispatch_contexts VALUES ('ctx_unlinked', 'tu', 'failed', 'quota exceeded', NULL, 'su', ?, ?, ?, NULL)", (_iso_utc(fail_ts), _iso_utc(fail_ts + 4_000), _iso_utc(fail_ts)))
            c.execute("INSERT INTO worker_dispatches VALUES ('ctx_unlinked', 'failed', 'settled', '', 'wt-u', ?, '{}')", (_iso_utc(fail_ts + 4_000),))
        with sqlite3.connect(self.env["items_db"]) as c:
            c.execute("CREATE TABLE active_item_links (kind TEXT, ref TEXT, item_uid TEXT)")
            c.execute("INSERT INTO items VALUES ('u-soft', 501, 'bot-builder-1', 'c-soft', 'Unlinked dead worker', 'working', ?, ?, ?)", (NOW_MS - 20 * MIN_MS, NOW_MS - 20 * MIN_MS, NOW_MS - 20 * MIN_MS))
            c.execute("INSERT INTO item_links VALUES ('u-soft', 'dispatch', 'ctx_unlinked', 1)")
            # Not inserted into active_item_links -> treated as unlinked!
        wh_f, _, _, _ = _run_checks(self.env)
        self.assertNotIn("item-dead-worker-501", {f["id"] for f in wh_f})

        # P2-4: UTF-8 BOM + string literal containing ",}" and "//" + trailing comma in JSONC.
        bom_dir = self.env["home"] / "bom-cfg"
        bom_dir.mkdir()
        (bom_dir / "opencode.jsonc").write_text(
            '\ufeff// header comment\n{\n  "note": "keep ,} and https://example.com//x intact",\n  "model": "prov-a/model-1",\n}\n',
            encoding="utf-8",
        )
        models = wh.read_opencode_default_models(bom_dir, is_protected_path=cli.is_protected_path, home=self.env["home"])
        self.assertEqual([m["model"] for m in models], ["prov-a/model-1"])

        # P2-5: legacy opencode.db without tokens_output column still works cleanly.
        legacy_oc_db = self.env["home"] / "legacy-opencode.db"
        with sqlite3.connect(legacy_oc_db) as c:
            c.execute("CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, model TEXT, time_created INTEGER, time_updated INTEGER)")
            c.execute("INSERT INTO session VALUES ('ses_no_tok', ?, 'opencode-go/m1', ?, ?)", (str(self.env["home"] / "p"), NOW_MS - 20 * MIN_MS, NOW_MS - 20 * MIN_MS + 3_000))
        legacy_log_dir = self.env["home"] / "legacy-logs"
        legacy_log_dir.mkdir()
        (legacy_log_dir / "opencode.log").write_text(
            f'timestamp={_iso_utc(NOW_MS - 20 * MIN_MS + 3_000)} level=ERROR run=r99 message="stream error" '
            'providerID=opencode-go modelID=m1 session.id=ses_no_tok error.error="usage limit reached"\n',
            encoding="utf-8",
        )
        early, _, _ = wh._collect_opencode_signals(
            legacy_oc_db,
            legacy_log_dir,
            now_ms=NOW_MS,
            open_sqlite_ro=cli._open_sqlite_ro,
            is_protected_path=cli.is_protected_path,
            redact_text=cli.redact_text,
            home=self.env["home"],
        )
        self.assertEqual(len(early), 1)
        self.assertEqual(early[0]["session_id"], "ses_no_tok")

    def test_p2_redaction_cookie_variants_and_basic_auth_precision(self):
        # P2-1: JSON quoted cookie key, cookie=... form, and multi-segment Cookie: header all redact.
        r_json_cookie = cli.redact_text('{"cookie": "sid=abcd1234efgh"}')
        self.assertNotIn("abcd1234efgh", r_json_cookie)
        self.assertIn("<REDACTED>", r_json_cookie)

        r_eq_cookie = cli.redact_text("cookie=abcd1234efgh ok")
        self.assertNotIn("abcd1234efgh", r_eq_cookie)
        self.assertEqual(r_eq_cookie, "cookie=<REDACTED> ok")

        r_hdr_cookie = cli.redact_text("Cookie: a=1; b=2")
        self.assertNotIn("a=1", r_hdr_cookie)
        self.assertNotIn("b=2", r_hdr_cookie)
        self.assertEqual(r_hdr_cookie, "Cookie: <REDACTED>")

        # P2-2: Plain English "Basic authentication failed" stays untouched, while real Basic credentials redact.
        self.assertEqual(cli.redact_text("Basic authentication failed"), "Basic authentication failed")
        r_auth_basic = cli.redact_text("Authorization: Basic dXNlcjpwYXNzMTIz")
        self.assertNotIn("dXNlcjpwYXNzMTIz", r_auth_basic)
        self.assertIn("<REDACTED>", r_auth_basic)

        r_bare_basic = cli.redact_text("Basic dXNlcjpwYXNzMTIz==")
        self.assertNotIn("dXNlcjpwYXNzMTIz", r_bare_basic)
        self.assertEqual(r_bare_basic, "<REDACTED>")


if __name__ == "__main__":
    unittest.main()
