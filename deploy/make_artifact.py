"""Build a static replay copy of the web app with relative paths.

The output in build/artifact/ works from any base URL (for example a
Claude artifact or a file share). It uses replay mode, because no
FastAPI server is available there. To use uploaded models, pass e.g.
--asset hall=/_blob/HALL_ID --asset gripper=/_blob/GRIPPER_ID.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/artifact"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--asset", action="append", default=[], metavar="NAME=URL")
args = parser.parse_args()

# Vite normally embeds the plug-in manifests, including robot filenames.
# Supply logical names at build time so only the HTML owns the URLs.
files = {}


def register(filename):
    key = Path(filename).stem.removesuffix(".opt")
    if files.setdefault(key, filename) != filename:
        raise ValueError(f"Ambiguous asset name: {key}")
    return key


hall = register("hall.opt.glb")
facility = register("facility.jsonl")
plugins = [json.loads(path.read_text(encoding="utf-8"))
           for path in sorted((ROOT / "scene/plugins").glob("*.json"))]
for plugin in plugins:
    if plugin["type"] == "robot":
        for field in ("asset", "replay"):
            plugin[field] = register(plugin[field])
urls = {key: "./assets/" + (Path(name).with_suffix(".txt").name if name.endswith(".jsonl") else name)
        for key, name in files.items()}
for override in args.asset:
    key, _, url = override.partition("=")
    if key not in urls or not url:
        parser.error(f"Expected NAME=URL for one of {', '.join(urls)}")
    urls[key] = url

subprocess.run(
    ["npx", "vite", "build", "--base", "./", "--outDir", str(OUT), "--emptyOutDir"],
    cwd=ROOT / "web", check=True,
    env=dict(os.environ, VITE_HALL_FILE=hall, VITE_FACILITY_FILE=facility,
             VITE_ARTIFACT_PLUGINS=json.dumps(plugins)),
)
for name in files.values():
    path = OUT / "assets" / name
    if not path.is_file():
        raise SystemExit(f"Missing asset: {path.name}")
    if path.suffix == ".jsonl":
        path.rename(path.with_suffix(".txt"))
for path in OUT.rglob("*.js"):
    bundle = path.read_bytes()
    if b".jsonl" in bundle or b".glb" in bundle:
        raise SystemExit(f"Unexpected asset reference in {path.name}")
index = OUT / "index.html"
html = index.read_text(encoding="utf-8")
if "data-replay" not in html:
    html = html.replace("<html ", "<html data-replay ", 1)
if "data-replay" not in html:
    raise SystemExit("Cannot set replay mode in index.html")
if 'src="/' in html or 'href="/' in html:
    raise SystemExit("index.html still has absolute paths")
SEARCH = ('<meta name="claude:search" content="An interactive 3D digital twin of an HPC '
          'data hall with two rows of server racks in a glass containment aisle. Walk through '
          'it in first person, orbit or use the floor plan, click a rack to see its U-by-U '
          'elevation and live temperature and power, and colour racks by metric. Dark '
          'operations-console style, like a data centre DCIM tool.">')
if "claude:search" not in html:
    html = html.replace("</title>", "</title>\n    " + SEARCH, 1)
asset_map = json.dumps(urls, indent=2).replace("<", "\\u003c")
html = html.replace("</head>", f'  <script type="application/json" id="asset-map">{asset_map}</script>\n  </head>', 1)
if 'id="asset-map"' not in html:
    raise SystemExit("Cannot insert asset map in index.html")
index.write_text(html, encoding="utf-8")
for file in sorted(OUT.rglob("*")):
    if file.is_file():
        print(file.relative_to(OUT), file.stat().st_size)
