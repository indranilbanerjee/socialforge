"""Skills and scripts name the same workspace folder.

Claude Code fills ${CLAUDE_PLUGIN_DATA} into skill text but never passes it to the commands Claude
runs. So the skills told Claude to save brands and months under ~/.claude/plugins/data/...,
a folder Claude Code protects (it asks before every write there), while every script read
~/socialforge-workspace: a brand set up by the skill was "unknown" to the compliance gate. The
skills now name ~/socialforge-workspace, `status_manager.py --action session-init` reports the
folder in use and lists what an earlier version saved in the plugin-data folder, and
`--action adopt-legacy` copies that across without overwriting anything.

Stdlib only; runs the script with HOME pointed at a throw-away folder.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "status_manager.py"


class TestTextNamesTheScriptsFolder(unittest.TestCase):
    def test_no_skill_command_or_agent_saves_under_the_plugin_data_folder(self):
        offenders = []
        for folder in ("skills", "commands", "agents"):
            for path in sorted((ROOT / folder).rglob("*.md")):
                for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if re.search(r"\$\{CLAUDE_PLUGIN_DATA\}/socialforge", line):
                        offenders.append(f"{path.relative_to(ROOT)}:{n}")
        self.assertEqual(offenders, [], "name ~/socialforge-workspace, the folder the scripts use")


class TestLegacyFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.legacy = self.home / ".claude" / "plugins" / "data" / "socialforge-neels-plugins" / "socialforge"
        (self.legacy / "brands" / "oatlark").mkdir(parents=True)
        (self.legacy / "brands" / "oatlark" / "brand-config.json").write_text('{"brand_name": "Oatlark"}', encoding="utf-8")
        (self.legacy / "output" / "oatlark" / "2026-01").mkdir(parents=True)
        (self.legacy / "output" / "oatlark" / "2026-01" / "calendar-data.json").write_text("[]", encoding="utf-8")
        (self.legacy / "brands" / "kept").mkdir(parents=True)
        (self.legacy / "brands" / "kept" / "brand-config.json").write_text('{"from": "legacy"}', encoding="utf-8")
        self.ws = self.home / "socialforge-workspace"
        (self.ws / "brands" / "kept").mkdir(parents=True)
        (self.ws / "brands" / "kept" / "brand-config.json").write_text('{"from": "workspace"}', encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_action(self, action):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_DATA", "PLUGIN_DATA")}
        env.update({"HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONIOENCODING": "utf-8"})
        proc = subprocess.run([sys.executable, str(SCRIPT), "--action", action], capture_output=True, text=True,
                              encoding="utf-8", env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_session_init_reports_the_workspace_and_what_the_old_folder_holds(self):
        out = self.run_action("session-init")
        self.assertEqual(Path(out["workspace"]), self.ws)
        self.assertEqual(sorted(i["name"] for i in out["legacy"]), ["oatlark", "oatlark/2026-01"])
        self.assertIn("adopt-legacy", out["legacy_next"])

    def test_adopt_copies_what_is_missing_and_overwrites_nothing(self):
        out = self.run_action("adopt-legacy")
        self.assertEqual(sorted(i["name"] for i in out["copied"]), ["oatlark", "oatlark/2026-01"])
        self.assertEqual([i["name"] for i in out["in_both_places"]], ["kept"])
        self.assertTrue((self.ws / "brands" / "oatlark" / "brand-config.json").is_file())
        self.assertTrue((self.ws / "output" / "oatlark" / "2026-01" / "calendar-data.json").is_file())
        self.assertEqual(json.loads((self.ws / "brands" / "kept" / "brand-config.json").read_text(encoding="utf-8")),
                         {"from": "workspace"})
        self.assertTrue((self.legacy / "brands" / "oatlark").is_dir(), "the old folder is left as it was")
        self.assertNotIn("legacy", self.run_action("session-init"))


if __name__ == "__main__":
    unittest.main()
