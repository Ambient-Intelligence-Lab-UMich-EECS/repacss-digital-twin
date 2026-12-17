"""Build a static replay copy of the web app with relative paths.

The output in build/artifact/ works from any base URL (for example a
Claude artifact or a file share). It uses replay mode, because no
FastAPI server is available there.
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/artifact"

subprocess.run(
    ["npx", "vite", "build", "--base", "./", "--outDir", str(OUT), "--emptyOutDir"],
    cwd=ROOT / "web", check=True,
)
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
index.write_text(html, encoding="utf-8")
for file in sorted(OUT.rglob("*")):
    if file.is_file():
        print(file.relative_to(OUT), file.stat().st_size)
