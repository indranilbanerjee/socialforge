"""The saved copy file has one layout, written by the adapter, not improvised per run.

The output-quality eval found copy files in different layouts from one run to the next:
"First comment:" labels in one, a "--- First comment ---" divider in another. A person
pasting from the file, the review gallery that shows it, and any scheduler reading it all
need the same layout every time, so `adapt_copy.py --save` writes it: the post exactly as
published, then, where the platform takes hashtags in the first comment, a
"First comment:" line and the comment. It refuses copy over the limit and any file that is
not a copy file.

Stdlib only.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from adapt_copy import FIRST_COMMENT_LABEL, adapt_for_platform, copy_file_text  # noqa: E402

TAGS = ["#Oatlark", "#WinterRecipes"]


def run_adapter(*args):
    proc = subprocess.run([sys.executable, str(SCRIPTS / "adapt_copy.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, json.loads(proc.stdout)


class TestCopyFileText(unittest.TestCase):
    def test_instagram_file_is_the_caption_then_the_first_comment(self):
        out = adapt_for_platform("Five warm things to make this winter.", "instagram", TAGS, cta="Recipes: link in bio")
        text = copy_file_text(out)
        caption, comment = text.split(f"\n\n{FIRST_COMMENT_LABEL}\n")
        self.assertEqual(caption, out["post_text"].strip())
        self.assertNotIn("#", caption)
        self.assertEqual(comment.strip(), "#Oatlark #WinterRecipes")

    def test_an_inline_platform_file_is_the_post_alone(self):
        out = adapt_for_platform("Barista foams properly.", "x", TAGS, cta="https://oatlark.example/barista")
        text = copy_file_text(out)
        self.assertNotIn(FIRST_COMMENT_LABEL, text)
        self.assertEqual(text, out["post_text"].strip() + "\n")
        self.assertIn("#Oatlark", text)


class TestSave(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sf-copy-file-"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_writes_the_one_layout(self):
        path = self.tmp / "production" / "copy" / "post-P02-instagram-copy.txt"
        code, out = run_adapter("--text", "Five warm things to make this winter.", "--platform", "instagram",
                                "--campaign-hashtags", *TAGS, "--save", str(path))
        self.assertEqual(code, 0, out)
        self.assertEqual(Path(out["saved_to"]), path.resolve())
        self.assertEqual(path.read_text(encoding="utf-8"), copy_file_text(out))

    def test_save_refuses_a_file_that_is_not_a_copy_file(self):
        path = self.tmp / "brand-config.json"
        code, out = run_adapter("--text", "A post.", "--platform", "x", "--save", str(path))
        self.assertEqual(code, 1)
        self.assertIn("copy files only", out["error"])
        self.assertFalse(path.exists())

    def test_save_refuses_copy_over_the_limit(self):
        path = self.tmp / "post-P03-x-copy.txt"
        code, out = run_adapter("--text", "A post.", "--platform", "x", "--cta", "Read more " + "word " * 80,
                                "--save", str(path))
        self.assertEqual(code, 1)
        self.assertFalse(out["within_limit"])
        self.assertIn("not saved", out["error"])
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
