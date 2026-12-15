"""Build the GitHub Pages site: fill index.html with eval numbers from `python -m evals --json`.

Standard library only. Usage (from release-pipeline/):

    python -m evals --split dev --json /tmp/dev.json
    python -m evals --split holdout --json /tmp/holdout.json
    python pages/build.py --dev /tmp/dev.json --holdout /tmp/holdout.json --out _site
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "index.html"
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
REQUIRED = ("cases", "under_rate", "over_rate", "naive_under_rate", "by_split")


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def split_values(prefix: str, summary: dict, split: str) -> dict[str, str]:
    missing = [k for k in REQUIRED if k not in summary]
    if missing:
        raise ValueError(f"{prefix}: eval JSON is missing {missing}")
    if list(summary["by_split"]) != [split]:
        raise ValueError(f"{prefix}: expected a {split}-only run, got splits {list(summary['by_split'])}")
    s = summary["by_split"][split]
    return {
        f"{prefix}_cases": str(summary["cases"]),
        f"{prefix}_under": pct(summary["under_rate"]),
        f"{prefix}_under_n": str(s["under"]),
        f"{prefix}_over": pct(summary["over_rate"]),
        f"{prefix}_naive_under": pct(summary["naive_under_rate"]),
        # bar widths for the CSS meters, 0-100
        f"{prefix}_under_w": f"{summary['under_rate'] * 100:.1f}",
        f"{prefix}_naive_w": f"{summary['naive_under_rate'] * 100:.1f}",
    }


def render(template: str, values: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in values:
            raise KeyError(f"template uses {{{{{key}}}}} but build.py has no value for it")
        return values[key]

    return PLACEHOLDER.sub(sub, template)


def build(dev: dict, holdout: dict, out: Path) -> Path:
    values = split_values("dev", dev, "dev") | split_values("holdout", holdout, "holdout")
    values["total_cases"] = str(dev["cases"] + holdout["cases"])
    html = render(TEMPLATE.read_text(encoding="utf-8"), values)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "index.html"
    target.write_text(html, encoding="utf-8")
    shutil.copy(HERE / "favicon.svg", out / "favicon.svg")
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dev", required=True, type=Path, help="evals --split dev --json output")
    ap.add_argument("--holdout", required=True, type=Path, help="evals --split holdout --json output")
    ap.add_argument("--out", required=True, type=Path, help="folder to write the site into")
    a = ap.parse_args(argv)
    target = build(json.loads(a.dev.read_text()), json.loads(a.holdout.read_text()), a.out)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
