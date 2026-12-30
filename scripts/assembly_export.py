"""Private Blender worker used by assembly.py. Evaluated world-space meshes only."""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def self_test(points, triangles):
    # A disconnected fastener or insert has its own shell. It is not a fold of
    # the surrounding surface. Converge vertex labels by jumping to their roots.
    labels = np.arange(len(points))
    edges = triangles[:, [0, 1, 2]].ravel()
    end = triangles[:, [1, 2, 0]].ravel()
    while True:
        a, b = labels[edges], labels[end]
        if np.array_equal(a, b):
            break
        np.minimum.at(labels, np.maximum(a, b), np.minimum(a, b))
        labels = labels[labels]
    faces = triangles.tolist()
    roots = labels[triangles[:, 0]]
    tree = BVHTree.FromPolygons(points.tolist(), faces, all_triangles=True)
    count, examples = 0, []
    for i, j in tree.overlap(tree):
        if i < j and roots[i] == roots[j] and set(faces[i]).isdisjoint(faces[j]):
            count += 1
            if len(examples) < 10:
                examples.append((i, j))
    return count, examples


def main(folder):
    req = json.loads((folder / "request.json").read_text())
    scene = bpy.context.scene
    scene.frame_set(req["frame"])
    if scene.frame_current != req["frame"] or Path(bpy.data.filepath).resolve() != Path(req["source"]):
        raise ValueError("Unexpected file or frame")
    units = req.get("mm_per_unit")
    if units is None:
        if scene.unit_settings.system == "NONE":
            raise ValueError("Unitless scene. Supply mm_per_unit in the plan.")
        units = scene.unit_settings.scale_length * 1000
    result = dict(mm_per_unit=units, frame=scene.frame_current, blender=bpy.app.version_string,
                  scene=scene.name, view_layer=bpy.context.view_layer.name, objects={})
    graph = bpy.context.evaluated_depsgraph_get()
    for i, key in enumerate(req["objects"]):
        ob = scene.objects.get(key)
        if ob is None or ob.type != "MESH" or not ob.visible_get():
            raise ValueError(f"Missing, hidden or non-mesh object: {key}")
        obj = ob.evaluated_get(graph)
        mesh = obj.to_mesh(depsgraph=graph)
        try:
            mesh.calc_loop_triangles()
            points = np.empty(3 * len(mesh.vertices), "f")
            mesh.vertices.foreach_get("co", points)
            tri = np.empty(3 * len(mesh.loop_triangles), "i")
            mesh.loop_triangles.foreach_get("vertices", tri)
            tri = tri.reshape(-1, 3)
            mat = np.asarray(obj.matrix_world, dtype=float)
            xyz = (points.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]) * units
            if not len(tri) or not np.isfinite(xyz).all() or not np.linalg.det(mat[:3, :3]):
                raise ValueError(f"Empty or singular mesh: {key}")
            if np.linalg.det(mat[:3, :3]) < 0:
                tri = tri[:, ::-1].copy()
            count, examples = self_test(xyz, tri)
            result["objects"][key] = dict(triangles=len(tri), self_hits=count,
                                          examples=examples, issues=[])
            np.savez(folder / f"{i}.npz", points=xyz, triangles=tri)
        finally:
            obj.to_mesh_clear()
    (folder / "capture.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    if not bpy.app.background:
        raise RuntimeError("Use background Blender")
    main(Path(sys.argv[sys.argv.index("--") + 1]))
