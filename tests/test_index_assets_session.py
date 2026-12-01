"""1.32.0: a brand photo library can be indexed with no Google key, by the Claude session itself.

Before 1.32.0 `index_assets.py` analysed each photo only through a Gemini model (a GEMINI_API_KEY or Vertex AI). Without
one, the run wrote a "metadata only" index (file name, size, folder) and exited 3, so `match-assets` had no descriptions
or tags to match on. Every current Claude model reads images, so the session can do the same job:

  1. `--vision session` writes the file data for each new image and a worklist (`session-vision-worklist.json`) naming
     each image and the fields to write. It opens no Google client and sends nothing anywhere.
  2. Claude opens each listed image and writes those fields, one object per image with its id.
  3. `--import-analysis <file> --analyst <model>` checks each object and merges it into the index. Each asset then names
     the model that read it (`analysis_model`, `analysis_via: session`), the same way a Gemini run names its model.

A run with no key still ends with exit 3 and a metadata-only index, and now its summary also offers the session mode.

Stdlib unittest; no network, no Google SDK.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

NOW = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)


def no_client():
    raise AssertionError("session mode must not open a Google client")


class SessionCase(unittest.TestCase):
    def setUp(self):
        import index_assets
        self.ia = index_assets
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        work = Path(self.tmp.name)
        self.photos = work / "photos"
        self.photos.mkdir()
        for name in ("a.jpg", "b.png", "c.webp"):
            (self.photos / name).write_bytes(b"\x89not-really-an-image" + name.encode())
        self.ws = work / "ws"
        self.brand_dir = self.ws / "brands" / "acme"
        self.brand_dir.mkdir(parents=True)
        self.work = work
        for p in (mock.patch.object(self.ia, "WORKSPACE", self.ws),
                  mock.patch.object(self.ia, "open_client", no_client)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, fn, *args, **kwargs):
        out, err, code = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                fn(*args, **kwargs)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def index_session(self, refresh=False):
        return self.call(self.ia.index_all, "acme", str(self.photos), refresh, now=NOW, vision_mode="session")

    def index(self) -> dict:
        return json.loads((self.brand_dir / "asset-index.json").read_text(encoding="utf-8"))

    def worklist(self) -> dict:
        return json.loads((self.brand_dir / self.ia.WORKLIST_NAME).read_text(encoding="utf-8"))

    def results_file(self, items) -> str:
        path = self.work / "results.json"
        path.write_text(json.dumps(items), encoding="utf-8")
        return str(path)

    def good(self, asset_id, **extra):
        item = {"id": asset_id, "description": "A product shot on a white table.", "tags": ["product", "studio"],
                "subjects": ["product"], "dominant_colors_hex": ["#ffffff"], "mood": "clean", "lighting": "studio",
                "setting": "indoor studio", "suitable_for": ["launch post"], "background_removable": True,
                "style_reference_worthy": False}
        item.update(extra)
        return item


class TestSessionRun(SessionCase):

    def test_it_writes_the_file_data_and_a_worklist_and_sends_nothing(self):
        code, out, _ = self.index_session()
        self.assertEqual(code, 0, out)
        summary = json.loads(out)
        self.assertEqual((summary["status"], summary["to_read"]), ("awaiting_session_analysis", 3))
        self.assertIn("--import-analysis", summary["next_step"])
        work = self.worklist()
        self.assertEqual([i["id"] for i in work["images"]], ["asset_001", "asset_002", "asset_003"])
        self.assertTrue(all(Path(i["path"]).exists() for i in work["images"]))
        self.assertIn("description", work["fields"])
        self.assertEqual(work["required"], ["description", "tags"])
        index = self.index()
        self.assertEqual(index["vision_model"]["basis"], "session-pending")
        self.assertTrue(all(not a.get("analysis_model") for a in index["assets"]))

    def test_a_refresh_with_nothing_new_writes_no_worklist(self):
        self.index_session()
        (self.brand_dir / self.ia.WORKLIST_NAME).unlink()
        code, out, _ = self.index_session(refresh=True)
        self.assertEqual((code, json.loads(out)["status"]), (0, "nothing_new_to_read"))
        self.assertFalse((self.brand_dir / self.ia.WORKLIST_NAME).exists())


class TestImport(SessionCase):

    def setUp(self):
        super().setUp()
        self.index_session()

    def test_it_merges_each_image_under_the_model_that_read_it(self):
        items = [self.good("asset_001"), self.good("asset_002"), self.good("asset_003")]
        code, out, _ = self.call(self.ia.import_session_analysis, "acme", self.results_file(items), "Claude Test 9",
                                 now=NOW)
        self.assertEqual(code, 0, out)
        summary = json.loads(out)
        self.assertEqual((summary["merged"], summary["still_metadata_only"]), (3, 0))
        index = self.index()
        for asset in index["assets"]:
            self.assertEqual((asset["analysis_model"], asset["analysis_via"]), ("Claude Test 9", "session"))
            self.assertEqual(asset["ai_description"], "A product shot on a white table.")
            self.assertEqual(asset["tags"], ["product", "studio"])
            self.assertTrue(asset["background_removable"])
        block = index["vision_model"]
        self.assertEqual((block["model"], block["basis"], block["selected_by"]), ("Claude Test 9", "session", "session"))
        self.assertFalse((self.brand_dir / self.ia.WORKLIST_NAME).exists(), "a finished worklist is removed")

    def test_a_partial_import_keeps_the_rest_on_the_worklist(self):
        self.call(self.ia.import_session_analysis, "acme", self.results_file([self.good("asset_002")]), "M", now=NOW)
        self.assertEqual([i["id"] for i in self.worklist()["images"]], ["asset_001", "asset_003"])

    def test_bad_entries_are_refused_by_name_and_good_ones_still_merge(self):
        items = [self.good("asset_001"), self.good("asset_404"), self.good("asset_002", tags="not a list"),
                 {"id": "asset_003", "tags": ["x"]}]
        code, out, _ = self.call(self.ia.import_session_analysis, "acme", self.results_file(items), "M", now=NOW)
        self.assertEqual(code, 0)
        refused = {r["id"]: r["reason"] for r in json.loads(out)["refused"]}
        self.assertIn("no asset", refused["asset_404"])
        self.assertIn("tags", refused["asset_002"])
        self.assertIn("description", refused["asset_003"])
        merged = [a["id"] for a in self.index()["assets"] if a.get("analysis_model")]
        self.assertEqual(merged, ["asset_001"])

    def test_nothing_merged_exits_1_and_leaves_the_index_alone(self):
        before = self.index()
        code, _, _ = self.call(self.ia.import_session_analysis, "acme", self.results_file([self.good("asset_404")]),
                               "M", now=NOW)
        self.assertEqual(code, 1)
        self.assertEqual(self.index(), before)

    def test_long_lists_are_trimmed_and_unknown_fields_dropped(self):
        item = self.good("asset_001", tags=[f"t{i}" for i in range(80)], secret_note="ignore me")
        self.call(self.ia.import_session_analysis, "acme", self.results_file([item]), "M", now=NOW)
        asset = self.index()["assets"][0]
        self.assertEqual(len(asset["tags"]), self.ia.SESSION_FIELDS["tags"][1])
        self.assertNotIn("secret_note", json.dumps(asset))

    def test_the_analyst_is_required(self):
        code, out, _ = self.call(self.ia.import_session_analysis, "acme", self.results_file([self.good("asset_001")]),
                                 "  ", now=NOW)
        self.assertEqual(code, 2)
        self.assertIn("--analyst", json.loads(out)["error"])

    def test_a_file_that_is_not_json_exits_2(self):
        path = self.work / "bad.json"
        path.write_text("{nope", encoding="utf-8")
        code, _, _ = self.call(self.ia.import_session_analysis, "acme", str(path), "M", now=NOW)
        self.assertEqual(code, 2)

    def test_an_object_with_a_results_list_is_accepted(self):
        path = self.results_file({"results": [self.good("asset_001")]})
        code, out, _ = self.call(self.ia.import_session_analysis, "acme", path, "M", now=NOW)
        self.assertEqual((code, json.loads(out)["merged"]), (0, 1))


class TestNoKeyOffersTheSessionMode(SessionCase):

    def test_a_run_with_no_key_still_exits_3_and_names_the_session_mode(self):
        with mock.patch.object(self.ia, "open_client", lambda: (None, None, "no-credentials: nothing set")):
            code, out, _ = self.call(self.ia.index_all, "acme", str(self.photos), False, now=NOW)
        self.assertEqual(code, 3)
        summary = json.loads(out[out.index("{"):])
        self.assertIn("--vision session", summary["no_key_option"])

    def test_a_request_error_is_not_told_to_switch_modes(self):
        class Broken:
            class models:  # noqa: N801 - mirrors the SDK shape
                @staticmethod
                def generate_content(**_):
                    raise RuntimeError("boom")
        with mock.patch.object(self.ia, "open_client", lambda: (Broken(), "ai-studio-fallback", None)), \
                mock.patch.object(self.ia, "decide", lambda *a, **k: {"model": "m", "warnings": [], "offline": False}), \
                mock.patch.object(self.ia, "report", lambda d: None), \
                mock.patch.dict(sys.modules, {"google": mock.MagicMock(), "google.genai": mock.MagicMock(),
                                              "google.genai.types": mock.MagicMock()}):
            code, out, _ = self.call(self.ia.index_all, "acme", str(self.photos), False, now=NOW)
        self.assertEqual(code, 3)
        self.assertNotIn("no_key_option", json.loads(out[out.index("{"):]))


if __name__ == "__main__":
    unittest.main()
