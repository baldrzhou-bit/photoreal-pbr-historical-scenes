"""Compare registered SDR views. No resampling to align, no grading or automatic pass."""
import argparse
import json
from pathlib import Path
import sys

import cv2 as cv
import numpy as np
from PIL import Image

from interfaces import digest, inside, name, number, require
from lookdev_check import load

ROLES = ("base", "candidate", "reference")
FIELDS = ("Y", "L", "a", "b", "C", "BR")
BINS = {
    "tone": (0, 12, 24, 40, 56, 72, 96, 118, 140, 170, 195, 225, 256),
    "neutral": (12, 40, 72, 100, 130, 160, 190, 225, 246),
    "chroma": (0, 3, 6, 9, 12, 15, 18, 21, 24, 30, 38, 50, 160),
    "vivid": (20, 160),
}


def png(path, mask=False):
    with path.open("rb") as stream:
        header = stream.read(26)
    with Image.open(path) as im:
        require(im.format == "PNG" and header[24] == 8 and im.n_frames == 1
                and "transparency" not in im.info, f"需要单帧 8 位不透明 PNG {path}")
        if mask:
            require(im.mode == "L", f"遮罩需为灰度 {path}")
            a = np.asarray(im)
            require(((a == 0) | (a == 255)).all(), f"遮罩只允许 0 和 255 {path}")
            return a == 255
        require(im.mode in ("RGB", "RGBA") and not im.info.get("icc_profile")
                and abs(im.info.get("gamma", 0.45455) - 0.45455) < 0.001,
                f"请先统一为 sRGB8 并移除自定义色彩配置 {path}")
        if im.mode == "RGBA":
            require(im.getchannel("A").getextrema() == (255, 255), f"图像含透明像素 {path}")
        return np.asarray(im.convert("RGB"))


def planes(rgb):
    """RGB codes -> [Y', L*, a*, b*, C*ab, B-R]. Convert before subtracting."""
    x = rgb.astype(np.float32)
    r, g, b = np.moveaxis(x, -1, 0)
    y = g + .2126 * (r - g) + .0722 * (b - g)
    lab = cv.cvtColor(x / 255, cv.COLOR_RGB2LAB)
    light, a_star, b_star = np.moveaxis(lab, -1, 0)
    return np.stack((y, light, a_star, b_star, np.hypot(a_star, b_star), b - r), axis=-1)


def distance(a, b):
    d = a[..., 1:4] - b[..., 1:4]
    return dict(de76=float(np.linalg.norm(d, axis=-1).mean()),
                absL=float(np.abs(d[..., 0]).mean()),
                ab=float(np.linalg.norm(d[..., 1:], axis=-1).mean()))


def compare(data):
    result = {key: distance(data[key], data["reference"]) for key in ROLES[:2]}
    result["change"] = distance(data["candidate"], data["base"])
    if "repeat" in data:
        result["noise"] = distance(data["repeat"], data["base"])
    return result


def stats(values):
    x = values.reshape(-1, len(FIELDS))
    result = dict(zip(FIELDS, x.mean(axis=0, dtype=np.float64).tolist()))
    lo, hi = np.percentile(x[:, 1], (10, 90))
    result.update(span=float(hi - lo), stdY=float(x[:, 0].std()))
    return result


def region(spec, images, read):
    rect = spec.get("rect")
    require(not spec.keys() - {"id", "rect", "mask", "top_percent", "purpose"}
            and isinstance(rect, list) and len(rect) == 4 and all(type(i) is int for i in rect)
            and spec.get("purpose") in ("target", "protect"), f"区域字段错误 {spec}")
    x, y, r, b = rect
    h, w = images["base"].shape[:2]
    require(0 <= x < r <= w and 0 <= y < b <= h, f"区域越界 {rect}")
    crops = {key: img[y:b, x:r] for key, img in images.items()}
    keep = np.ones((b-y, r-x), dtype=bool)
    if "mask" in spec:
        keep = read(spec["mask"], mask=True)
        require(keep.shape == (b-y, r-x) and keep.any(), f"遮罩大小不符或为空 {rect}")
    if "top_percent" in spec:
        p = spec["top_percent"]
        require(number(p) and 0 < p <= 100, "top_percent 应在 (0,100] 内")
        y0 = planes(crops["base"])[..., 0]
        keep = keep & (y0 >= np.percentile(y0[keep], 100-p))
    data = {key: planes(crop)[keep] for key, crop in crops.items()}
    readings = {key: stats(v) for key, v in data.items()}
    for key, img in crops.items():
        values = img[keep]
        readings[key]["any0"] = float((values == 0).any(axis=1).mean())
        readings[key]["any255"] = float((values == 255).any(axis=1).mean())
    return dict(selection=spec, pixels=int(keep.sum()), readings=readings, distance=compare(data))


def add_bins(acc, data):
    # Only the original determines membership. Pool counts and sums, not full images.
    y, c = data["base"][..., 0], data["base"][..., 4]
    for label, edges in BINS.items():
        key = y if label in ("tone", "neutral") else c
        for lo, hi in zip(edges, edges[1:]):
            keep = (key >= lo) & (key < hi)
            if label == "neutral":
                keep &= c < 5
            n = int(keep.sum())
            if not n:
                continue
            row = acc.setdefault((label, lo, hi), [0, np.zeros((3, len(FIELDS)))])
            row[0] += n
            for j, role in enumerate(ROLES):
                row[1][j] += data[role][keep].sum(axis=0, dtype=np.float64)


def summary(rows, bins):
    result = dict(views=len(rows), closer=0, worse=[], equal=[], review=[],
                  regions=sum(len(row["regions"]) for row in rows), curves={})
    for row in rows:
        d = row["distance"]
        diff = d["candidate"]["de76"] - d["base"]["de76"]
        if diff < 0:
            result["closer"] += 1
        else:
            result["worse" if diff > 0 else "equal"].append(row["id"])
        for reg in row["regions"]:
            spec, vals = reg["selection"], reg["readings"]
            delta = reg["distance"]["candidate"]["de76"] - reg["distance"]["base"]["de76"]
            # List crossings even if total error fell. A crossing can be harmless.
            crossed = [k for k in ("L", "C", "BR", "span")
                       if (vals["base"][k] - vals["reference"][k])
                       * (vals["candidate"][k] - vals["reference"][k]) < 0]
            if delta > 0 or crossed or spec["purpose"] == "protect":
                result["review"].append(dict(view=row["id"], region=spec["id"],
                                             purpose=spec["purpose"], delta_de76=delta,
                                             crossed=crossed))
    for role in ROLES[:2]:
        result[role] = {k: float(np.mean([v["distance"][role][k] for v in rows]))
                        for k in ("de76", "absL", "ab")}
    result["mean_readings"] = {
        role: {k: float(np.mean([v["readings"][role][k] for v in rows]))
               for k in ("stdY", "C", "BR", "span")} for role in ROLES}
    result["largest_remaining_error"] = max(
        rows, key=lambda v: v["distance"]["candidate"]["de76"])["id"]
    for (label, lo, hi), (n, sums) in sorted(bins.items()):
        means = {k: dict(zip(FIELDS, v.tolist())) for k, v in zip(ROLES, sums/n)}
        result["curves"].setdefault(label, []).append(dict(lo=lo, hi=hi, blocks=n, means=means))
    return result


def identified(items):
    seen = set()
    require(isinstance(items, list), "需要列表")
    for item in items:
        require(isinstance(item, dict) and name(item.get("id")) and item["id"] not in seen,
                "缺少有效 id 或 id 重复")
        seen.add(item["id"])
        yield item


def measure(root, manifest, block=10):
    root = root.resolve(strict=True)
    manifest_path = inside(root, manifest)
    spec = load(manifest_path)
    require(set(spec) == {"encoding", "aligned", "samples"} and spec["encoding"] == "sRGB8"
            and spec["aligned"] is True and spec["samples"], "请先确认视图配准、sRGB8 编码和样本")
    require(type(block) is int and block > 0, "block 必须为正整数")
    hashes = {manifest: digest(manifest_path)}

    def read(file, mask=False):
        path = inside(root, file)
        hashes[file] = digest(path)
        return png(path, mask)

    rows, bins, groups = [], {}, {}
    size = None
    for v in identified(spec["samples"]):
        required = {"id", "group", "split", *ROLES}
        require(required <= v.keys() and not v.keys() - required - {"repeat", "regions"}
                and name(v["group"]) and v["split"] in ("tune", "holdout"), f"机位字段错误 {v['id']}")
        split = v["split"]
        require(groups.setdefault(v["group"], split) == split, "同一组不得跨调参与保留集")
        imgs = {k: read(v[k]) for k in (*ROLES, "repeat") if k in v}
        size = size or imgs["base"].shape
        require(all(x.shape == size for x in imgs.values()), f"尺寸不一致 {v['id']}")
        h, w = size[:2]
        require(w % block == h % block == 0, "block 必须整除宽与高")
        data = {k: planes(cv.resize(img, (w//block, h//block), interpolation=cv.INTER_AREA))
                for k, img in imgs.items()}
        for label in ("all", split):
            add_bins(bins.setdefault(label, {}), data)
        regions = [region(s, imgs, read) for s in identified(v.get("regions", []))]
        rows.append(dict(id=v["id"], group=v["group"], split=split, regions=regions,
                         readings={k: stats(x) for k, x in data.items()}, distance=compare(data)))
    summaries = {label: summary([r for r in rows if label in ("all", r["split"])], series)
                 for label, series in bins.items()}
    return dict(encoding=spec["encoding"], block=block, size=[w, h], sha256=hashes,
                summary=summaries, samples=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("manifest", help="JSON path relative to root")
    parser.add_argument("--block", type=int, default=10, help="square grid cell in pixels")
    args = parser.parse_args()
    try:
        report = measure(args.root, args.manifest, args.block)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, cv.error, Image.DecompressionBombError) as e:
        parser.error(str(e))
