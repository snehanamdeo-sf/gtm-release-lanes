import importlib.util
import json
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("pages_build", HERE.parent / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def summary(split, cases, under_n, under, over, naive):
    return {"cases": cases, "mode": "rules only", "under_rate": under, "over_rate": over,
            "accuracy": 0.8, "naive_under_rate": naive, "under_ids": [], "over_ids": [],
            "by_split": {split: {"cases": cases, "under": under_n, "under_rate": under}}}


DEV = summary("dev", 129, 3, 0.023, 0.124, 0.372)
HOLDOUT = summary("holdout", 56, 6, 0.107, 0.214, 0.4107)


def test_fills_every_placeholder(tmp_path):
    out = build.build(DEV, HOLDOUT, tmp_path)
    html = out.read_text()
    assert "{{" not in html and "}}" not in html
    assert "10.7%" in html and "6 of 56" in html
    assert "2.3%" in html and "3 of 129" in html
    assert "41.1%" in html
    assert "185 labeled diffs" in html
    assert (tmp_path / "favicon.svg").exists()


def test_rejects_wrong_split(tmp_path):
    with pytest.raises(ValueError, match="holdout-only"):
        build.build(DEV, DEV, tmp_path)


def test_rejects_missing_field(tmp_path):
    bad = {k: v for k, v in HOLDOUT.items() if k != "naive_under_rate"}
    with pytest.raises(ValueError, match="naive_under_rate"):
        build.build(DEV, bad, tmp_path)


def test_unknown_placeholder_fails():
    with pytest.raises(KeyError, match="nope"):
        build.render("x {{nope}} y", {})


def test_cli(tmp_path):
    d, h = tmp_path / "d.json", tmp_path / "h.json"
    d.write_text(json.dumps(DEV))
    h.write_text(json.dumps(HOLDOUT))
    assert build.main(["--dev", str(d), "--holdout", str(h), "--out", str(tmp_path / "site")]) == 0
    assert (tmp_path / "site" / "index.html").exists()


def test_vercel_config_matches_build_script():
    """vercel.json must point at the folder vercel-build.sh writes, or Vercel serves nothing."""
    cfg = json.loads((HERE.parent / "vercel.json").read_text())
    script = (HERE.parent / "vercel-build.sh").read_text()
    assert cfg["outputDirectory"] == "_site"
    assert "--out _site" in script
    assert cfg["installCommand"].endswith("install") and cfg["buildCommand"].endswith("build")
