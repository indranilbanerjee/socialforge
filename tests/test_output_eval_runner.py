"""The output-eval runner (evals/output/run_output_eval.py) spends nothing by accident and leaves no trace in real folders.

The runner seeds a fictional brand into the folders SocialForge may read during a session, then removes exactly what it made.
These tests replace the paid session with a fake one (no model call), so they prove the free parts: the spend switch, the
seeding, the collection of what the session wrote, the cleanup, and the refusal to touch a folder it did not make.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
EVAL = ROOT / "evals" / "output"
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(EVAL))

import _isolation  # noqa: E402

_isolation.start()

import run_output_eval as runner  # noqa: E402


class FakeSession:
    """Stands in for `claude -p`: writes one copy file where the session's data folder says, and returns Claude Code's JSON."""

    def __init__(self, write_to="eval"):
        self.write_to = write_to
        self.calls = []

    def __call__(self, cmd, cwd=None, env=None, **kwargs):
        self.calls.append({"cmd": cmd, "env": env, "cwd": cwd})
        if self.write_to == "eval":
            base = Path(env["CLAUDE_PLUGIN_DATA"]) / "socialforge"
        else:
            base = Path.home() / "socialforge-workspace"
        out = base / "output" / "oatlark-qa" / "2027-01" / "production" / "copy"
        out.mkdir(parents=True, exist_ok=True)
        (out / "post-P01-linkedin-copy.txt").write_text("Hello. https://oatlark.example/barista #Oatlark", encoding="utf-8")
        (Path(cwd) / "linkedin.txt").write_text("In December we closed our seed extension. Thanks, cafes. #Oatlark", encoding="utf-8")
        result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 7,
                  "total_cost_usd": 0.0, "result": "Saved. P01: done."}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(result), "")


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.results = Path(tempfile.mkdtemp(prefix="sf-runner-"))
        self.cases = runner.so.load_cases()

    def tearDown(self):
        shutil.rmtree(self.results, ignore_errors=True)

    def case(self, case_id):
        return next(c for c in self.cases["cases"] if c["id"] == case_id)


class TestNothingSpendsWithoutTheSwitch(RunnerCase):
    def test_no_switch_means_no_session(self):
        with mock.patch.object(runner.subprocess, "run") as run:
            self.assertEqual(runner.main(["--results", str(self.results)]), 2)
            run.assert_not_called()

    def test_plan_prints_the_caps_and_calls_nothing(self):
        with mock.patch.object(runner.subprocess, "run") as run:
            self.assertEqual(runner.main(["--plan"]), 0)
            run.assert_not_called()

    def test_every_case_has_a_cap(self):
        for case in self.cases["cases"]:
            self.assertGreater(case["budget_usd"], 0, case["id"])


class TestTheSession(RunnerCase):
    def test_the_session_is_capped_isolated_and_keyless(self):
        fake = FakeSession()
        with mock.patch.dict(runner.os.environ, {"SOMEPROVIDER_API_KEY": "x", "FAL_KEY": "y", "ANTHROPIC_API_KEY": "keep"}), \
                mock.patch.object(runner.subprocess, "run", fake), mock.patch.object(runner.shutil, "which", return_value="claude"):
            runner.run_case(self.case("single-seed"), self.cases, ROOT, self.results, 1.5, None, 60)
        call = fake.calls[0]
        cmd = call["cmd"]
        self.assertIn("--max-budget-usd", cmd)
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], "1.50")
        self.assertIn("--strict-mcp-config", cmd)
        settings = json.loads(Path(cmd[cmd.index("--settings") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(settings["enabledPlugins"], {"socialforge@neels-plugins": False})
        tools = cmd[cmd.index("--tools") + 1]
        self.assertNotIn("WebFetch", tools)
        self.assertNotIn("WebSearch", tools)
        self.assertNotIn("SOMEPROVIDER_API_KEY", call["env"])
        self.assertNotIn("FAL_KEY", call["env"])
        self.assertEqual(call["env"]["ANTHROPIC_API_KEY"], "keep", "Claude Code's own sign-in must survive")

    def test_the_session_uses_the_copy_under_test(self):
        # a "${CLAUDE_PLUGIN_ROOT}/scripts/..." command must run this copy's scripts, not the installed plugin's
        fake = FakeSession()
        with mock.patch.dict(runner.os.environ, {"CLAUDE_PLUGIN_ROOT": str(self.results / "installed")}), \
                mock.patch.object(runner.subprocess, "run", fake), mock.patch.object(runner.shutil, "which", return_value="claude"):
            runner.run_case(self.case("single-seed"), self.cases, ROOT, self.results, 1.5, None, 60)
        self.assertEqual(fake.calls[0]["env"]["CLAUDE_PLUGIN_ROOT"], str(ROOT))

    def test_outputs_are_collected_and_seeded_folders_removed(self):
        fake = FakeSession()
        with mock.patch.object(runner.subprocess, "run", fake), mock.patch.object(runner.shutil, "which", return_value="claude"):
            meta = runner.run_case(self.case("month"), self.cases, ROOT, self.results, 8.0, None, 60)
        self.assertEqual(meta["roots_written"], ["eval-data-folder"])
        self.assertFalse(meta["split_workspace"])
        copied = list((self.results / "month" / "workspace").rglob("post-P01-linkedin-copy.txt"))
        self.assertEqual(len(copied), 1)
        for root in runner.candidate_roots().values():
            self.assertFalse((root / "socialforge" / "brands" / "oatlark-qa").exists())
            self.assertFalse((root / "brands" / "oatlark-qa").exists())
            self.assertFalse((root / "output" / "oatlark-qa").exists())
        self.assertEqual((self.results / "month" / "final_message.md").read_text(encoding="utf-8"), "Saved. P01: done.")

    def test_the_session_works_outside_the_plugin_and_is_granted_only_the_seeded_folders(self):
        plugin = self.results / "plugin"
        results = plugin / "evals" / "output" / "results"
        fake = FakeSession()
        with mock.patch.object(runner.subprocess, "run", fake), mock.patch.object(runner.shutil, "which", return_value="claude"):
            runner.run_case(self.case("single-seed"), self.cases, plugin, results, 1.5, None, 60)
        call = fake.calls[0]
        cwd = Path(call["cwd"]).resolve()
        self.assertNotIn(plugin.resolve(), [cwd, *cwd.parents], "Claude Code refuses new files inside the plugin's own folder")
        granted = call["cmd"][call["cmd"].index("--add-dir") + 1:]
        self.assertTrue(granted)
        for folder in granted:
            self.assertEqual(Path(folder).name, "oatlark-qa", folder)
        self.assertFalse(cwd.exists(), "the session's working folder was not removed")
        self.assertTrue((results / "single-seed" / "cwd" / "linkedin.txt").is_file(), "the session's files were not copied back")

    def test_refused_tool_calls_are_recorded(self):
        def refused(cmd, cwd=None, env=None, **kwargs):
            result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "total_cost_usd": 0.1,
                      "result": "I couldn't save it.", "permission_denials": [
                          {"tool_name": "Write", "tool_input": {"file_path": "x/linkedin.txt", "content": "Hi"}}]}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(result), "")

        with mock.patch.object(runner.subprocess, "run", refused), mock.patch.object(runner.shutil, "which", return_value="claude"):
            meta = runner.run_case(self.case("single-seed"), self.cases, ROOT, self.results, 1.5, None, 60)
        self.assertEqual(meta["permission_denials"], [{"tool": "Write", "target": "x/linkedin.txt"}])

    def test_a_run_that_writes_to_the_legacy_folder_is_reported_as_such(self):
        fake = FakeSession(write_to="legacy")
        with mock.patch.object(runner.subprocess, "run", fake), mock.patch.object(runner.shutil, "which", return_value="claude"):
            meta = runner.run_case(self.case("month"), self.cases, ROOT, self.results, 8.0, None, 60)
        self.assertEqual(meta["roots_written"], ["legacy-workspace"])
        self.assertFalse((Path.home() / "socialforge-workspace" / "output" / "oatlark-qa").exists())

    def test_a_folder_it_did_not_make_is_never_touched(self):
        mine = Path.home() / "socialforge-workspace" / "brands" / "oatlark-qa"
        mine.mkdir(parents=True)
        (mine / "keep.txt").write_text("a real brand that happens to share the name", encoding="utf-8")
        try:
            with mock.patch.object(runner.subprocess, "run", FakeSession()) as _, \
                    mock.patch.object(runner.shutil, "which", return_value="claude"):
                with self.assertRaises(FileExistsError):
                    runner.run_case(self.case("month"), self.cases, ROOT, self.results, 8.0, None, 60)
            self.assertTrue((mine / "keep.txt").exists())
        finally:
            shutil.rmtree(mine.parent.parent, ignore_errors=True)



class TestRelativePaths(RunnerCase):
    def test_relative_paths_reach_the_session_as_absolute_ones(self):
        # found in the first real ContentForge run: the session runs in its own folder, so a
        # relative --results sent Claude Code looking for its settings file in the wrong place
        fake = FakeSession()
        real_run = subprocess.run

        def route(cmd, *args, **kwargs):  # the scorer's own gate call runs for real
            return fake(cmd, *args, **kwargs) if cmd and cmd[0] == "claude" else real_run(cmd, *args, **kwargs)

        here = Path.cwd()
        runner.os.chdir(self.results)
        try:
            with mock.patch.object(runner.subprocess, "run", route), \
                    mock.patch.object(runner.shutil, "which", return_value="claude"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                runner.main(["--yes-spend", "--case", "single-seed", "--results", "rel-results"])
        finally:
            runner.os.chdir(here)
        cmd = fake.calls[0]["cmd"]
        for flag in ("--settings", "--mcp-config", "--plugin-dir", "--add-dir"):
            self.assertTrue(Path(cmd[cmd.index(flag) + 1]).is_absolute(), flag)
        self.assertEqual(Path(cmd[cmd.index("--settings") + 1]).parent, (self.results / "rel-results" / "single-seed").resolve())


class TestSignedOut(RunnerCase):
    def test_a_signed_out_claude_stops_the_run_before_scoring(self):
        calls = []

        def signed_out(cmd, cwd=None, env=None, **kwargs):
            calls.append(cmd)
            result = {"type": "result", "subtype": "success", "is_error": True, "num_turns": 1, "total_cost_usd": 0,
                   "result": "Failed to authenticate: OAuth session expired and could not be refreshed"}
            return subprocess.CompletedProcess(cmd, 1, json.dumps(result), "")

        err = io.StringIO()
        with mock.patch.object(runner.subprocess, "run", signed_out), \
                mock.patch.object(runner.shutil, "which", return_value="claude"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = runner.main(["--yes-spend", "--results", str(self.results)])
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 1, "the run went on after the first case failed to sign in")
        self.assertFalse((self.results / "score.json").exists(), "an empty run was scored as if it were a baseline")
        self.assertIn("claude auth login", err.getvalue())
        for root in runner.candidate_roots().values():
            self.assertFalse((root / "socialforge" / "brands" / "oatlark-qa").exists())
            self.assertFalse((root / "brands" / "oatlark-qa").exists())


if __name__ == "__main__":
    unittest.main()
