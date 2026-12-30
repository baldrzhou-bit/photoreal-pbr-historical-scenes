"""Read-only checks for visible evaluated Blender meshes. Use background Blender."""
import argparse
import json
from pathlib import Path
import sys

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np


def array(collection, field, width, dtype=np.float32):
    values = np.empty(len(collection) * width, dtype=dtype)
    collection.foreach_get(field, values)
    return values.reshape(-1, width)


def check_mesh(mesh, transform, pair_trees, name):
    mesh.calc_loop_triangles()
    triangles = mesh.loop_triangles
    report = {"vertices": len(mesh.vertices), "triangles": len(triangles),
              "material_slots": [m.name if m else None for m in mesh.materials],
              "uv": {}, "tangent_uv": None}
    if not len(mesh.vertices):
        return report
    local = array(mesh.vertices, "co", 3).astype(np.float64)
    world = local @ transform[:3, :3].T + transform[:3, 3]
    if not np.isfinite(world).all():
        raise ValueError(f"Nonfinite position in {mesh.name}")
    report["aabb"] = [world.min(axis=0).tolist(), world.max(axis=0).tolist()]
    edges = array(mesh.loops, "edge_index", 1, np.int32).ravel()
    counts = np.bincount(edges, minlength=len(mesh.edges))
    used = array(mesh.edges, "vertices", 2, np.int32)
    report.update(loose_edges=int((counts == 0).sum()), boundary_edges=int((counts == 1).sum()),
                  multi_face_edges=int((counts > 2).sum()),
                  loose_vertices=len(mesh.vertices) - int(np.count_nonzero(
                      np.bincount(used.ravel(), minlength=len(mesh.vertices)))))
    if not len(triangles):
        return report
    idx = array(triangles, "vertices", 3, np.int32)
    if name in pair_trees:
        pair_trees[name] = BVHTree.FromPolygons(world.tolist(), idx.tolist(), all_triangles=True)
    xyz = world[idx]
    area = np.linalg.norm(np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0]), axis=1) / 2
    report["zero_area_triangles"] = int((area == 0).sum())
    report["min_area_world_units2"] = float(area.min())
    report["mirrored_transform"] = bool(np.linalg.det(transform[:3, :3]) < 0)
    del xyz, idx
    loops = array(triangles, "loops", 3, np.int32)
    for layer in mesh.uv_layers:
        uv = (array(layer.uv, "vector", 2) if hasattr(layer, "uv")
              else array(layer.data, "uv", 2))
        uv = uv[loops].astype(np.float64)
        a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
        det = a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0]
        report["uv"][layer.name] = dict(zero_area=int((det == 0).sum()),
                                        nonfinite=int((~np.isfinite(det)).sum()),
                                        negative_orientation=int((det < 0).sum()))
        del uv, a, b, det
    if mesh.uv_layers.active:
        layer_name = mesh.uv_layers.active.name
        report["tangent_uv"] = layer_name
        try:
            mesh.calc_tangents(uvmap=layer_name)
            t = array(mesh.loops, "tangent", 3)
            n = array(mesh.loops, "normal", 3)
            signs = array(mesh.loops, "bitangent_sign", 1).ravel()
            valid = ((np.abs(np.linalg.norm(t, axis=1)-1) < .001)
                     & (np.abs(np.linalg.norm(n, axis=1)-1) < .001)
                     & (np.abs((t*n).sum(axis=1)) < .001) & (np.abs(signs) == 1))
            report["suspect_basis_corners"] = int((~valid).sum())
        except (RuntimeError, ValueError) as exc:
            report["tangent_error"] = str(exc)
        finally:
            mesh.free_tangents()
    return report


def candidates(items):
    # Closed boxes. Touching, coincident and intersecting boxes are all candidates.
    boxes = sorted((r["aabb"][0], r["aabb"][1], r["name"]) for r in items if "aabb" in r)
    active = []
    for point, end, name in boxes:
        active = [b for b in active if b[1][0] >= point[0]]
        for lo, hi, other in active:
            if all(hi[i] >= point[i] and lo[i] <= end[i] for i in (1, 2)):
                yield other, name
        active.append((point, end, name))


def main():
    if not bpy.app.background or "--" not in sys.argv:
        raise RuntimeError("Run in background Blender with -- --out NEW_FILE.json")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--collection")
    cli.add_argument("--pairs", action="store_true")
    cli.add_argument("--pair", nargs=2, metavar=("A", "B"), help="BVH surface test on two object names")
    args = cli.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.out.exists() or args.out.is_symlink():
        raise FileExistsError(args.out)
    scene = bpy.context.scene
    objects = bpy.data.collections[args.collection].all_objects if args.collection else scene.objects
    deps = bpy.context.evaluated_depsgraph_get()
    pair_trees = dict.fromkeys(args.pair or [])
    if args.pair and len(pair_trees) != 2:
        raise ValueError("Choose two different mesh objects")
    items, skipped = [], []
    for obj in objects:
        if obj.type != "MESH" or not obj.visible_get():
            skipped.append({"name": obj.name, "type": obj.type, "reason": "not mesh or not visible"})
            continue
        evaluated = obj.evaluated_get(deps)
        transform = np.array(evaluated.matrix_world, dtype=np.float64)
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=deps)
        try:
            data = check_mesh(mesh, transform, pair_trees, obj.name)
            items.append(dict(name=obj.name, transform=transform.tolist(), **data))
        finally:
            evaluated.to_mesh_clear()
    if not items:
        raise ValueError("No directly visible mesh objects in scope")
    result = dict(file=bpy.data.filepath, blender=bpy.app.version_string, scene=scene.name,
                  view_layer=bpy.context.view_layer.name, frame=scene.frame_current,
                  units=scene.unit_settings.system, scale_length=scene.unit_settings.scale_length,
                  collection=args.collection, objects=items, skipped=skipped,
                  triangles=sum(r["triangles"] for r in items))
    if args.pairs:
        result["aabb_candidates_only"] = list(candidates(items))
    if args.pair:
        if None in pair_trees.values():
            raise ValueError("Both named objects must be visible meshes with triangles in scope")
        a, b = pair_trees.values()
        hits = a.overlap(b)
        result["surface_test"] = dict(objects=args.pair, triangle_pair_count=len(hits),
                                      example_triangle_pairs=hits[:20])
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, allow_nan=False, indent=2)
    print("Mesh readback:", len(items), "objects,", result["triangles"], "triangles,", args.out)


if __name__ == "__main__":
    main()
