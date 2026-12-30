"""Measure local material AO in aligned 8-bit UE captures, without editing them."""
import argparse
import json
from pathlib import Path

from interfaces import digest, inside, require
from scene import read_table

try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    raise SystemExit(f"此工具需要 NumPy 和 Pillow ({exc})") from None

STATE = ("camera", "pose", "exposure", "light", "quality", "aa", "order", "warmup", "frame", "instances")
REQUIRED = {"normal", "white", "ao", "ao_white"}
OPTIONAL = {"repeat", "base", "base_white"}


def measure(root, table, rect, white_min=249, cavity_min=32, open_max=3):
    require(0 <= open_max < cavity_min <= white_min <= 255, "选区阈值无效")
    root = root.resolve(strict=True)
    paths, state = {}, None
    for r in read_table(inside(root, table), ("role", "image", *STATE)):
        key = r["role"]
        require(key in REQUIRED | OPTIONAL and key not in paths, f"图像角色重复或未知 {key}")
        current = {k: r[k] for k in STATE}
        require(all(current.values()), f"{key} 拍摄条件为空")
        for k in ("warmup", "frame"):
            require(current[k].isascii() and current[k].isdigit(), f"{key} 帧值错误")
        if state is None:
            state = current
        mismatch = [k for k in STATE if current[k] != state[k]]
        require(not mismatch, f"{key} 拍摄条件不匹配 {mismatch}")
        path = inside(root, r["image"])
        require(not any(path.samefile(p) for p in paths.values()), "各次采集需使用独立文件")
        paths[key] = path
    require(REQUIRED <= paths.keys(), f"缺少 {sorted(REQUIRED - paths.keys())}")
    require(("base" in paths) == ("base_white" in paths), "基色必须成对提供")
    size, hashes = None, {}
    x0, y0, x1, y1 = rect

    def read(key, rgb=False):
        nonlocal size
        p = paths[key]
        with p.open("rb") as f:
            header = f.read(26)
        require(len(header) == 26 and header[24] == 8 and header[25] in (0, 2, 6),
                f"{key} 仅支持 8 位灰度、RGB 或 RGBA PNG")
        with Image.open(p) as im:
            if size is None:
                size = im.size
            require(im.format == "PNG" and im.size == size and 0 <= x0 < x1 <= size[0]
                    and 0 <= y0 < y1 <= size[1], f"{key} 尺寸、格式或矩形不匹配")
            v = np.asarray(im.crop(rect).convert("RGB"), dtype=np.float32)
        hashes[key] = digest(p)
        if rgb:
            return v
        g = v[:, :, 1]
        return g + .2126 * (v[:, :, 0] - g) + .0722 * (v[:, :, 2] - g)

    ao, w = read("ao"), read("ao_white")
    masks = {"cavity": (w >= white_min) & (w - ao >= cavity_min),
             "open": (w >= white_min) & (np.abs(w - ao) <= open_max)}
    normal = read("normal")
    delta = read("white") - normal
    noise = read("repeat") - normal if "repeat" in paths else None
    results = {}
    for key, active in masks.items():
        require(active.any(), f"{key} 无有效像素，请检查输入通道、目标区域和阈值")
        change = delta[active]
        item = dict(pixels=int(active.sum()), mean_delta=float(change.mean()),
                    mean_absolute=float(np.abs(change).mean()),
                    p95_absolute=float(np.percentile(np.abs(change), 95)))
        if noise is not None:
            item["repeat_mae"] = float(np.abs(noise[active]).mean())
            item["above_repeat"] = abs(item["mean_delta"]) > item["repeat_mae"]
        results[key] = item
    if "base" in paths:
        db = np.abs(read("base_white", True) - read("base", True))
        results["base_rgb"] = dict(mean_absolute=float(db.mean()), maximum=float(db.max()),
                                   changed_pixels=int((db != 0).any(axis=2).sum()))
    return dict(schema="ao/1", matched_metadata=state, size=size, rect_xyxy=rect,
                thresholds=dict(white_min=white_min, cavity_min=cavity_min, open_max=open_max),
                units="8-bit display codes, white minus normal; alpha ignored",
                measurements=results, sha256=hashes)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("table", help="project-relative CSV for one camera")
    cli.add_argument("--rect", type=int, nargs=4, required=True, metavar=("X0", "Y0", "X1", "Y1"))
    cli.add_argument("--white-min", type=int, default=249)
    cli.add_argument("--cavity-min", type=int, default=32)
    cli.add_argument("--open-max", type=int, default=3)
    args = cli.parse_args()
    try:
        data = measure(args.root, args.table, args.rect, args.white_min, args.cavity_min, args.open_max)
    except (ValueError, RuntimeError, OverflowError, OSError) as exc:
        cli.error(str(exc))
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
