"""Check the published copy against the shipped manifest, parser and audit output."""
from __future__ import annotations

import json
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import release_pipeline
from test_home_chat_contract_p1 import _seed_minimal_orca_dbs, cli
import test_v180_worktab_bloat as fixtures

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT / "orca-plugin.json").read_text(encoding="utf-8"))
TEXT = README.split("## English\n", 1)[1].split("<!-- release-highlights:start -->", 1)[0]
SECTIONS = dict(zip(("en", "zh"), TEXT.split("## 简体中文\n")))
SETTINGS = {item["key"]: item for item in MANIFEST["contributes"]["settings"]}


class StoreContractTests(unittest.TestCase):
    def test_release_version_install_links_and_assets(self):
        version, _, plan = release_pipeline.compute_sync_plan(ROOT)
        self.assertEqual(version, MANIFEST["version"])
        self.assertEqual([p.name for p, before, after, _ in plan if before != after], [])
        self.assertTrue(README.startswith("# " + MANIFEST["name"] + "\n"))
        repo = MANIFEST["repository"]
        slug = repo.removeprefix("https://github.com/")
        self.assertIn(f"orca plugin install {slug}\n", README)
        self.assertIn(f"orca://plugins/{MANIFEST['author']['name']}.{MANIFEST['id']}?catalog=community", README)
        self.assertIn(f"[v{version}]({repo}/releases/tag/v{version})", README)
        for item in MANIFEST["screenshots"]:
            self.assertIn(item["path"], README)
            self.assertTrue((ROOT / item["path"]).is_file())

    def test_bilingual_examples_parse_with_the_real_cli_without_running_actions(self):
        self.assertEqual(set(SECTIONS), set(SETTINGS["language"]["enum"]) - {"auto"})
        parser = cli.build_parser()
        for lang, section in SECTIONS.items():
            commands = re.findall(r"^python3 .+$", section, re.MULTILINE)
            self.assertEqual(len(commands), 3)
            modes = []
            for command in commands:
                with self.subTest(command=command):
                    _, path, *args = shlex.split(command)
                    self.assertEqual(ROOT / path, Path(cli.__file__).resolve())
                    parsed = parser.parse_args(args)
                    self.assertIn("--lang", args)
                    self.assertIn("--json", args)
                    self.assertEqual(parsed.lang, lang)
                    self.assertTrue(parsed.json)
                    if parsed.cmd == "audit":
                        self.assertNotEqual(parsed.home_chat_only, parsed.no_fleet)
                        self.assertIn("--home-chat-only" if parsed.home_chat_only else "--no-fleet", args)
                        modes.append("home" if parsed.home_chat_only else "full")
                    else:
                        self.assertEqual(parsed.cmd, "optimize")
                        self.assertIn("--scope", args)
                        self.assertEqual(parsed.scope, "safe")
                        self.assertIn(command, section.split("<details>", 1)[1].split("</details>", 1)[0])
                        modes.append("optimize")
            self.assertEqual(modes, ["full", "home", "optimize"])

    def test_seven_checks_and_legacy_reason_match_a_fixture_audit(self):
        labels = {
            "runtime_watchdog": ("Runtime", "运行状态"),
            "home_chat_bloat": ("Conversations", "会话体积"),
            "automation_health": ("Automations", "自动化"),
            "plugin_health": ("Plugins", "插件"),
            "soul_and_group_hygiene": ("Bot and group rules", "Bot 与群聊规则"),
            "mcp_privilege_boundary": ("MCP permissions", "MCP 权限"),
            "mac_vitals_and_orphans": ("System resources", "系统资源"),
        }
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(cli, "_run_cmd", return_value=(127, "", "")), \
             mock.patch.object(cli, "_read_orca_app_version", return_value="1.4.308"):
            paths = _seed_minimal_orca_dbs(Path(td), include_live_work=False)
            snap = cli.run_audit(paths, include_fleet=False)
        dims = {d["id"]: d for d in snap["dimensions"]}
        self.assertEqual(list(dims), list(labels))
        self.assertEqual(snap["summary"]["totalDimensions"], 7)
        for i, lang in enumerate(("en", "zh")):
            section = SECTIONS[lang]
            table = section.split("| --- | --- |\n", 1)[1].split("\n\n", 1)[0]
            self.assertEqual([row.split("|")[1].strip() for row in table.splitlines()],
                             [labels[key][i] for key in dims])
            for key in ("homeChatScan", "homeChatScanReason"):
                self.assertIn(f"`{key}`", section)
                self.assertIn(f"`{dims['home_chat_bloat'][key]}`", section)
        for text in (README, MANIFEST["description"]):
            self.assertIn("Seven read-only checks", text)
            self.assertIn("7 项只读检查", text)

    def test_store_alert_levels_match_cli_constants_and_inclusive_byte_boundaries(self):
        warn, err = cli.WORK_TAB_WARN_MB, cli.WORK_TAB_ERR_MB
        self.assertEqual((warn, err), (40, 80))
        for text in (SECTIONS["en"], MANIFEST["description"]):
            self.assertRegex(text.lower(), rf"warning at {warn:g} mib.*?critical at {err:g} mib")
        for text in (SECTIONS["zh"], MANIFEST["description"]):
            self.assertRegex(text, rf"{warn:g} MiB 预警.*?{err:g} MiB 严重告警")
        release = README.split("<!-- release-highlights:start -->", 1)[1].split("<!-- release-highlights:end -->", 1)[0]
        # Release copy may quote the shipped work-tab thresholds, but never invent new MiB figures.
        allowed = {f"{warn:g}", f"{err:g}"}
        found = re.findall(r"(\d+) MiB", release)
        self.assertTrue(set(found) <= allowed, f"release highlights quote unknown MiB figures: {found}")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = fixtures.TestWorkTabBloatAndCleanHandoff()._build_fixture(root, now_ms=2_000_000_000_000)
            db = root / "agy-sessions/accthash01/conversations/agy-conv-err-uuid.db"
            for threshold, below, at in ((warn, "ok", "warning"), (err, "warning", "error")):
                for delta, expected in ((-1, below), (0, at)):
                    with db.open("r+b") as fp:
                        fp.truncate(int(threshold * 1024**2) + delta)
                    _, _, telemetry = cli._check_home_chat_bloat(paths)
                    row = next(r for r in telemetry["workTabs"] if r["sessionId"] == "sid-work-err-99998888")
                    self.assertEqual(row["status"], expected, (threshold, delta))

    def test_store_safety_copy_and_engine_settings(self):
        self.assertIs(SETTINGS["monitorPairedServers"]["default"], True)
        for section in SECTIONS.values():
            for value in (MANIFEST["engines"]["orca"], MANIFEST["execution"], "`monitorPairedServers`", "`mode=ro`", "WAL",
                          "`SIGTERM`", "`SOUL.md`", "Antigravity"):
                self.assertIn(value, section)
        for text in (README, json.dumps(MANIFEST, ensure_ascii=False)):
            self.assertNotRegex(text, r"(?i)(?:/(?:Users|home)/|[a-z]:\\+Users\\+|orca_session_id:|task_[0-9a-f]{12})")
