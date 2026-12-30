"""Measure planned interfaces on a saved .blend without loading plugins into Blender."""
import argparse
from html import escape
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

from interfaces import SCHEMA, assess, digest, inside, plan_data, require

try:
    import manifold3d as solid
    import numpy as np
except ImportError as exc:
    raise SystemExit(f"安装到运行本脚本的外部 Python 环境：numpy, manifold3d>=4.0 ({exc})") from None


GEOMETRY_ERRORS = (RuntimeError, ValueError, OverflowError, solid.ManifoldError)


def capture(root, plan, keys, blender, folder):
    req = dict(frame=plan["frame"], objects=keys, source=str(inside(root, plan["source"])),
               mm_per_unit=plan.get("mm_per_unit"))
    (folder / "request.json").write_text(json.dumps(req), encoding="utf-8")
    subprocess.run([blender, "-b", "--factory-startup", "--disable-autoexec", req["source"],
                    "--python-exit-code", "1", "-P", str(Path(__file__).with_name("assembly_export.py").resolve()),
                    "--", str(folder)], stdout=sys.stderr, check=True)
    return json.loads((folder / "capture.json").read_text(encoding="utf-8"))


def checked(body):
    require(body.status() == solid.Error.NoError, f"实体运算失败 {body.status()}")
    return body


def shells(points, triangles):
    xyz = points[triangles]
    cross = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    require(np.all(np.linalg.norm(cross, axis=1) > 0), "存在退化面")
    body = checked(solid.Manifold(solid.Mesh64(
        np.ascontiguousarray(points, dtype=np.float64),
        np.ascontiguousarray(triangles, dtype=np.uint64))))
    parts = body.decompose()
    require(parts, "没有闭合壳")
    for part in parts:
        v = checked(part).volume()
        require(math.isfinite(v) and v > 0, "体积为零或法线反向")
    return parts


def pairs(left, right, pad):
    """Broad phase, including touching, fully contained and same-mesh pairs."""
    boxes = np.array([b.bounding_box() for b in right])
    for i, a in enumerate(left):
        box = np.asarray(a.bounding_box())
        near = ((boxes[:, :3] <= box[3:] + pad).all(1) &
                (boxes[:, 3:] >= box[:3] - pad).all(1))
        for j in np.flatnonzero(near):
            if left is not right or i < j:
                yield i, int(j)


def overlap(a, b):
    volume = checked(a ^ b).volume()
    require(math.isfinite(volume) and volume >= 0, "交集体积无效")
    return volume


def compare(row, left, right):
    # Sum across shell pairs. May count overlapping subparts more than once.
    # Set the engineering allowance for this exact pair of evaluated objects.
    bound = row["gap_mm"][1] if "gap_mm" in row else None
    radius = bound + max(1e-5, bound * 1e-6) if bound is not None else 0.0
    gap = radius
    count, total, peak = 0, 0., 0.
    for i, j in pairs(left, right, radius):
        a, b = left[i], right[j]
        vol = overlap(a, b)
        count += 1
        total += vol
        peak = max(peak, vol)
        if gap:
            distance = 0. if vol > 0 else a.min_gap(b, gap)
            require(math.isfinite(distance) and distance >= 0, "间隙求解失败")
            gap = min(gap, distance)
    m = dict(candidates=count, overlap_mm3=total, largest_pair_mm3=peak)
    if bound is not None:
        m.update(gap_mm=gap if gap < radius else None, search_radius_mm=radius)
    return m


def connected(parts, config):
    """Check all positive shells in this small assembly, not just object origins."""
    names = [(key, i) for key in parts for i in range(len(parts[key]))]
    solids = [parts[k][i] for k, i in names]
    tol = config["gap_mm"]
    links = [set() for _ in names]
    reachable = {i for i, (k, _) in enumerate(names) if k in config["anchors"]}
    for i, j in pairs(solids, solids, tol):
        a, b = solids[i], solids[j]
        if a.min_gap(b, tol + max(1e-5, tol * 1e-6)) <= tol:
            links[i].add(j)
            links[j].add(i)
    queue = list(reachable)
    while queue:
        other = links[queue.pop()] - reachable
        reachable.update(other)
        queue.extend(other)
    return dict(status="measured", tested_shells=len(names),
                unanchored=[list(n) for i, n in enumerate(names) if i not in reachable])


def section(parts, axis, value):
    # Cyclic permutations preserve winding. Project X -> YZ, Y -> ZX, Z -> XY.
    order = {"X": [1, 2, 0], "Y": [2, 0, 1], "Z": [0, 1, 2]}[axis]
    matrix = np.eye(3, 4)[order]
    cuts = [checked(s.transform(matrix)).slice(value) for s in parts]
    cut = solid.CrossSection.batch_boolean(cuts, solid.OpType.Add)
    require(not cut.is_empty() and cut.area() > 0, "剖面没有切到双方实体")
    return cut


def draw(row, left, right, dest):
    axis, value = row["plane"]
    a, b = (section(group, axis, value) for group in (left, right))
    common = a ^ b
    x, y, u, v = (a + b).bounds()
    if "window_mm" in row:
        x0, y0, x1, y1 = row["window_mm"]
        require(x0 <= x and y0 <= y and x1 >= u and y1 >= v, "固定取景范围没有覆盖完整剖面")
        x, y, u, v = x0, y0, x1, y1
    scale = min(932 / (u - x), 490 / (v - y))

    def path(shape, fill):
        d = []
        for poly in shape.to_polygons():
            coords = " ".join(f"{500+(i-(x+u)/2)*scale:.4f},{330-(j-(y+v)/2)*scale:.4f}" for i, j in poly)
            d.append("M" + coords + "Z")
        return (f'<path d="{" ".join(d)}" fill="{fill}" fill-rule="evenodd" '
                f'stroke="{fill}" stroke-width=".45"/>') if d else ""

    title = escape(f'{row["id"]}   /   {axis} = {value:g} mm')
    area = common.area()
    legend = escape(f'交叠 {area:,.5f} mm²   ·   窗口 {u-x:g} × {v-y:g} mm   ·   红色为交叠')
    def label(key, x, color):
        caption = f'{key.upper()} · {row[key]}'
        size = min(19, 460 / max(1, sum(0.67 if c.isascii() else 1 for c in caption)))
        return f'<text x="{x}" y="66" font-size="{size:.2f}" fill="{color}">{escape(caption)}</text>'

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 640" width="1000" height="640">',
           '<rect width="1000" height="640" fill="#121b1e"/>',
           '<g font-family="sans-serif" font-size="19">',
           f'<text x="34" y="36" fill="#eff3e9">{title}</text>',
           label("a", 34, "#8bbbcf"), label("b", 508, "#efc174"),
           path(a, "#8bbbcf"), path(b, "#efc174"), path(common, "#ff5544"),
           f'<text x="34" y="615" fill="#ff8a7e">{legend}</text></g></svg>']
    dest.write_text("\n".join(svg), encoding="utf-8")
    return area


def run(root, spec, output, blender):
    root = root.resolve(strict=True)
    plan_path = inside(root, spec)
    plan, keys = plan_data(root, plan_path)
    src = inside(root, plan["source"])
    dest = (root / output).resolve()
    require(not Path(output).is_absolute() and dest.is_relative_to(root), "输出必须在项目内")
    require(not dest.exists() and not (root / output).is_symlink(), "输出目录必须是新目录")
    source_hash, plan_hash = digest(src), digest(plan_path)
    parts = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        data = capture(root, plan, keys, blender, folder)
        require(digest(src) == source_hash and digest(plan_path) == plan_hash, "采集中源文件发生变化")
        for i, key in enumerate(keys):
            info = data["objects"][key]
            try:
                with np.load(folder / f"{i}.npz", allow_pickle=False) as arrays:
                    pieces = shells(arrays["points"], arrays["triangles"])
                info["shells"] = len(pieces)
                if info["self_hits"]:
                    continue
                parts[key] = pieces
            except GEOMETRY_ERRORS as exc:
                info.update(shells=0, issues=[str(exc)])
    dest.mkdir(parents=True)
    results = {}
    for i, row in enumerate(plan["interfaces"], 1):
        m = results[row["id"]] = {k: row[k] for k in ("module", "a", "b", "plane")}
        m["status"] = "unknown"
        if row["a"] not in parts or row["b"] not in parts:
            m["reason"] = "对象未通过实体或自交检查"
            continue
        try:
            a, b = parts[row["a"]], parts[row["b"]]
            m.update(compare(row, a, b))
            svg = dest / f"section-{i:03d}.svg"
            m.update(section_mm2=draw(row, a, b, svg), section=svg.relative_to(root).as_posix(),
                     section_sha256=digest(svg), status="measured")
        except GEOMETRY_ERRORS as exc:
            m["reason"] = str(exc)
    support = None
    if "support" in plan:
        try:
            require(len(parts) == len(keys), "缺少有效闭合体")
            support = connected(parts, plan["support"])
        except GEOMETRY_ERRORS as exc:
            support = dict(status="unknown", reason=str(exc))
    try:
        issues = assess(plan, data["objects"], results, support)
    except ValueError as exc:
        issues = [str(exc)]
    report = dict(data, schema=SCHEMA, version=plan["version"], plan=spec, plan_sha256=plan_hash,
                  source=plan["source"], source_sha256=source_hash, support=support,
                  results=results, issues=issues, ok=not issues)
    (dest / "assembly.json").write_text(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False)
                                        + "\n", encoding="utf-8")
    print(json.dumps(dict(ok=not issues, report=str(dest / "assembly.json"), issues=issues), ensure_ascii=False))
    return 1 if issues else 0


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--plan", required=True)
    cli.add_argument("--out", required=True)
    cli.add_argument("--blender", default="blender")
    args = cli.parse_args()
    try:
        sys.exit(run(args.root, args.plan, args.out, args.blender))
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError, OverflowError) as exc:
        cli.error(str(exc))
