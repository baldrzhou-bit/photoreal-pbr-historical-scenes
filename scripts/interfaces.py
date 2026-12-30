"""Assembly plan and evidence contract. No Blender or third-party imports."""
import hashlib
import math
from pathlib import Path

from lookdev_check import load

SCHEMA = "assembly/1"
FIELDS = ("id", "版本", "模块", "对象A", "对象B", "依据", "机位", "装配报告",
          "视觉证据", "视觉SHA256", "视觉结论", "说明")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inside(root, name):
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        raise ValueError(f"需要项目内相对路径 {name!r}")
    p = (root / name).resolve(strict=True)
    if not p.is_relative_to(root) or not p.is_file() or not p.stat().st_size:
        raise ValueError(f"证据缺失、为空或越界 {name}")
    return p


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def name(s):
    return isinstance(s, str) and bool(s.strip()) and s == s.strip()


def plan_data(root, path):
    p = load(path)
    require(not set(p) - {"source", "version", "frame", "interfaces", "support", "mm_per_unit"},
            "计划有未识别字段")
    require(name(p.get("version")) and type(p.get("frame")) is int, "缺少版本或整数帧号")
    require(inside(root, p.get("source")).suffix.lower() == ".blend", "计划需引用保存的 .blend")
    if "mm_per_unit" in p:
        require(number(p["mm_per_unit"]) and p["mm_per_unit"] > 0, "mm_per_unit 必须为正")
    codes, objects = set(), set()
    rows = p.get("interfaces")
    require(isinstance(rows, list) and rows, "未声明接口")
    for row in rows:
        required = {"id", "module", "a", "b", "plane", "max_overlap_mm3"}
        require(isinstance(row, dict) and required <= row.keys()
                and not row.keys() - required - {"fit_reason", "gap_mm", "window_mm"}, "接口字段错误")
        key = row["id"]
        require(all(name(row[k]) for k in ("id", "module", "a", "b"))
                and key not in codes and key != "-" and "|" not in key
                and row["a"] != row["b"], f"接口标识或对象错误 {key}")
        plane = row["plane"]
        require(isinstance(plane, list) and len(plane) == 2 and plane[0] in ("X", "Y", "Z")
                and number(plane[1]), f"{key} 切面应为 [轴, 毫米]")
        if "window_mm" in row:
            box = row["window_mm"]
            require(isinstance(box, list) and len(box) == 4 and all(map(number, box))
                    and box[2] > box[0] and box[3] > box[1], f"{key} 剖面范围无效")
        limit = row["max_overlap_mm3"]
        require(number(limit) and limit >= 0, f"{key} 交叠上限无效")
        if limit:
            require(name(row.get("fit_reason")), f"{key} 非零套合量需要依据")
        if "gap_mm" in row:
            gap = row["gap_mm"]
            require(isinstance(gap, list) and len(gap) == 2 and all(map(number, gap))
                    and 0 <= gap[0] <= gap[1], f"{key} 间隙区间无效")
        codes.add(key)
        objects.update([row["a"], row["b"]])
    if "support" in p:
        sup = p["support"]
        require(isinstance(sup, dict) and set(sup) == {"anchors", "gap_mm"}
                and number(sup["gap_mm"]) and sup["gap_mm"] >= 0, "支承设置无效")
        anchors = sup["anchors"]
        require(isinstance(anchors, list) and all(map(name, anchors)) and anchors
                and set(anchors) < objects, "支承根件必须是已声明对象的非空真子集")
    return p, sorted(objects)


def assess(plan, objects, metrics, support):
    """Recompute the decision from the recorded measurements, never from a pass flag."""
    reasons = []
    expected = {k for r in plan["interfaces"] for k in (r["a"], r["b"])}
    require(isinstance(objects, dict) and set(objects) == expected, "网格覆盖与计划不符")
    for key, obj in objects.items():
        require(isinstance(obj, dict) and all(type(obj.get(k)) is int and obj[k] >= 0
                for k in ("triangles", "shells")) and type(obj.get("self_hits")) is int
                and obj["self_hits"] >= 0 and isinstance(obj.get("issues"), list),
                f"{key} 检测数据不完整")
        if not obj["shells"] or not obj["triangles"] or obj["issues"] or obj["self_hits"]:
            reasons.append(f"{key} 开放、方向异常、退化或存在自交候选")
    require(isinstance(metrics, dict) and set(metrics) == {r["id"] for r in plan["interfaces"]},
            "实测接口与计划不符")
    for r in plan["interfaces"]:
        key = r["id"]
        m = metrics[key]
        require(isinstance(m, dict) and all(m.get(k) == r[k] for k in ("a", "b", "plane", "module")),
                f"{key} 测点不符")
        if m.get("status") != "measured":
            reasons.append(f"{key} 未判定")
            continue
        volume = m.get("overlap_mm3")
        require(type(m.get("candidates")) is int and m["candidates"] >= 0
                and number(m.get("largest_pair_mm3")) and number(volume)
                and 0 <= m["largest_pair_mm3"] <= volume and (volume == 0 or m["candidates"] > 0),
                f"{key} 交集统计无效")
        area = m.get("section_mm2")
        require(number(volume) and volume >= 0 and number(area) and area >= 0, f"{key} 缺少有效交叠测量")
        if volume > r["max_overlap_mm3"]:
            reasons.append(f"{key} 交叠超过上限")
        if "gap_mm" in r:
            gap = m.get("gap_mm")
            lo, hi = r["gap_mm"]
            if not number(gap) or not lo <= gap <= hi:
                reasons.append(f"{key} 间隙越界或未判定")
    if "support" in plan:
        require(isinstance(support, dict) and isinstance(support.get("unanchored"), list)
                and support.get("tested_shells") == sum(t["shells"] for t in objects.values()),
                "支承覆盖不符")
        if support["unanchored"] or support.get("status") != "measured":
            reasons.append("存在孤立壳或支承未判定")
    return reasons


def verify_report(root, path, version):
    report = load(path)
    require(report.get("schema") == SCHEMA and report.get("version") == version, "报告类型或版本不符")
    spec = inside(root, report.get("plan"))
    plan, _ = plan_data(root, spec)
    require(plan["version"] == version and digest(spec) == report.get("plan_sha256"), "计划已变更")
    require(plan["source"] == report.get("source") and report.get("frame") == plan["frame"]
            and digest(inside(root, plan["source"])) == report.get("source_sha256"), "源件或姿态已变更")
    units = report.get("mm_per_unit")
    require(number(units) and units > 0 and plan.get("mm_per_unit", units) == units, "比例不符")
    reasons = assess(plan, report.get("objects"), report.get("results"), report.get("support"))
    require(not reasons, " / ".join(reasons))
    require(report.get("ok") is True and report.get("issues") == [], "报告仍有未解决项")
    for key, m in report["results"].items():
        svg = inside(root, m.get("section"))
        require(svg.suffix.lower() == ".svg" and digest(svg) == m.get("section_sha256"),
                f"{key} 剖面缺失或与本次测量不符")
    return report


def image_header(path):
    signatures = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".exr": b"v/1\x01",
                  ".png": b"\x89PNG\r\n\x1a\n"}
    with path.open("rb") as stream:
        header = stream.read(16)
    ext = path.suffix.lower()
    if ext == ".webp":
        return header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    return ext in signatures and header.startswith(signatures[ext])


def review(root, version, selected, modules, read_table):
    """Only check explicitly selected modules. A shared measurement batch passes as a unit."""
    todo = {}
    for module in sorted(selected):
        keys = [s.strip() for s in modules[module].get("关键接口", "").split("|")]
        if keys == ["-"]:
            continue
        for key in keys:
            require(key and key != "-" and key not in todo, f"{module} 关键接口缺失或重复 {key!r}")
            todo[key] = module
    require(todo, "没有可核对的关键接口，请在 Modules.csv 列出接口 ID")
    cameras = [r["id"] for r in read_table(root / "Cameras.csv", ["id"])]
    require(all(cameras) and len(cameras) == len(set(cameras)), "机位缺失或重复")
    rows = {}
    for row in read_table(root / "Interfaces.csv", FIELDS):
        if row["版本"] != version:
            continue
        key = row["id"]
        require(row["模块"] in modules and key not in rows and key, f"接口未登记或重复 {key}")
        if row["模块"] in selected:
            require(key in todo and todo[key] == row["模块"], f"接口归属或计划不符 {key}")
        rows[key] = row
    records, measurements, visual = {}, {}, {}
    reports = {}
    for key, module in todo.items():
        r = rows.get(key)
        if not r or r["模块"] != module or not all(r[k] for k in FIELDS):
            records[key] = "缺少完整的接口记录"
            continue
        try:
            inside(root, r["依据"])
            path = inside(root, r["装配报告"])
            if path not in reports:
                try:
                    reports[path] = verify_report(root, path, version)
                except (OSError, ValueError, RuntimeError, OverflowError) as exc:
                    reports[path] = str(exc)
            report = reports[path]
            if isinstance(report, str):
                raise ValueError(report)
            master = modules[module].get("路径", "")
            if master.lower().endswith(".blend"):
                require(inside(root, master).samefile(inside(root, report["source"])), "报告引用了其他母版")
            m = report["results"].get(key)
            require(m and (m["module"], m["a"], m["b"]) == (module, r["对象A"], r["对象B"]),
                    "接口 ID、对象或模块不符")
        except (OSError, ValueError, RuntimeError, OverflowError) as exc:
            measurements[key] = str(exc)
        try:
            view = inside(root, r["视觉证据"])
            require(r["机位"] in cameras and r["机位"] in {
                k.strip() for k in modules[module].get("验收机位", "").split("|")}, "机位不在计划中")
            require(r["视觉结论"] == "通过" and image_header(view) and digest(view) == r["视觉SHA256"],
                    "视觉未通过、图像缺失或已变更")
        except (OSError, ValueError, RuntimeError) as exc:
            visual[key] = str(exc)
    return dict(ok=not (records or measurements or visual), planned=len(todo),
                records_ok=not records, measured_ok=not (records or measurements),
                visual_recorded=not (records or visual), user_approval="不推断",
                issues=dict(records=records, measurements=measurements, visual=visual))
