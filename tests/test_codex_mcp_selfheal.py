#!/usr/bin/env python3
"""Codex global high-privilege MCP: detection, single fix, merged queue and re-check idempotency."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "skills" / "orca-doctor" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import orca_doctor_cli as cli  # noqa: E402

# Structural clone of a real ~/.codex/config.toml around node_repl. Same table order, same key
# order, same "no enabled flag" shape; every scalar is a harmless placeholder.
NODE_REPL_SECTION = """[mcp_servers.node_repl]
args = []
command = "/placeholder/cua_node/bin/node_repl"
env_vars = ["A", "B"]
startup_timeout_sec = 120

[mcp_servers.node_repl.env]
NODE_REPL_NATIVE_PIPE_CONNECT_TIMEOUT_MS = "1"
NODE_REPL_NODE_PATH = "/placeholder/node"
# managed by Codex desktop
CODEX_HOME = "/placeholder"

"""

SAMPLE = """model = "m"
approval_policy = "when_trusted"

[plugins."browser@openai-bundled"]
enabled = true

[mcp_servers.x-chrome]
enabled = false
command = "/placeholder/chrome-devtools-mcp"

[mcp_servers.x-chrome.env]
CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS = "1"

[mcp_servers.agentkey]
url = "https://example.invalid/mcp"
enabled = false

[mcp_servers.jev]
command = "node"
args = ["x"]
enabled = false

[mcp_servers.jev.env]
TYPESAFE_API_KEY = "placeholder"

""" + NODE_REPL_SECTION + """[mcp_servers.gflow]
enabled = false
command = "/placeholder/gflow"

[shell_environment_policy.set]
NODE_REPL_TRUSTED_BROWSER_CLIENT_SHA256S = "abc"

[analytics]
enabled = false
"""


def high_priv(text: str) -> dict[str, object]:
    return {k: v for k, v in cli.parse_codex_mcp_sections(text).items() if k in cli.HIGH_PRIV_CODEX_MCP}


class CodexMcpSelfHealTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg = self.root / "config.toml"
        self.cfg.write_text(SAMPLE)
        self.bots = self.root / "bots"
        self.bots.mkdir()
        self.paths = cli.DoctorPaths(
            orca_bin="orca",
            cleannest_bin="/nonexistent",
            orca_support_dir=self.root,
            orca_bots_dir=self.bots,
            codex_config_path=self.cfg,
            cleannest_metrics_db=self.root / "missing.sqlite3",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _fix(self, name: str, **env: str) -> dict:
        base = {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "1"}
        base.update(env)
        with mock.patch.dict(os.environ, base):
            return cli.run_fix(self.paths, f"tighten_codex_global_mcp:{name}", "zh")

    def _codex_findings(self, lang: str = "zh") -> list[dict]:
        _, findings = cli._check_mcp_privilege_boundary(self.paths, lang)
        return [f for f in findings if str(f.get("id")).startswith("codex-mcp-open-")]

    def test_detection_reports_only_undefined_or_enabled_high_priv(self) -> None:
        found = self._codex_findings()
        self.assertEqual([f["id"] for f in found], ["codex-mcp-open-node_repl"])
        self.assertIn("enabled=None", found[0]["evidence"])
        self.assertEqual(found[0]["fixAction"], "tighten_codex_global_mcp:node_repl")
        self.assertTrue(found[0]["fixable"])
        self.assertEqual(
            high_priv(SAMPLE),
            {"x-chrome": {"enabled": False}, "agentkey": {"enabled": False}, "jev": {"enabled": False},
             "node_repl": {"enabled": None}, "gflow": {"enabled": False}},
        )

    def test_parser_handles_quoted_commented_headers_and_never_leaks_subtable_flags(self) -> None:
        text = '\n[mcp_servers."node_repl"] # managed\nenabled = TRUE\n[mcp_servers.node_repl.env]\nenabled = false\n' \
               "[mcp_servers.'gflow']\n[[tools]]\nenabled = true\n[mcp_servers.x-chrome]\nenabled=false\n"
        self.assertEqual(
            high_priv(text),
            {"node_repl": {"enabled": True}, "gflow": {"enabled": None}, "x-chrome": {"enabled": False}},
        )

    def test_single_fix_is_atomic_preserves_neighbours_and_is_idempotent(self) -> None:
        before = self.cfg.read_bytes()
        res = self._fix("node_repl")
        self.assertTrue(res["ok"])
        after = self.cfg.read_text()
        self.assertEqual(after, SAMPLE.replace("[mcp_servers.node_repl]\n", "[mcp_servers.node_repl]\nenabled = false\n", 1))
        # Everything outside the target section is byte-identical.
        head, _, tail = SAMPLE.partition(NODE_REPL_SECTION)
        self.assertTrue(after.startswith(head + "[mcp_servers.node_repl]\nenabled = false\n"))
        self.assertTrue(after.endswith(tail))
        backups = [p for p in self.root.glob("config.toml.bak.*")]
        self.assertEqual([p.read_bytes() for p in backups], [before])
        self.assertEqual(high_priv(after)["node_repl"], {"enabled": False})
        self.assertEqual(self._codex_findings(), [])
        self.assertEqual(self._fix("node_repl")["ok"], True)
        self.assertEqual(self.cfg.read_text(), after)
        self.assertEqual(self._codex_findings(), [])
        self.assertEqual(os.stat(self.cfg).st_mode & 0o777, 0o644)

    def test_merged_queue_with_ignored_item_disables_every_member(self) -> None:
        extra = '[mcp_servers.gflow]\nenabled = true # keep me\ncommand = "/placeholder/gflow"\n'
        self.cfg.write_text(SAMPLE.replace('[mcp_servers.gflow]\nenabled = false\ncommand = "/placeholder/gflow"\n', extra))
        ignored = [{"id": "other", "fixable": False, "fixAction": None, "dismissed": True}]
        queue = [f["fixAction"] for f in self._codex_findings() if f["fixable"]]
        self.assertEqual(sorted(queue), ["tighten_codex_global_mcp:gflow", "tighten_codex_global_mcp:node_repl"])
        results = [self._fix(a.split(":", 1)[1]) for a in queue]
        self.assertTrue(all(r["ok"] for r in results), results)
        self.assertEqual([r["action"] for r in results], queue)
        self.assertEqual(ignored, [{"id": "other", "fixable": False, "fixAction": None, "dismissed": True}])
        text = self.cfg.read_text()
        self.assertEqual({k: v["enabled"] for k, v in high_priv(text).items()},
                         {"x-chrome": False, "agentkey": False, "jev": False, "node_repl": False, "gflow": False})
        self.assertIn("[mcp_servers.node_repl.env]\n", text)
        self.assertIn("# managed by Codex desktop\n", text)
        self.assertIn("TYPESAFE_API_KEY = \"placeholder\"", text)
        for lang in ("zh", "en"):
            self.assertEqual(self._codex_findings(lang), [])
        # Re-running the whole queue changes nothing.
        again = text
        for a in queue:
            self.assertTrue(self._fix(a.split(":", 1)[1])["ok"])
        self.assertEqual(self.cfg.read_text(), again)

    def test_quoted_header_and_crlf_are_tightened_in_place(self) -> None:
        data = SAMPLE.replace("[mcp_servers.node_repl]", '[mcp_servers."node_repl"]').replace("\n", "\r\n").encode()
        self.cfg.write_bytes(data)
        self.assertEqual([f["id"] for f in self._codex_findings()], ["codex-mcp-open-node_repl"])
        self.assertTrue(self._fix("node_repl")["ok"])
        out = self.cfg.read_bytes()
        self.assertIn(b'[mcp_servers."node_repl"]\r\nenabled = false\r\nargs = []\r\n', out)
        self.assertNotIn(b"\r\n\r\n\r\n", out)
        self.assertEqual(high_priv(out.decode())["node_repl"], {"enabled": False})
        self.assertEqual(len(out), len(data) + len(b"enabled = false\r\n"))

    def test_codex_desktop_rebuild_is_detected_and_can_be_tightened_again(self) -> None:
        self.assertTrue(self._fix("node_repl")["ok"])
        healed = self.cfg.read_text()
        # Codex desktop rewrites its bundled section on start after an upgrade: same shape, flag gone.
        self.cfg.write_text(healed.replace("[mcp_servers.node_repl]\nenabled = false\n", "[mcp_servers.node_repl]\n"))
        found = self._codex_findings("en")
        self.assertEqual([f["id"] for f in found], ["codex-mcp-open-node_repl"])
        self.assertTrue(found[0]["title"].startswith("High-privilege Codex global MCP"))
        self.assertTrue(self._fix("node_repl")["ok"])
        self.assertEqual(self.cfg.read_text(), healed)
        self.assertEqual(self._codex_findings(), [])

    def test_verification_targets_the_edited_file_and_rolls_back_on_refusal(self) -> None:
        with mock.patch.object(cli.shutil, "which", return_value="/fixture/codex"), \
             mock.patch.object(cli, "_run_cmd", return_value=(0, '[{"name":"node_repl","enabled":false}]', "")) as run, \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0", "CODEX_HOME": "/elsewhere/codex"}):
            self.assertTrue(cli.run_fix(self.paths, "tighten_codex_global_mcp:node_repl")["ok"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/fixture/codex", "mcp", "list", "--json"])
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["CODEX_HOME"], str(self.cfg.parent.resolve()))
        self.assertEqual(env["PATH"], os.environ.get("PATH"))

        original = self.cfg.read_bytes()
        with mock.patch.object(cli.shutil, "which", return_value="/fixture/codex"), \
             mock.patch.object(cli, "_run_cmd", return_value=(0, '[{"name":"node_repl","enabled":true}]', "")), \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0"}):
            res = cli.run_fix(self.paths, "tighten_codex_global_mcp:node_repl", "en")
        self.assertFalse(res["ok"])
        self.assertEqual(self.cfg.read_bytes(), original)

    def test_non_boolean_enabled_value_is_normalized_and_a_dangling_enabled_is_left_alone(self) -> None:
        self.cfg.write_text(SAMPLE.replace('[mcp_servers.node_repl]\n', '[mcp_servers.node_repl]\n"enabled" = "false"\n', 1))
        self.assertTrue(self._fix("node_repl")["ok"])
        self.assertEqual(high_priv(self.cfg.read_text())["node_repl"], {"enabled": False})
        odd = SAMPLE + "[mcp_servers.gflow.extra]\nenabled = true\n"
        self.cfg.write_text(odd)
        self.assertEqual([f["id"] for f in self._codex_findings()], ["codex-mcp-open-node_repl"])
        self.assertTrue(self._fix("gflow")["ok"])
        self.assertTrue(self.cfg.read_text().endswith("[mcp_servers.gflow.extra]\nenabled = true\n"))

    def test_missing_codex_binary_or_unknown_target_never_writes(self) -> None:
        original = self.cfg.read_bytes()
        with mock.patch.object(cli.shutil, "which", return_value=None), \
             mock.patch.dict(os.environ, {"ORCA_DOCTOR_SKIP_CODEX_VERIFY": "0"}):
            self.assertFalse(cli.run_fix(self.paths, "tighten_codex_global_mcp:node_repl")["ok"])
        self.assertEqual(self.cfg.read_bytes(), original)
        self.assertFalse(self._fix("stringer")["ok"])
        self.assertFalse(self._fix("node_repl.env")["ok"])
        self.assertEqual(self.cfg.read_bytes(), original)
        self.assertEqual(list(self.root.glob("*.bak.*")), [])

    def test_finding_identity_is_stable_across_codex_desktop_rewrites(self) -> None:
        """A permanent mute is keyed by finding id, so a rebuilt section must map to the same card."""
        seen = set()
        rebuilt = SAMPLE.replace("[mcp_servers.node_repl]\n", "[mcp_servers.node_repl]\n", 1)
        for variant in (SAMPLE, rebuilt, SAMPLE.replace('args = []', 'args = ["--new-flag"]')):
            self.cfg.write_text(variant)
            for lang in ("zh", "en"):
                found = self._codex_findings(lang)
                self.assertEqual([(f["id"], f["fixAction"], f["dimension"]) for f in found],
                                 [("codex-mcp-open-node_repl", "tighten_codex_global_mcp:node_repl", "mcp_privilege_boundary")])
                seen.add(found[0]["id"])
        self.cfg.write_text(SAMPLE.replace("[mcp_servers.node_repl]", '[mcp_servers."node_repl"] # managed by Codex desktop', 1))
        self.assertEqual([f["id"] for f in self._codex_findings()], list(seen))
        self.cfg.write_text(SAMPLE + "[[tools]]\nenabled = true\n")
        self.assertEqual([f["id"] for f in self._codex_findings()], ["codex-mcp-open-node_repl"])
        self.cfg.write_text(SAMPLE.replace("[mcp_servers.node_repl]\n", "[mcp_servers.node_repl]\nenabled = false\n", 1))
        self.assertEqual(self._codex_findings(), [])

    def test_scan_path_follows_the_codex_home_codex_actually_reads(self) -> None:
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_CODEX_CONFIG": "", "CODEX_HOME": str(self.root)}):
            self.assertEqual(cli.get_paths().codex_config_path, self.cfg)
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_CODEX_CONFIG": "", "CODEX_HOME": "/nonexistent/codex-home"}):
            self.assertEqual(cli.get_paths().codex_config_path, Path.home() / ".codex" / "config.toml")
        with mock.patch.dict(os.environ, {"ORCA_DOCTOR_CODEX_CONFIG": "/tmp/override.toml", "CODEX_HOME": str(self.root)}):
            self.assertEqual(cli.get_paths().codex_config_path, Path("/tmp/override.toml"))


if __name__ == "__main__":
    unittest.main()
