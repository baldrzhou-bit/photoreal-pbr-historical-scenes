"""Compare per-group triangle counts across three existing exports, Python 3.9+."""
import argparse
import csv
import json
from pathlib import Path
import sys


def unique(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError(f"duplicate JSON key {key}")
        result[key] = value
    return result


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        if path.suffix.lower() == ".json":
            data = json.load(src, object_pairs_hook=unique)
            if not isinstance(data, dict):
                raise ValueError(f"{path}: expected object")
            if isinstance(data.get("groups"), dict) and "triangles" not in data["groups"]:
                data = data["groups"]
            yield from data.items()
        else:
            reader = csv.DictReader(src)
            names = reader.fieldnames or []
            if len(set(names)) != len(names) or not {"id", "mesh"}.intersection(names):
                raise ValueError(f"{path}: invalid CSV columns")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{path}:{reader.line_num}: wrong field count")
                yield row.get("id", row.get("mesh")), row


def load(path, prefix="", fallback=False):
    result = {}
    keys = ["triangles"] + (["fallback_triangles"] if fallback else [])
    for raw, row in rows(path):
        name = raw.strip().removeprefix(prefix).strip()
        if not name or name in result or not isinstance(row, dict):
            raise ValueError(f"{path}: empty, duplicate or invalid group {raw!r}")
        counts = []
        for key in keys:
            value = str(row.get(key, "")).strip()
            if not value.isdecimal() or int(value) <= 0:
                raise ValueError(f"{path}: {name} invalid {key}")
            counts.append(int(value))
        result[name] = counts
    if not result:
        raise ValueError(f"{path}: no groups")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for role in ("source", "exchange", "engine"):
        cli.add_argument(role, type=Path)
    cli.add_argument("--engine-prefix", default="")
    cli.add_argument("--match-fallback", action="store_true")
    args = cli.parse_args()
    try:
        tables = [load(args.source), load(args.exchange),
                  load(args.engine, args.engine_prefix, args.match_fallback)]
    except (OSError, ValueError, csv.Error) as exc:
        cli.error(str(exc))
    labels = ["source", "exchange", "engine"]
    issues = {}
    for name in sorted(set().union(*tables)):
        values = {label: table.get(name) for label, table in zip(labels, tables)}
        if None in values.values() or len({v for group in values.values() for v in group}) != 1:
            issues[name] = values
    summary = {k: {"groups": len(t), "triangles": sum(v[0] for v in t.values())}
               for k, t in zip(labels, tables)}
    print(json.dumps(dict(ok=not issues, summary=summary, fallback_checked=args.match_fallback,
                          differences=issues), ensure_ascii=False, indent=2))
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
