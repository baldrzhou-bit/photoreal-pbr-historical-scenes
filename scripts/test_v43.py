"""Offline regression tests. BLENDER_PATH enables an end-to-end disposable .blend."""
import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import interfaces as api
import scene

HERE = Path(__file__).resolve().parent
BLENDER = os.getenv("BLENDER_PATH")
SOLIDS = all(importlib.util.find_spec(p) for p in ("manifold3d", "numpy"))
IMAGES = all(importlib.util.find_spec(p) for p in ("PIL", "numpy"))


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.write("Body.blend", b"offline fixture")
        self.plan = {"version": "v", "source": "Body.blend", "frame": 1, "interfaces": [
            dict(id="seam", a="Body", b="Trim", plane=["Z", 5], module="bay",
                 max_overlap_mm3=0, gap_mm=[0, .1])]}
        self.write("plan.json", self.plan)

    def write(self, name, item):
        p = self.root / name
        if isinstance(item, bytes):
            p.write_bytes(item)
        else:
            p.write_text(json.dumps(item), encoding="utf-8")
        return p

    def csv(self, name, header, rows):
        with (self.root / name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)

    def test_existing_project(self):
        self.csv("Modules.csv", ["id"], [["bay"]])
        self.csv("Checks.csv", ["id", "版本", "结论", *scene.BASE_CHECKS],
                 [["bay", "v", "通过", *(["plan.json"] * len(scene.BASE_CHECKS))]])
        cmd = [sys.executable, str(HERE / "scene.py"), "gate", str(self.root), "--version", "v"]
        before = subprocess.run(cmd, capture_output=True, check=True)
        self.assertTrue(json.loads(before.stdout)["records_ok"])
        self.assertNotEqual(subprocess.run(cmd + ["--interfaces"], capture_output=True).returncode, 0)
        self.csv("Modules.csv", ["id", "关键接口"], [["bay", "seam"]])
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_stale_declaration_cannot_disable_checks(self):
        self.csv("Modules.csv", ["id", "关键接口"], [["bay", ""]])
        self.csv("Checks.csv", ["id", "版本", "结论", *scene.BASE_CHECKS],
                 [["bay", "v", "通过", *(["plan.json"] * len(scene.BASE_CHECKS))]])
        self.csv("Interfaces.csv", api.FIELDS, [["gap", "v", "bay"] + ["a"]*(len(api.FIELDS) - 3)])
        cmd = [sys.executable, str(HERE / "scene.py"), "gate", str(self.root), "--version", "v"]
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_small_interference_needs_justification(self):
        part = dict(triangles=12, shells=1, self_hits=0, issues=[])
        seam = self.plan["interfaces"][0]
        seam.update(max_overlap_mm3=2, fit_reason="sealed gasket")
        plan, _ = api.plan_data(self.root, self.write("fit.json", self.plan))
        sample = dict(seam, status="measured", overlap_mm3=1.9, largest_pair_mm3=1,
                      candidates=2, gap_mm=0, section_mm2=1)
        def decide():
            return api.assess(plan, dict(Body=part, Trim=part), {"seam": sample}, None)
        self.assertFalse(decide())
        sample["overlap_mm3"] = 2.1
        self.assertTrue(decide())

    def test_recheck_transitive(self):
        from argparse import Namespace
        jobs = self.write("jobs.json", {"casting": {"inputs": ["Body.blend"], "peak_mib": 10},
                                        "paint": {"needs": ["casting"]}, "other": {"inputs": ["plan.json"]}})
        old = self.write("old.json", {k: api.digest(self.root / k) for k in ("Body.blend", "plan.json")})
        args = Namespace(jobs=jobs, root=self.root, index=old, budget_mib=9)
        self.assertEqual(scene.recheck(args)["recheck"], [])
        self.write("Body.blend", b"edit")
        r = scene.recheck(args)
        self.assertEqual(r["recheck"], ["casting", "paint"])
        self.assertEqual(r["jobs"]["casting"]["budget"], "拆批复测")
        self.write("jobs.json", {"a": {"needs": ["b"]}, "b": {"needs": ["a"]}})
        with self.assertRaises(ValueError):
            scene.recheck(args)

    def test_input_validation(self):
        for patch in ({"max_overlap_mm3": 1}, {"gap_mm": [2, 1]}, {"plane": ["x", 0]},
                      {"a": "Trim"}, {"max_overalp_mm3": 0}, {"max_overlap_mm3": False}):
            bad = {**self.plan, "interfaces": [{**self.plan["interfaces"][0], **patch}]}
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                api.plan_data(self.root, self.write("bad.json", bad))
        with self.assertRaises(ValueError):
            api.inside(self.root, str(HERE / "scene.py"))

    def test_forged_pass_and_stale_source(self):
        part = dict(triangles=20, shells=1, self_hits=0, issues=[])
        svg = self.write("slice.svg", b"<svg/>")
        m = dict(self.plan["interfaces"][0], status="measured", overlap_mm3=0, largest_pair_mm3=0,
                 section_mm2=0, gap_mm=.08, candidates=1, section=svg.name, section_sha256=api.digest(svg))
        doc = dict(schema=api.SCHEMA, plan="plan.json", plan_sha256=api.digest(self.root / "plan.json"),
                   source="Body.blend", source_sha256=api.digest(self.root / "Body.blend"), version="v",
                   frame=1, mm_per_unit=1, objects=dict(Body=part, Trim=part), results={"seam": m},
                   issues=[], ok=True)

        def check():
            api.verify_report(self.root, self.write("report.json", doc), "v")

        check()
        for patch in [dict(gap_mm=1), dict(overlap_mm3=20), dict(status="unknown"), dict(b="Other")]:
            doc["results"]["seam"] = {**m, **patch}
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                check()
        doc["results"]["seam"] = m
        for field in ("shells", "self_hits"):
            previous = part[field]
            part[field] = 0 if field == "shells" else 1
            with self.assertRaises(ValueError):
                check()
            part[field] = previous
        self.write("slice.svg", b"<svg>edited</svg>")
        with self.assertRaises(ValueError):
            check()
        self.write("slice.svg", b"<svg/>")
        self.write("Body.blend", b"post-review edit")
        with self.assertRaises(ValueError):
            check()

    @unittest.skipUnless(IMAGES, "Pillow + NumPy")
    def test_ao_local_regions_and_phase(self):
        from PIL import Image
        from ao_compare import measure, STATE
        entries = []
        for role, gray in dict(normal=[20, 60], white=[25, 60], ao=[90, 255], ao_white=[255, 255],
                               base=[50, 40], base_white=[50, 40], repeat=[21, 60]).items():
            pic = Image.new("L", (2, 1))
            pic.putdata(gray)
            pic.save(self.root / (role + ".png"))
            entries.append([role, role + ".png"] + ["1"] * len(STATE))

        def read():
            self.csv("take.csv", ["role", "image", *STATE], entries)
            return measure(self.root, "take.csv", [0, 0, 2, 1])["measurements"]

        actual = read()
        self.assertEqual(actual["cavity"]["mean_delta"], 5)
        self.assertEqual(actual["cavity"]["repeat_mae"], 1)
        self.assertEqual(actual["open"]["mean_delta"], 0)
        self.assertEqual(actual["base_rgb"]["changed_pixels"], 0)
        entries[1][2 + STATE.index("frame")] = "2"
        with self.assertRaisesRegex(ValueError, "frame"):
            read()

    @unittest.skipUnless(SOLIDS, "NumPy + manifold3d")
    def test_enclosed_and_floating_group(self):
        from assembly import connected, compare, section, shells, solid
        import numpy as np
        cube = solid.Manifold.cube((10, 10, 10))
        inner = solid.Manifold.cube((2, 2, 2)).translate((3, 3, 3))
        m = compare({"gap_mm": [0, 1]}, [cube], [inner])
        self.assertAlmostEqual(m["overlap_mm3"], 8)
        self.assertAlmostEqual(m["gap_mm"], 0)
        for axis in "XYZ":
            self.assertAlmostEqual(section([inner], axis, 4).area(), 4)
        with self.assertRaises(ValueError):
            section([cube], "X", 12)
        group = dict(base=[cube], clamped=[cube.translate((10, 0, 0))],
                     floating=[cube.translate((21, 0, 0)), cube.translate((31, 0, 0))])
        support = connected(group, dict(anchors=["base"], gap_mm=.1))
        self.assertEqual(support["unanchored"], [["floating", 0], ["floating", 1]])
        with self.assertRaises((ValueError, solid.ManifoldError)):
            shells(np.eye(3), np.array([[0, 1, 2]]))

    @unittest.skipUnless(BLENDER and SOLIDS and IMAGES, "BLENDER_PATH + NumPy + Pillow + manifold3d")
    def test_blender_to_gate(self):
        from PIL import Image
        from assembly import run
        fixture = """
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.unit_settings.system = 'METRIC'
bpy.context.scene.unit_settings.scale_length = 0.001
for name, x in [('Body', 5), ('Trim', 15.05)]:
    bpy.ops.mesh.primitive_cube_add(size=10, location=(x, 5, 5))
    bpy.context.object.name = name
def specimen(name, vertices, faces):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.update()
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, data))
specimen('Open', [(0,0,0), (0,1,0), (1,0,0)], [(0,1,2)])
specimen('Fold', [(0,0,0), (2,0,0), (0,2,0), (.5,.5,-1), (.5,.5,1), (2,2,0)],
         [(0,1,2), (3,4,5), (2,3,5)])
bpy.ops.wm.save_as_mainfile(filepath=PATH, check_existing=False)
"""
        src = self.root / "Body.blend"
        src.unlink()
        subprocess.run([BLENDER, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code",
                        "1", "--python-expr", f"PATH={str(src)!r}\n" + fixture], check=True)
        original = api.digest(src)
        self.plan["support"] = dict(anchors=["Body"], gap_mm=.06)
        self.write("plan.json", self.plan)
        self.assertEqual(run(self.root, "plan.json", "proof", BLENDER), 0)
        self.assertEqual(original, api.digest(src))
        report = self.root / "proof/assembly.json"
        doc = api.verify_report(self.root, report, "v")
        self.assertAlmostEqual(doc["results"]["seam"]["gap_mm"], .05, places=4)
        self.assertFalse(doc["support"]["unanchored"])
        for name in ("Modules", "Cameras", "Checks"):
            self.assertFalse((self.root / (name + ".csv")).exists())
        self.csv("Modules.csv", ["id", "关键接口", "验收机位"], [["bay", "seam", "near"]])
        self.csv("Cameras.csv", ["id"], [["near"]])
        self.csv("Checks.csv", ["id", "版本", "结论", *scene.BASE_CHECKS],
                 [["bay", "v", "通过", *(["plan.json"] * len(scene.BASE_CHECKS))]])
        png = self.root / "placeholder.png"
        Image.new("RGB", (8, 8)).save(png)
        self.csv("Interfaces.csv", api.FIELDS, [["seam", "v", "bay", "Body", "Trim", "plan.json",
                 "near", "proof/assembly.json", png.name, api.digest(png), "通过", "test only"]])
        cmd = [sys.executable, str(HERE / "scene.py"), "gate", str(self.root), "--version", "v"]
        result = json.loads(subprocess.check_output(cmd))
        self.assertTrue(result["interfaces"]["measured_ok"])
        with self.assertRaises(ValueError):
            run(self.root, "plan.json", "proof", BLENDER)
        self.assertEqual(result["interfaces"]["user_approval"], "不推断")
        png.write_bytes(b"changed")
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)
        del self.plan["support"]
        for name in ("Open", "Fold"):
            self.plan["interfaces"].append(dict(self.plan["interfaces"][0], id=name, b=name))
        self.write("plan.json", self.plan)
        self.assertEqual(run(self.root, "plan.json", "broken", BLENDER), 1)
        data = json.loads((self.root / "broken/assembly.json").read_text())
        self.assertGreater(data["objects"]["Fold"]["self_hits"], 0)
        self.assertEqual(data["results"]["Open"]["status"], "unknown")
        self.assertEqual(data["results"]["seam"]["status"], "measured")
        self.assertFalse(data["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
