"""A required disclaimer that is missing blocks the post.

compliance_check.py used to raise a missing required disclaimer as a warning only, so a giveaway
post without its terms, or a paid post without "#ad", passed the gate with exit 0. "Required"
now means required: the post is BLOCKED (exit 1) unless the brand's rule sets
"severity": "warning". The trigger matches as a whole word (a plural counts), so a short
trigger cannot fire inside another word now that firing blocks; the disclaimer matches
regardless of case and line breaks, and counts in the first comment when one is passed.

Stdlib only; runs the script against a throw-away workspace.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "compliance_check.py"
TERMS = "No purchase necessary. Open to residents of India aged 18+."
RULES = {"required_disclaimers": [
    {"trigger": "giveaway", "disclaimer": TERMS, "placement": "footer", "platforms": ["instagram", "linkedin"]},
    {"trigger": "ad", "disclaimer": "#ad", "placement": "first_line", "platforms": []},
    {"trigger": "recipe", "disclaimer": "Recipe tested in our kitchen.", "severity": "warning"},
    {"trigger": "contest", "disclaimer": "T&Cs: oatlark.example/contest-terms", "placement": "footer", "platforms": []},
]}


class TestRequiredDisclaimers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        brand = Path(self.tmp.name) / "socialforge" / "brands" / "oatlark"
        brand.mkdir(parents=True)
        (brand / "compliance-rules.json").write_text(json.dumps(RULES), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def gate(self, text, platform="instagram", comment=None):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PLUGIN_DATA", "PLUGIN_DATA")}
        env.update({"CLAUDE_PLUGIN_DATA": self.tmp.name, "PYTHONIOENCODING": "utf-8"})
        args = [sys.executable, str(SCRIPT), "--brand", "oatlark", "--text", text, "--platform", platform]
        if comment is not None:
            args += ["--first-comment", comment]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, stdin=subprocess.DEVNULL)
        return proc.returncode, json.loads(proc.stdout)

    def test_a_missing_required_disclaimer_blocks(self):
        code, out = self.gate("Our winter giveaway starts today. Tag a friend!")
        self.assertEqual((code, out["status"]), (1, "BLOCKED"))
        self.assertEqual([v["type"] for v in out["violations"]], ["missing_disclaimer"])
        self.assertIn(TERMS, out["violations"][0]["suggestion"])

    def test_a_link_written_with_https_or_www_is_the_same_link(self):
        # found by the output eval's reference Facebook post, which wrote the terms link as https://...
        for link in ("https://oatlark.example/contest-terms", "https://www.oatlark.example/contest-terms",
                     "www.oatlark.example/contest-terms"):
            code, out = self.gate(f"Our winter contest is open.\n\nT&Cs: {link}", platform="facebook")
            self.assertEqual((code, out["status"]), (0, "PASSED"), link)

    def test_a_different_link_is_still_missing(self):
        code, out = self.gate("Our winter contest is open.\n\nT&Cs: https://oatlark.example/other-terms", platform="facebook")
        self.assertEqual(code, 1, out)

    def test_with_the_disclaimer_it_passes_even_across_a_line_break(self):
        wrapped = TERMS.replace("Open to", "\nOpen to").upper()
        code, out = self.gate(f"Our winter giveaway starts today.\n\n{wrapped}")
        self.assertEqual((code, out["status"]), (0, "PASSED"), out)

    def test_a_plural_trigger_counts(self):
        code, out = self.gate("Three giveaways this month!")
        self.assertEqual(code, 1)

    def test_a_short_trigger_does_not_fire_inside_another_word(self):
        code, out = self.gate("Read our advice on warm breakfasts.")
        self.assertEqual((code, out["status"]), (0, "PASSED"), out)

    def test_the_first_comment_can_carry_it(self):
        code, _ = self.gate("Our winter giveaway starts today.", comment=f"{TERMS} #Oatlark")
        self.assertEqual(code, 0)

    def test_a_rule_can_make_its_disclaimer_advisory(self):
        code, out = self.gate("Our new recipe for oat porridge.")
        self.assertEqual((code, out["status"]), (0, "WARNING"))
        self.assertEqual([w["type"] for w in out["warnings"]], ["missing_disclaimer"])

    def test_a_platform_the_rule_does_not_cover_passes(self):
        code, out = self.gate("Our winter giveaway starts today.", platform="x")
        self.assertEqual((code, out["status"]), (0, "PASSED"), out)


if __name__ == "__main__":
    unittest.main()
