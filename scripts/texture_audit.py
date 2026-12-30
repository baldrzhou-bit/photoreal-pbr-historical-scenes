"""Inspect matching 8-bit RGB(A) Base Color, tangent normal and ORM maps using Pillow."""
import argparse
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops


def stats(hist):
    n = sum(hist)
    def quantile(p):
        acc = 0
        for i, count in enumerate(hist):
            acc += count
            if acc >= p * n and acc:
                return i
    return dict(min=quantile(0), p05=quantile(.05), median=quantile(.5),
                p95=quantile(.95), max=quantile(1), constant=max(hist) == n)


def check(im, path, size, allowed):
    if im.mode not in allowed or getattr(im, "n_frames", 1) != 1:
        raise ValueError(f"{path}: expected single 8-bit {allowed}, got {im.mode}")
    # Pillow may expose high-bit-depth RGB as RGB8. Reject such PNGs before comparison.
    if im.format == "PNG":
        with path.open("rb") as src:
            if src.read(25)[24:] != bytes([8]):
                raise ValueError(f"{path}: expected 8-bit PNG")
    if im.format == "TIFF" and any(b != 8 for b in im.tag_v2.get(258, ())):
        raise ValueError(f"{path}: expected 8-bit TIFF")
    if size and im.size != size:
        raise ValueError(f"{path}: expected {size}, got {im.size}")


def audit(args):
    size = None
    result = {"maps": {}, "channel_mismatches": {}}
    for key in ("bc", "normal", "orm"):
        path = getattr(args, key)
        with Image.open(path) as im:
            check(im, path, size, ("RGB", "RGBA"))
            size = im.size
            hist = im.histogram()
            channels = {name: stats(hist[i*256:(i+1)*256]) for i, name in enumerate(im.getbands())}
            record = {"file": str(path), "channels": channels}
            result["maps"][key] = record
            if key == "normal":
                count = size[0] * size[1]
                energy = [sum(n * (i / 127.5 - 1) ** 2 for i, n in enumerate(hist[j:j+256])) / count
                          for j in (0, 256, 512)]
                record["xy_rms"] = sum(energy[:2]) ** .5
                record["length_rms"] = sum(energy) ** .5
                record["negative_z_pixels"] = sum(hist[512:640])
            if key == "orm":
                for i, name in enumerate(("ao", "roughness", "metallic")):
                    ref = getattr(args, name)
                    if not ref:
                        continue
                    with Image.open(ref) as gray:
                        check(gray, ref, size, ("L",))
                        with im.getchannel(i) as packed, ImageChops.difference(packed, gray) as delta:
                            result["channel_mismatches"][name] = sum(delta.histogram()[1:])
    result.update(size=size, ok=not any(result["channel_mismatches"].values()))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("bc", "normal", "orm", "ao", "roughness", "metallic"):
        cli.add_argument("--" + key, type=Path, required=key in ("bc", "normal", "orm"))
    try:
        result = audit(cli.parse_args())
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result["ok"])


if __name__ == "__main__":
    sys.exit(main())
