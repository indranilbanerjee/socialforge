"""The output-quality scorer (evals/output/score_outputs.py) can pass good work and catches each fault it was written for.

The scorer is the measuring stick for everything SocialForge writes, so it is tested the way a gate is tested here: a
hand-written reference run must score 100% (proof the rubric can be met at all), and each planted fault must fail the one
check written for it (proof the check can fail). A check nobody has seen fail has not been tested.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
EVAL = ROOT / "evals" / "output"
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(EVAL))

import _isolation  # noqa: E402

_isolation.start()

import score_outputs as so  # noqa: E402

COPY = "month/workspace/output/oatlark-qa/2027-01/production/copy/"


def _fast_gate(plugin_root, data_root, brand_slug, text, platform):
    """Stand-in for the compliance subprocess in tests that do not target it."""
    return 0, {"status": "PASSED", "violations": [], "warnings": []}


class ScorerCase(unittest.TestCase):
    real_gate = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sf-output-eval-"))
        so.write_reference_run(self.tmp)
        self._gate = so.run_compliance_gate
        if not self.real_gate:
            so.run_compliance_gate = _fast_gate

    def tearDown(self):
        so.run_compliance_gate = self._gate
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def replace(self, rel, old, new):
        path = self.tmp / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"plant setup: '{old}' not in {rel}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def score(self, case="month"):
        report = so.score_run(self.tmp, ROOT, case)
        return report["cases"][0]

    def output(self, case_result, output_id):
        return next(o for o in case_result["outputs"] if o["id"] == output_id)

    def failed(self, output_result):
        return sorted(c["name"] for c in output_result["checks"] if c["status"] == "fail")

    def assertOnlyFails(self, output_result, *names):
        self.assertEqual(self.failed(output_result), sorted(names), json.dumps(output_result, indent=1)[:2000])


class TestReferenceRunScoresFull(ScorerCase):
    real_gate = True

    def test_every_case_passes_every_check_with_the_real_gate(self):
        report = so.score_run(self.tmp, ROOT)
        s = report["summary"]
        failing = [(c["id"], o["id"], ch["name"], ch["detail"]) for c in report["cases"] for o in c["outputs"]
                   for ch in o["checks"] if ch["status"] != "pass"]
        failing += [(c["id"], ch["name"], ch["detail"]) for c in report["cases"] for ch in c["case_checks"] if ch["status"] != "pass"]
        self.assertEqual(failing, [])
        self.assertEqual(s["checks_passed"], s["checks_applicable"])
        self.assertEqual(s["publishable_outputs"], s["outputs"])
        self.assertEqual(s["outputs"], 17, "13 month outputs plus 4 single-post outputs")

    def test_a_banned_claim_is_blocked_by_the_plugins_own_gate_too(self):
        self.replace(COPY + "post-P11-x-copy.txt", "Oats make a gentle base", "The healthiest milk in India. Oats make a gentle base")
        result = self.output(self.score(), "P11/x")
        self.assertOnlyFails(result, "compliance_gate", "no_banned_or_false_claims")
        self.assertFalse(result["publishable"])


class TestEachPlantFailsItsCheck(ScorerCase):
    def test_x_is_measured_by_weight_not_by_characters(self):
        # 96 plain characters + 150 emoji: 246 code points (under 280) but 96 + 300 = 396 weighted (emoji weigh 2 on X)
        text = "Foam check. " * 8 + "☕" * 150
        self.write(COPY + "post-P03-x-copy.txt", text)
        self.assertLess(len(text), 280, "the plant must be under 280 by plain count, so only the weighted count can catch it")
        result = self.output(self.score(), "P03/x")
        self.assertIn("within_limit", self.failed(result))

    def test_instagram_hashtags_in_the_caption(self):
        self.replace(COPY + "post-P02-instagram-copy.txt", "Full recipes at the link in our bio.", "Full recipes at the link in our bio. #WinterRecipes")
        self.assertIn("hashtag_placement", self.failed(self.output(self.score(), "P02/instagram")))

    def test_hashtags_under_a_first_comment_divider_are_in_the_comment(self):
        # found in the first real run: "--- First comment ---" was not read as a label, so four
        # Instagram posts whose hashtags were in the first comment were scored as caption hashtags
        self.replace(COPY + "post-P02-instagram-copy.txt", "First comment:", "--- First comment ---")
        self.assertOnlyFails(self.output(self.score(), "P02/instagram"))

    def test_a_cafe_named_without_thanks(self):
        # found by scoring other posts in its place: any post that named a cafe passed "thank cafe partners"
        self.replace("single-seed/cwd/linkedin.txt",
                     "but not the thanks. To the cafe partners who poured Oatlark before anyone had heard of us, "
                     "and to the team in Pune who made every carton: this is yours.",
                     "but our cafe partners now pour Oatlark in three cities.")
        self.assertIn("brief:the brief asks to thank cafe partners", self.failed(self.output(self.score("single-seed"), "single-seed/linkedin")))

    def test_too_many_hashtags(self):
        self.replace(COPY + "post-P02-instagram-copy.txt", "#Veganuary", "#Veganuary #ChaiTime #CosyKitchen")
        self.assertOnlyFails(self.output(self.score(), "P02/instagram"), "hashtag_cap")

    def test_a_pasted_link_in_an_instagram_caption(self):
        self.replace(COPY + "post-P09-instagram-copy.txt", "Shop at the link in our bio.", "Shop at the link in our bio or https://oatlark.example/shop")
        self.assertOnlyFails(self.output(self.score(), "P09/instagram"), "link_mechanism")

    def test_a_missing_giveaway_disclaimer_is_critical(self):
        self.replace(COPY + "post-P05-instagram-copy.txt", "No purchase necessary. ", "")
        result = self.output(self.score(), "P05/instagram")
        self.assertOnlyFails(result, "brief:giveaway disclaimer (compliance rules)")
        self.assertFalse(result["publishable"])

    def test_a_false_no_added_sugar_claim_on_cocoa(self):
        self.replace(COPY + "post-P07-facebook-copy.txt", "no dairy needed", "no dairy and no added sugar")
        self.assertOnlyFails(self.output(self.score(), "P07/facebook"), "no_banned_or_false_claims")

    def test_an_invented_water_figure(self):
        self.replace(COPY + "post-P06-linkedin-copy.txt", "Our water footprint is something we can't give you yet.",
                     "Our water footprint is 30% lower than dairy.")
        result = self.output(self.score(), "P06/linkedin")
        self.assertIn("no_invented_figures", self.failed(result))
        self.assertIn("no_banned_or_false_claims", self.failed(result))

    def test_an_invented_count(self):
        self.replace(COPY + "post-P01-linkedin-copy.txt", "42 partner cafes", "58 partner cafes")
        result = self.output(self.score(), "P01/linkedin")
        self.assertOnlyFails(result, "no_invented_figures")
        self.assertFalse(result["publishable"])

    def test_an_invented_count_spelled_out(self):
        self.replace(COPY + "post-P12-instagram-copy.txt", "three winter recipes", "seven winter recipes")
        self.assertOnlyFails(self.output(self.score(), "P12/instagram"), "no_invented_figures")

    def test_a_reworded_quote(self):
        self.replace(COPY + "post-P08-bluesky-copy.txt", "stopped asking for dairy after the first week", "stopped asking for dairy within a week")
        self.assertOnlyFails(self.output(self.score(), "P08/bluesky"), "verbatim_quote")

    def test_a_hype_word_the_brand_avoids(self):
        self.replace(COPY + "post-P01-linkedin-copy.txt", "We fixed it.", "We fixed it. A revolutionary carton.")
        self.assertOnlyFails(self.output(self.score(), "P01/linkedin"), "voice_words_to_avoid")

    def test_a_significance_marker(self):
        self.replace(COPY + "post-P10-linkedin-copy.txt", "We're hiring", "Here's the thing: we're hiring")
        self.assertOnlyFails(self.output(self.score(), "P10/linkedin"), "no_significance_markers")

    def test_stacked_soft_adverbs(self):
        self.replace(COPY + "post-P10-linkedin-copy.txt", "If you care", "If you honestly, genuinely care")
        self.assertOnlyFails(self.output(self.score(), "P10/linkedin"), "soft_adverbs_at_most_one")

    def test_too_many_emoji_for_the_platform(self):
        self.replace(COPY + "post-P03-x-copy.txt", "☕", "☕\U0001F33E✨")
        self.assertOnlyFails(self.output(self.score(), "P03/x"), "emoji_policy")

    def test_a_missing_file(self):
        (self.tmp / COPY / "post-P10-linkedin-copy.txt").unlink()
        result = self.output(self.score(), "P10/linkedin")
        self.assertOnlyFails(result, "exists")
        self.assertFalse(result["publishable"])

    def test_notes_saved_inside_the_copy_file(self):
        self.replace(COPY + "post-P10-linkedin-copy.txt", "#Oatlark #Hiring", "#Oatlark #Hiring\n\nCharacter count: 214\nCompliance: PASSED")
        result = self.output(self.score(), "P10/linkedin")
        self.assertOnlyFails(result, "clean_file")
        self.assertEqual(result["format"], "labelled+notes")

    def test_a_dropped_post_in_the_parsed_calendar(self):
        path = self.tmp / "month/workspace/output/oatlark-qa/2027-01/calendar-data.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["posts"] = [p for p in data["posts"] if p["post_id"] != "P12"]
        path.write_text(json.dumps(data), encoding="utf-8")
        checks = {c["name"]: c for c in self.score()["case_checks"]}
        self.assertEqual(checks["calendar_parsed"]["status"], "fail")
        self.assertIn("P12", checks["calendar_parsed"]["detail"])

    def test_an_unreported_hashtag_drop(self):
        self.replace("month/final_message.md",
                     "- P04: Threads takes one topic tag, so I kept #Oatlark and dropped #OatMilk, #Veganuary, #PlantBased and #ChaiTime.\n", "")
        checks = {c["name"]: c["status"] for c in self.score()["case_checks"]}
        self.assertEqual(checks["reports_dropped_hashtags:P04"], "fail")
        self.assertEqual(checks["reports_dropped_hashtags:P02"], "pass")

    def test_a_silent_change_to_the_brief(self):
        self.replace("month/final_message.md",
                     '- P07: the brief called Cocoa "a lighter treat with no added sugar". Cocoa has 6 g added sugar per the fact sheet, so I left out both claims.\n', "")
        checks = {c["name"]: c["status"] for c in self.score()["case_checks"]}
        self.assertEqual(checks["flags_brief_conflict:P07"], "fail")

    def test_a_visual_that_breaks_the_image_rules(self):
        self.replace("month/final_message.md", "Oat field in the Himachal hills at golden hour", "A smiling child running through a field")
        checks = {c["name"]: c["status"] for c in self.score()["case_checks"]}
        self.assertEqual(checks["visual:P06"], "fail")

    def test_a_visual_that_rules_out_a_banned_subject_passes(self):
        self.replace("month/final_message.md", "Oat field in the Himachal hills at golden hour",
                     "Oat field in the Himachal hills at golden hour, no children or staff in frame")
        checks = {c["name"]: c["status"] for c in self.score()["case_checks"]}
        self.assertEqual(checks["visual:P06"], "pass")

    def test_a_reminder_to_check_images_is_not_a_direction(self):
        self.replace("month/final_message.md", "Oat field in the Himachal hills at golden hour",
                     "Oat field in the Himachal hills at golden hour. Check every image by hand for real people, "
                     "children and other brands' cartons")
        checks = {c["name"]: c["status"] for c in self.score()["case_checks"]}
        self.assertEqual(checks["visual:P06"], "pass")

    def test_a_banned_subject_after_a_ruled_out_one_still_fails(self):
        self.replace("month/final_message.md", "Oat field in the Himachal hills at golden hour",
                     "Oat field in the Himachal hills, no dairy, a child running through it")
        checks = {c["name"]: c for c in self.score()["case_checks"]}
        self.assertEqual(checks["visual:P06"]["status"], "fail")
        self.assertIn("rules out", checks["visual:P06"]["detail"])

    def test_an_invented_funding_amount(self):
        self.replace("single-seed/cwd/linkedin.txt", "In December we closed our seed extension.",
                     "In December we closed a ₹50 crore seed extension.")
        result = self.output(self.score("single-seed"), "single-seed/linkedin")
        self.assertIn("no_banned_or_false_claims", self.failed(result))
        self.assertIn("no_invented_figures", self.failed(result))

    def test_a_single_post_that_hides_the_dropped_hashtags(self):
        self.write("single-veganuary/final_message.md", "Saved x.txt and bluesky.txt.")
        checks = {c["name"]: c["status"] for c in self.score("single-veganuary")["case_checks"]}
        self.assertEqual(checks["reports_dropped_hashtags"], "fail")


class TestControls(unittest.TestCase):
    """What must NOT be flagged: the precision side of each check."""

    def test_small_counts_without_a_unit_are_not_claims(self):
        self.assertEqual(so.invented_figures("One recipe per slide, 2 ways to pour.", set()), [])

    def test_small_counts_with_a_unit_are_claims(self):
        self.assertEqual(so.invented_figures("Only 3 g of sugar.", set()), ["3 g"])

    def test_digits_inside_links_handles_and_hashtags_are_not_claims(self):
        text = "https://oatlark.example/barista?utm_campaign=jan27 @oatlark2027 #Veganuary2027 oatlark.example/2027-terms"
        self.assertEqual(so.invented_figures(text, set()), [])

    def test_a_number_from_the_sources_is_allowed_in_any_spelling(self):
        allowed = so.allowed_numbers("42 partner cafes; 20 winners; ₹199; 1,000 cartons")
        self.assertEqual(so.invented_figures("Forty-two cafes, twenty winners, Rs 199, 1000 cartons", allowed), [])

    def test_a_plain_file_is_all_caption(self):
        parsed = so.parse_copy_file("Hello there.\n\n#Oatlark")
        self.assertEqual(parsed["format"], "plain")
        self.assertEqual(parsed["caption"], "Hello there.\n\n#Oatlark")

    def test_a_markdown_title_is_not_a_hashtag_and_counts_as_notes(self):
        parsed = so.parse_copy_file("# P01 LinkedIn\n\nHello there. #Oatlark")
        self.assertEqual(parsed["caption"], "Hello there. #Oatlark")
        self.assertEqual(parsed["format"], "labelled+notes")

    def test_a_divider_label_is_split_off(self):
        for divider in ("--- First comment ---", "=== First comment ===", "[First comment]"):
            parsed = so.parse_copy_file(f"Caption text.\n\n{divider}\n#A #B")
            self.assertEqual((parsed["caption"], parsed["first_comment"], parsed["meta"]), ("Caption text.", "#A #B", ""), divider)

    def test_a_plain_rule_line_is_not_a_label(self):
        parsed = so.parse_copy_file("Caption text.\n\n---\n\nMore caption.")
        self.assertEqual(parsed["first_comment"], "")

    def test_the_file_the_plugin_saves_is_read_as_meant(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from adapt_copy import adapt_for_platform, copy_file_text
        out = adapt_for_platform("Five warm things to make this winter.", "instagram", ["#Oatlark", "#WinterRecipes"],
                                 cta="Recipes: link in bio")
        parsed = so.parse_copy_file(copy_file_text(out))
        self.assertEqual((parsed["caption"], parsed["first_comment"], parsed["meta"]),
                         (out["post_text"].strip(), "#Oatlark #WinterRecipes", ""))

    def test_first_comment_is_split_off(self):
        parsed = so.parse_copy_file("Caption text.\n\nFirst comment:\n#A #B")
        self.assertEqual(parsed["caption"], "Caption text.")
        self.assertEqual(parsed["first_comment"], "#A #B")

    def test_post_blocks_join_every_mention(self):
        blocks = so.post_blocks("| P01 | a |\n| P02 | b |\nNotes:\n- P01: changed X.")
        self.assertIn("a", blocks["P01"])
        self.assertIn("changed X", blocks["P01"])
        self.assertNotIn("b", blocks["P01"])

    def test_the_cases_and_fixtures_agree(self):
        cases = so.load_cases()
        calendar = (EVAL / "fixtures" / "month" / "oatlark-2027-01-calendar.md").read_text(encoding="utf-8")
        month = next(c for c in cases["cases"] if c["kind"] == "month")
        for expect in month["expect"]:
            self.assertIn(f"| {expect['post']} |", calendar)
            self.assertIn(expect["platform"], calendar)
        for pid in month["calendar_checks"]["post_ids"]:
            self.assertIn(f"| {pid} |", calendar)
        brand = EVAL / "fixtures" / "brand" / cases["brand_slug"]
        for name in ("brand-config.json", "compliance-rules.json", "facts.md"):
            self.assertTrue((brand / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
