"""Compare named saved settings and optional runtime readings. Python 3.9+, no UE writes."""
import argparse
import json
import math
from pathlib import Path
import sys


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate JSON key: {k}")
        out[k] = v
    return out


def finite(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"not finite: {raw}")
    return value


def load(path):
    with path.open(encoding="utf-8-sig") as f:
        obj = json.load(f, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    if not isinstance(obj, dict) or not obj:
        raise ValueError(f"{path}: expected non-empty JSON object")
    return obj


def readings(obj):
    """Support a named object or a single snapshot of space-separated key=value pairs."""
    raw = obj.get("runtime", obj)
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, list) or not all(isinstance(s, str) for s in raw):
        raise ValueError("runtime: expected an object or a list of key=value strings")
    pairs = []
    for line in raw:
        for token in line.split():
            key, sep, value = token.partition("=")
            if not sep or not key or not value:
                raise ValueError(f"invalid runtime token: {token}")
            try:
                float(value)
            except ValueError:
                pairs.append((key, value))
            else:
                pairs.append((key, finite(value)))
    return unique(pairs)


def audit(args):
    spec = load(args.spec)
    if set(spec) - {"saved", "runtime"}:
        raise ValueError("expect top-level saved and/or runtime only")
    if "saved" not in spec and "runtime" not in spec:
        raise ValueError("empty specification")
    if args.saved and "saved" not in spec or args.runtime and "runtime" not in spec:
        raise ValueError("input has no corresponding section in specification")
    if not math.isfinite(args.atol) or args.atol < 0:
        raise ValueError("absolute tolerance must be finite and non-negative")
    checked, issues = {}, []

    def issue(path, message):
        issues.append({"path": path, "problem": message})

    def compare(want, got, path, section):
        if isinstance(want, dict):
            if not isinstance(got, dict):
                issue(path, "expected an object")
                return
            for k, v in want.items():
                if k not in got:
                    issue(path + "/" + k, "missing")
                else:
                    compare(v, got[k], path + "/" + k, section)
            if not want and got:
                issue(path, "expected an empty object")
            return
        if isinstance(want, list):
            if not isinstance(got, list) or len(want) != len(got):
                issue(path, f"expected array of length {len(want)}")
                return
            for i, (v, seen) in enumerate(zip(want, got)):
                compare(v, seen, path + "/" + str(i), section)
            return
        checked[section] += 1
        if type(want) in (float, int) and type(got) in (float, int):
            equal = abs(want - got) <= args.atol
        else:
            equal = type(want) is type(got) and want == got
        if not equal:
            issue(path, f"expected {want!r}, got {got!r}")

    for section, expected in spec.items():
        if not isinstance(expected, dict) or not expected:
            raise ValueError(f"{section}: specify at least one expected field")
        path = getattr(args, section)
        if path is None:
            raise ValueError(f"specification requires --{section}")
        if path.samefile(args.spec):
            raise ValueError("use an independent readback as input")
        raw = load(path)
        if raw.get("issues") not in (None, []):
            issue(section + "/issues", "source reports unresolved issues")
        checked[section] = 0
        actual = readings(raw) if section == "runtime" else raw
        compare(expected, actual, section, section)
        if not checked[section] and not any(q["path"].startswith(section) for q in issues):
            raise ValueError(f"{section}: no scalar fields to verify")
    return dict(ok=not issues, compared=checked, atol=args.atol, issues=issues)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spec", type=Path)
    cli.add_argument("--saved", type=Path)
    cli.add_argument("--runtime", type=Path)
    cli.add_argument("--atol", type=float, default=0.00002)
    args = cli.parse_args()
    try:
        res = audit(args)
    except (ValueError, OSError, OverflowError) as exc:
        cli.error(str(exc))
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
