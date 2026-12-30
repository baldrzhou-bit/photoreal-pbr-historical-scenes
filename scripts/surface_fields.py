"""Generate periodic material control fields or pack linear RGBA data. Python 3.9+, NumPy and OpenCV."""
import argparse
import json
from pathlib import Path

import cv2 as cv
import numpy as np


def process(size, seed):
    rng = np.random.default_rng(seed)

    def band(w, h):
        grid = rng.standard_normal((h, w), dtype=np.float32)
        # Pad in grid space to maintain a periodic interpolation stencil.
        grid = np.pad(grid, ((2, 2), (2, 2)), mode="wrap")
        y, x = 2 * size // h, 2 * size // w
        v = cv.resize(grid, ((w + 4) * size // w, (h + 4) * size // h),
                      interpolation=cv.INTER_CUBIC)[y:y + size, x:x + size].copy()
        return (v - v.mean()) / max(float(v.std()), 1e-4)

    def byte(z):
        return np.rint(np.clip(128. + z * 46., 2., 254.)).astype("uint8")

    large = byte(.86 * band(16, 16) + .46 * band(64, 64) + .20 * band(128, 128))
    fine = byte(.73 * band(32, 32) + .59 * band(128, 128) + .34 * band(512, 512))
    brush = byte(.71 * band(8, 512) + .54 * band(16, 256) + .31 * band(64, 1024))
    pits = byte(.38 * band(128, 128) + .64 * band(512, 512) + .60 * band(1024, 1024))
    # OpenCV expects BGRA when writing files.
    return cv.merge([brush, fine, large, pits])


def pack(path, limit):
    with path.open("rb") as stream:
        header = stream.read(26)
    if (header[:8] != bytes.fromhex("89504e470d0a1a0a")
            or header[12:16] != b"IHDR" or header[24:] != bytes([8, 6])):
        raise ValueError("Need an unmodified 8-bit RGBA PNG with four separate masks")
    im = cv.imread(str(path), cv.IMREAD_UNCHANGED)
    if im is None or im.dtype != np.uint8 or im.ndim != 3 or im.shape[2] != 4:
        raise ValueError("Cannot decode RGBA data")
    height, width = im.shape[:2]
    if limit and max(height, width) > limit:
        factor = limit / max(height, width)
        dims = (max(1, round(width * factor)), max(1, round(height * factor)))
        im = cv.resize(im, dims, interpolation=cv.INTER_AREA)
    # Keep even alpha-zero pixels data-bearing. The shader must undo the bias.
    im[:, :, 3] = cv.addWeighted(im[:, :, 3], 254 / 255, im[:, :, 3], 0, 1)
    return im


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="mode", required=True)
    field = commands.add_parser("process", help="Generate a tileable RGBA control field")
    field.add_argument("out", type=Path)
    field.add_argument("--size", type=int, choices=(1024, 2048, 4096), default=2048)
    field.add_argument("--seed", type=int, default=42061)
    mask = commands.add_parser("mask", help="Pack edge, wear, mud and soot data once")
    mask.add_argument("source", type=Path)
    mask.add_argument("out", type=Path)
    mask.add_argument("--max-edge", type=int, help="Shrink only. Defaults to native dimensions.")
    args = cli.parse_args()
    cv.setNumThreads(1)
    try:
        if args.out.exists() or args.out.is_symlink() or args.out.suffix.lower() != ".png":
            raise ValueError("Select a new .png output path")
        if args.mode == "mask":
            if args.max_edge is not None and args.max_edge < 1:
                raise ValueError("--max-edge must be positive")
            data = pack(args.source, args.max_edge)
            channels = ["edge", "wear", "mud", "soot_biased"]
        else:
            data = process(args.size, args.seed)
            channels = ["broad", "spray", "brush", "pits"]
        ok, packed = cv.imencode(".png", data, [cv.IMWRITE_PNG_COMPRESSION, 2])
        if not ok:
            raise ValueError("Could not encode output")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("xb") as stream:
            stream.write(packed)
        if not np.array_equal(cv.imread(str(args.out), cv.IMREAD_UNCHANGED), data):
            raise ValueError("File did not pass pixel readback")
        means = cv.mean(data)
        result = dict(mode=args.mode, output=str(args.out), width=data.shape[1], height=data.shape[0],
                      rgba=channels, sRGB=False, meanRGBA=[means[i] / 255 for i in (2, 1, 0, 3)],
                      verified=True)
        if args.mode == "process":
            result["seed"] = args.seed
        else:
            result["alpha_decode"] = "clamp((255*A-1)/254,0,1)"
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, cv.error, ValueError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
