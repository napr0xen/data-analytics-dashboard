"""Assemble the GitHub Pages demo into _site: the real interface plus saved answers."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "_site"  # a fresh checkout in CI; safe to overwrite locally
shutil.copytree(ROOT / "src" / "datalens" / "static", SITE / "static", dirs_exist_ok=True)
for name in ["index.html", "demo.js", "fixtures.json"]:
    shutil.copy(ROOT / "demo" / name, SITE / name)
json.loads((SITE / "fixtures.json").read_text())
assert (SITE / "static" / "app.js").is_file()
(SITE / ".nojekyll").touch()
