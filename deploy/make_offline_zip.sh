#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
"${PYTHON:-.venv/bin/python}" - <<'PY'
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

site = Path("web/dist")
target = Path("build/deploy/repacss-offline.zip")
for name in ("index.html", "assets/hall.opt.glb", "assets/facility.jsonl", "assets/gripper.opt.glb", "assets/replay.jsonl", "LICENSES.md"):
    if not (site / name).is_file():
        raise SystemExit(f"Missing {name}. Run make app.")
target.parent.mkdir(parents=True, exist_ok=True)
with ZipFile(target, "w") as archive:
    for file in sorted(site.rglob("*")):
        if not file.is_file():
            continue
        name = file.relative_to(site).as_posix()
        content = file.read_bytes()
        if name == "index.html":
            content = content.replace(b"<html ", b"<html data-replay ", 1)
            if b"data-replay" not in content:
                raise ValueError("Cannot set replay mode")
        entry = ZipInfo(name)
        entry.external_attr = 0o100644 << 16
        archive.writestr(entry, content, compress_type=ZIP_DEFLATED)
print(target, target.stat().st_size, "bytes")
PY
