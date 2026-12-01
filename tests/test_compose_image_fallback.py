"""Background removal still works without rembg, on today's Pillow and after Pillow 14 (1.31.3).

When rembg is not installed, `compose_image.remove_background` falls back to turning near-white pixels
transparent. That fallback read the pixels with `Image.getdata()`, which Pillow deprecates and removes in
Pillow 14 (due 2027-10-15). It now uses `get_flattened_data()` where Pillow has it and `getdata()` on older
Pillow. This test forces the fallback (rembg made unimportable) and turns deprecation warnings into errors,
so the old call would fail it.

Stdlib unittest; needs Pillow and skips without it.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"

try:
    from PIL import Image
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False


def _load():
    spec = importlib.util.spec_from_file_location("sf_compose_image_fallback", SCRIPTS / "compose_image.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(HAVE_PIL, "needs Pillow")
class TestThresholdFallback(unittest.TestCase):

    def test_white_turns_transparent_and_colour_stays(self):
        ci = _load()
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "in.png", Path(td) / "out.png"
            img = Image.new("RGB", (4, 2), (255, 255, 255))
            img.putpixel((0, 0), (200, 30, 40))
            img.save(src)
            with mock.patch.dict(sys.modules, {"rembg": None}), warnings.catch_warnings():
                warnings.simplefilter("error", DeprecationWarning)
                result = ci.remove_background(str(src), str(out))
            self.assertEqual(result.get("method"), "threshold_fallback", result)
            done = Image.open(out).convert("RGBA")
            self.assertEqual(done.getpixel((0, 0)), (200, 30, 40, 255), "a coloured pixel must keep its colour")
            self.assertEqual(done.getpixel((3, 1))[3], 0, "a white pixel must become transparent")


if __name__ == "__main__":
    unittest.main()
