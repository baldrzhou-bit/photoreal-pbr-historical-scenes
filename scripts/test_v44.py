"""Synthetic, offline tests for registered SDR look comparisons."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image
import look_compare as lk


class LookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.save("a", [[255, 0], [0, 0]])
        self.save("b", [[0, 255], [0, 0]])
        self.save("c", [[0, 255], [0, 0]])
        self.row = dict(id="one", group="mast", split="tune", base="a.png",
                        candidate="b.png", reference="c.png", repeat="a.png")
        self.patch = dict(id="glint", rect=[0, 0, 2, 2], purpose="target", top_percent=25)
        self.row["regions"] = [self.patch]
        self.spec = dict(encoding="sRGB8", aligned=True, samples=[self.row])

    def save(self, tag, gray):
        rgb = np.repeat(np.uint8(gray)[..., None], 3, axis=-1)
        Image.fromarray(rgb).save(self.root / (tag + ".png"))

    def run_measure(self, block=1):
        (self.root / "input.json").write_text(json.dumps(self.spec), encoding="utf-8")
        return lk.measure(self.root, "input.json", block)

    def test_base_picks_highlights_once(self):
        row = self.run_measure(2)["samples"][0]
        self.assertEqual(row["distance"]["base"]["de76"], 0)
        self.assertEqual(row["distance"]["noise"]["de76"], 0)
        patch = row["regions"][0]
        self.assertEqual(patch["pixels"], 1)
        self.assertAlmostEqual(patch["distance"]["base"]["de76"], 100, places=3)
        self.assertEqual(patch["readings"]["candidate"]["L"], 0)
        self.assertEqual(patch["readings"]["candidate"]["any0"], 1)
        self.assertEqual(patch["readings"]["base"]["any255"], 1)
        self.assertAlmostEqual(row["readings"]["base"]["Y"], 64)
        self.assertAlmostEqual(row["readings"]["base"]["L"], 27, delta=.3)

    def test_mask_before_percentile_keeps_ties(self):
        Image.fromarray(np.uint8([[0, 255], [0, 255]])).save(self.root / "mask.png")
        self.patch.update(mask="mask.png", purpose="protect")
        report = self.run_measure()
        patch = report["samples"][0]["regions"][0]
        self.assertEqual(patch["pixels"], 2)
        self.assertAlmostEqual(patch["readings"]["candidate"]["span"], 80, places=3)
        self.assertEqual(report["summary"]["all"]["review"][0]["purpose"], "protect")
        self.assertIn("mask.png", report["sha256"])

    def test_signed_colour_and_baseline_bins(self):
        red = np.zeros((2, 2, 3), np.uint8)
        red[..., 0] = 255
        Image.fromarray(red).save(self.root / "a.png")
        report = self.run_measure()
        row = report["summary"]["tune"]["curves"]["vivid"][0]
        self.assertEqual(row["blocks"], 4)
        self.assertEqual(row["means"]["base"]["BR"], -255)
        self.assertEqual(row["means"]["candidate"]["BR"], 0)
        self.assertAlmostEqual(row["means"]["base"]["C"], 104.55, delta=.2)

    def test_report_crossing_despite_improvement(self):
        for i, v in zip("abc", (30, 150, 140)):
            self.save(i, [[v, v], [v, v]])
        result = self.run_measure()["summary"]["all"]
        self.assertEqual(result["closer"], 1)
        self.assertIn("L", result["review"][0]["crossed"])

    def test_holdout_unchanged_and_regressed(self):
        self.spec["samples"].extend([
            dict(self.row, id="two", group="wheel", split="holdout", reference="a.png"),
            dict(self.row, id="three", group="wheel", split="holdout", candidate="a.png")])
        rows = self.run_measure()["summary"]
        self.assertEqual(rows["holdout"]["equal"], ["three"])
        self.assertEqual(rows["holdout"]["worse"], ["two"])
        self.assertEqual(rows["holdout"]["largest_remaining_error"], "two")
        self.assertAlmostEqual(rows["all"]["mean_readings"]["base"]["stdY"],
                               255 * 3**.5 / 4, places=4)
        self.assertEqual(rows["all"]["closer"], 1)
        self.assertEqual(rows["holdout"]["regions"], 2)
        self.assertAlmostEqual(rows["tune"]["base"]["de76"], 50, places=3)
        self.assertNotIn("noise", lk.compare({k: np.zeros((2, 6)) for k in lk.ROLES}))

    def test_wrong_size_encoding_or_registration(self):
        for changes in (dict(encoding="PQ"), dict(aligned=False), dict(samples=[])):
            prior = self.spec
            self.spec = dict(prior, **changes)
            with self.assertRaises(ValueError):
                self.run_measure()
            self.spec = prior
        with self.assertRaises(ValueError):
            self.run_measure(3)
        self.save("b", [[0]])
        with self.assertRaises(ValueError):
            self.run_measure()

    def test_bad_masks_and_selections(self):
        for a in ([[1, 255], [0, 0]], [[0, 0], [0, 0]], [[255]]):
            Image.fromarray(np.uint8(a)).save(self.root / "mask.png")
            self.patch["mask"] = "mask.png"
            with self.assertRaises(ValueError):
                self.run_measure()
        del self.patch["mask"]
        for edit in (dict(rect=[-1, 0, 1, 1]), dict(top_percent=0), dict(top_percent=True),
                     dict(purpose="wrong"), dict(rect=[0, 0, 2, 3])):
            self.row["regions"] = [dict(self.patch, **edit)]
            with self.assertRaises(ValueError):
                self.run_measure()

    def test_reject_leakage_and_escape(self):
        self.spec["samples"].append(dict(self.row, id="other", split="holdout"))
        with self.assertRaises(ValueError):
            self.run_measure()
        self.spec["samples"][-1] = copy.deepcopy(self.row)
        with self.assertRaises(ValueError):
            self.run_measure()
        self.spec["samples"].pop()
        self.row["base"] = str((self.root / "a.png").resolve())
        with self.assertRaises(ValueError):
            self.run_measure()

    def test_invalid_image_format(self):
        for mode in ("RGBA", "I;16", "P"):
            Image.new(mode, (2, 2)).save(self.root / "b.png")
            with self.assertRaises(ValueError):
                self.run_measure()


if __name__ == "__main__":
    unittest.main(verbosity=2)
