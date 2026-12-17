PYTHON ?= .venv/bin/python
FREECAD ?= $(shell command -v FreeCADCmd || command -v freecadcmd || printf '%s' '/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd')
BLENDER ?= $(shell command -v blender || printf '%s' '/Applications/Blender.app/Contents/MacOS/Blender')

.PHONY: all artifacts app test acceptance deploy
.NOTPARALLEL:

all: artifacts app

artifacts:
	@command -v "$(FREECAD)" >/dev/null || { echo "FreeCADCmd is missing. Set FREECAD or use make app."; exit 1; }
	@command -v "$(BLENDER)" >/dev/null || { echo "Blender is missing. Set BLENDER or use make app."; exit 1; }
	@mkdir -p build/cad build/asset
	@touch build/cad/start
	"$(FREECAD)" cad/build_gripper.py
	@test build/cad/parts_cad.json -nt build/cad/start || { echo "FreeCAD did not write new part data."; exit 1; }
	"$(BLENDER)" -b --python-exit-code 1 -P asset/build_asset.py
	@test build/asset/gripper.glb -nt build/cad/start && test build/asset/render.png -nt build/cad/start
	$(PYTHON) sim/scripts/record.py
	node optimize/optimize.mjs
	$(PYTHON) usd/export_usd.py

app:
	@test -s artifacts/gripper.opt.glb && test -s artifacts/replay.jsonl || { echo "Missing saved assets. Run make artifacts."; exit 1; }
	node optimize/optimize.mjs --inspect artifacts/gripper.opt.glb > /dev/null
	$(PYTHON) -c "from sim import read_replay; from contract import ROOT; read_replay(ROOT / 'artifacts/replay.jsonl')"
	cd web && npm run build

test:
	$(PYTHON) -m pytest -q

acceptance: app
	$(PYTHON) acceptance/run_acceptance.py

deploy: app
	PYTHON="$(PYTHON)" ./deploy/make_offline_zip.sh
