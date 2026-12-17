# Twin gripper

This sample drives two fingers with one crank. MuJoCo calculates the joint
motion. The client moves the loaded GLB nodes. A separate Rapier world lets
you drop a block on the fingers.

The initial saved GLB is a **contract preview**. It uses the specified solids,
finishes and pivots. Run `make artifacts` to replace it with the FreeCAD and
Blender asset. The viewer and the optimization report show the asset source.

## Data flow

```text
contract/parts.json   IDs, SI geometry, pivots, limits, masses, solver
       |
       +--> FreeCAD --> STEP (mm) + STL (m) + parts_cad.json
       |                      |                  |
       |                      +--> Blender       +--> MuJoCo MJCF
       |                      |      |                   ^
       |                      |      +--> Cycles render   |
       |                      |      +--> GLB + AO        |
       |                      |             |             |
       |                      +--> OpenUSD  |             |
       |                       mesh + mass  |             |
       +--> fallback mass -------------------------------+
                                            |             |
                        glTF Transform <----+       MuJoCo steps
                        meshopt + optional KTX2       |        |
                              |                 JSONL replay   FastAPI
                              |                       |        |  ^
                              v                       v        v  |
                       Three.js + React <---------------- WS   POST /cmd
                              |
                       local Rapier contacts
```

Read [the contract notes](contract/schema.md) before you change a dimension.
The canonical frame is right-handed and Z-up. glTF is Y-up. A signed axis
sets the direction of each slide. The opening starts at 50 mm. The crank
range is 0 to 1.6 rad. The nominal closed gap is 0.598 mm.

## Run the saved sample

Use the project root for these commands. Use Python 3.11 or later, uv, Node
22.12 or later and npm. The Python versions are in `uv.lock`. The web
versions are in `web/package-lock.json`. If the dependencies are present,
go directly to `make app`. To install from populated local caches, use
`uv sync --frozen --offline` and `npm ci --offline --prefix web`.

```sh
make app
cd web && npm run preview -- --host 127.0.0.1
```

Open the preview URL with `/?mode=replay&renderer=webgl2`. This mode uses
the local JSONL file. It needs no simulation server. The viewer loads all
assets from the same host. Point to a part to identify it. Select **Drop
test block** to start a local contact test. The label `browser-local`
identifies the Rapier contacts.

For live control, start the following command in a second terminal at the
project root. Open the preview URL without the replay parameter. Move the
target slider. Vite forwards the API requests to port 8000.

```sh
.venv/bin/python server/app.py
```

The renderer tries WebGPU first. Use `?renderer=webgl2` to force WebGL2.
The status line shows the active backend. Use `?mode=replay` for static
playback. The client also loads the local recording if the socket closes.
To send a recording through the socket, start the API with
`--replay artifacts/replay.jsonl`. This mode rejects commands with HTTP 409.

| Interface | Operation |
| --- | --- |
| `GET /health` | Read the source and stream rate. |
| `POST /cmd` | Send JSON such as `{"target":0.8}`. The unit is rad. |
| `WS /ws/state` | Read the time, three joints, MuJoCo contacts and source at 50 Hz. |
| `window.__twin` | Inspect `backend`, `ready`, `lastState`, `fps`, the measured `opening` in metres and `browserContacts`. |

## Build each stage

Use FreeCADCmd and Blender 5.x for a full build. Set `FREECAD` and
`BLENDER` to the executable paths if necessary. The Makefile also checks
the application paths on macOS. Run `make artifacts` to rebuild all source
assets. Run `make all` to rebuild the assets and the client. A missing CAD
or Blender executable stops the asset build. Use `make app` with the saved
files in that case.

1. Run `FreeCADCmd cad/build_gripper.py`. On macOS you can use
   `/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd cad/build_gripper.py`.
   Read the four STEP files, four binary STL files and `parts_cad.json` in
   `build/cad/`. The script calculates mass, centre of mass and inertia.
2. Run `blender -b --python-exit-code 1 -P asset/build_asset.py`. Check
   `build/asset/ao.png`, `render.png` and `gripper.glb`. The script adds
   raised index marks with Geometry Nodes. Cycles bakes the AO atlas on
   the CPU. The GLB includes material and mass data.
3. Run `.venv/bin/python sim/scripts/record.py`. This writes
   `build/sim/gripper.xml`, `build/sim/solver.json` and
   `artifacts/replay.jsonl`. Use `sim.Gripper().set_target(angle)` and
   `step()` on the same instance to drive it in Python. Each call to
   `step()` runs ten 2 ms steps. One recording has 300 frames. The generator
   uses the contract masses if CAD data is absent. It rejects stale CAD data.
4. Run `node optimize/optimize.mjs`. This writes the compressed GLB to
   `artifacts/gripper.opt.glb` and `web/public/assets/gripper.opt.glb`.
   Check the byte counts and texture path in `build/optimize/report.json`.
   Install `toktx` on PATH for KTX2. The script keeps PNG images if the
   encoder is absent. Use `--preview` only to replace the saved GLB with a
   procedural preview. That path omits bevels, index marks and baked AO.
5. Run `.venv/bin/python usd/export_usd.py`. Open
   `build/usd/gripper.usda` in a USD reader. The stage contains native
   meshes, rigid bodies, collision boxes, joint frames and mass properties.
   The polynomial is metadata in USD. MuJoCo solves the coupling.
6. Run `make app`. This checks the saved files and builds `web/dist/`.
   Use `cd web && npm run dev` for development.

## Test the pipeline

Run `make test`. The tests decode the compressed GLB, check the axes,
measure the gap at three poses and check joint limits during motion.
The width tolerance is 0.5 mm. A fixture tests native USD output without
FreeCAD. The production CAD, raw GLB and production USD checks need the
corresponding build files.

Use an installed Playwright Chromium browser on the acceptance host. Build
the intended asset first. To record the first reference images, run
the following commands. Review the images in `acceptance/golden/`. Keep
one image for each verified backend with the matching saved GLB and replay.

```sh
make app
.venv/bin/python acceptance/run_acceptance.py --update-goldens
make acceptance
```

The runner starts and stops FastAPI and Vite preview. It runs forced
WebGL2 and preferred WebGPU. It checks the actual renderer, the socket,
the slider, limits, opening, console, block contacts, static replay and
the 5 MB GLB budget. The screenshot uses a fixed camera, a 1280 × 840
viewport and seed 37. The minimum SSIM is 0.98. The maximum mean absolute
pixel error is 2.5 on an 8-bit scale. Read `build/acceptance/report.json`
and the service logs in the same directory. A missing golden fails a
comparison. A fallback on the WebGPU profile gives `unverified` and exit
code 2. A failed check gives exit code 1. Recording a reference gives
`recorded`. Run the comparison separately.

## Deploy

Run `make deploy`. Extract `build/deploy/gripper-offline.zip` and serve
the extracted directory at the root of a local HTTP site. For example,
run `python -m http.server 8080 --bind 127.0.0.1` in that directory.
Open `http://127.0.0.1:8080/`. The ZIP selects static replay automatically.
The browser needs HTTP to load modules and binary assets.

For a live site, copy `web/dist/` to `/usr/share/nginx/html/`. Use
`deploy/nginx.conf` as a server block in the Nginx HTTP context. Start
one FastAPI process on the same host at port 8000. Each process has its
own simulation. The sample has no authentication. Use a trusted network.
Serve the site over HTTPS for WebGPU on a remote host. Keep the licence
texts in the distribution. See [LICENSES.md](LICENSES.md).
