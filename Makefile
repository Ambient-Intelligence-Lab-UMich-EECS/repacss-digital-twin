export PYTHONUTF8 := 1
export LC_ALL := en_US.UTF-8
export LANG := en_US.UTF-8

PYTHON ?= .venv/bin/python
FREECAD ?= $(shell command -v FreeCADCmd || command -v freecadcmd || printf '%s' '/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd')
BLENDER ?= $(shell command -v blender || printf '%s' '/Applications/Blender.app/Contents/MacOS/Blender')

.PHONY: all artifacts app gripper-artifacts hall-artifacts hall-app pages test acceptance deploy
.NOTPARALLEL:

all: hall-artifacts hall-app

artifacts: hall-artifacts

gripper-artifacts:
	@command -v "$(FREECAD)" >/dev/null || { echo "FreeCADCmd is missing. Set FREECAD or use make app."; exit 1; }
	@command -v "$(BLENDER)" >/dev/null || { echo "Blender is missing. Set BLENDER or use make app."; exit 1; }
	@mkdir -p build/cad build/asset
	@touch build/cad/start; sleep 1
	"$(FREECAD)" cad/build_gripper.py
	@test build/cad/parts_cad.json -nt build/cad/start || { echo "FreeCAD did not write new part data."; exit 1; }
	"$(BLENDER)" -b --python-exit-code 1 -P asset/build_asset.py
	@test build/asset/gripper.glb -nt build/cad/start && test build/asset/render.png -nt build/cad/start
	$(PYTHON) sim/scripts/record.py
	node optimize/optimize.mjs
	$(PYTHON) usd/export_usd.py

hall-artifacts: gripper-artifacts
	@mkdir -p build/cad/hall build/asset
	@touch build/cad/hall/start; sleep 1
	"$(FREECAD)" cad/build_hall.py
	@test build/cad/hall/parts.json -nt build/cad/hall/start || { echo "Missing new hall CAD data."; exit 1; }
	"$(BLENDER)" -b --python-exit-code 1 -P asset/build_hall.py
	@test build/asset/hall.glb -nt build/cad/hall/start && test build/asset/hall_render.png -nt build/cad/hall/start
	node optimize/hall.mjs
	$(PYTHON) usd/export_hall_usd.py
	$(PYTHON) -m server.facility

app: hall-app

hall-app:
	@test -s artifacts/gripper.opt.glb && test -s artifacts/replay.jsonl || { echo "Missing saved assets. Run make artifacts."; exit 1; }
	node optimize/optimize.mjs --inspect artifacts/gripper.opt.glb --production > /dev/null
	node optimize/hall.mjs --inspect artifacts/hall.opt.glb > /dev/null
	$(PYTHON) -c "from server.facility import check_recording; check_recording()"
	$(PYTHON) -c "from sim import read_replay; from contract import ROOT; read_replay(ROOT / 'artifacts/replay.jsonl')"
	cd web && npm run build

pages:
	cd web && VITE_ROBOT= npm run build -- --mode replay --base /repacss-digital-twin/ --outDir ../build/pages
	node -e 'const fs = require("node:fs"), path = "build/pages/index.html"; fs.writeFileSync(path, fs.readFileSync(path, "utf8").replace("<html ", "<html data-replay "))'
	node tests/check_pages.mjs

test:
	$(PYTHON) -m pytest -q

acceptance: export VITE_ROBOT := CART-1
acceptance: app
	$(PYTHON) acceptance/run_acceptance.py

deploy: app
	PYTHON="$(PYTHON)" ./deploy/make_offline_zip.sh
