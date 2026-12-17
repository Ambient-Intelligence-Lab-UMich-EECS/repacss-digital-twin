# REPACSS data hall

[Open the live demo](https://linzhenzhu.github.io/repacss-digital-twin/)

Explore a 3D reconstruction of the REPACSS computing hall. Walk the aisle,
inspect the equipment in each rack and follow six temperature readings on
the ceiling strip. The rack models and placements were inferred from photos.
The reference photos are excluded. All readings are simulated.

The viewer uses React, TypeScript, Three.js (WebGPU or WebGL2) and Rapier.
The public demo replays a 24-second recording in the browser. A local
FastAPI server can supply a live simulation.

**Sensors** opens beside the hall. Select **Aisle temperature strip** or
the floating **TEMP-1** label to fly below the strip. Move it between
ceiling mounts, show or hide it, adjust its sample rate or change its
alarm threshold. These settings stay in the current tab across reloads.

## Run the saved hall

Use Python 3.11 or later, Node 22.12 or later, and npm. Use the project
root for the commands. The lockfiles are `uv.lock` and `web/package-lock.json`.
If local caches contain the packages, use `uv sync --frozen --offline`
and `npm ci --offline --prefix web`. Skip installation if the dependencies
are present.

```sh
make hall-app
cd web && npm run preview -- --host 127.0.0.1
```

For static playback, open the preview URL with `/?mode=replay`.
Use `/?mode=replay&renderer=webgl2` to force the WebGL2 backend.
The default renderer tries WebGPU first. All assets load from the same host.

For live control, start the API in a second terminal. Open the preview
URL without the replay parameter. Vite forwards requests to port 8000.

```sh
.venv/bin/python server/app.py
```

| Control | Action |
| --- | --- |
| Orbit | Drag to rotate. Use the right button to pan. Use the wheel to zoom. |
| Walk | Use W A S D. Click to lock the pointer. Aim and click to select a rack. Press Esc to release the pointer. |
| Plan | Look down with north at the top. Select a rack in the plan or the small map. |
| North and south doors | Slide the two leaves. Wait for the door to open before you cross it. |
| Inlet, Power, Utilisation | Colour the racks. Read the limits on the legend. Select Natural to clear the overlay. |
| Rack inspector | Read the elevation from U1 to U42. Point to a node to locate its slot. Select Estimated plan to see the evidence. |
| Sensors | Toggle the panel with the toolbar button or S outside Walk. Select a reading to inspect its rack. Choose Orbit to restore the overview. |

## Model and evidence

The [subject notes](SUBJECT.md) give the sources. The [layout](scene/layout.json)
stores the source of each number. Published counts give 110 CPU, 8 GPU,
9 storage and 3 login nodes. Each uses 2U. Together they use 260U.
The [schema](scene/schema.md) describes the unit system and plug-in format.
See the [architecture guide](docs/ARCHITECTURE.md) for the stage contracts
and the steps to add a sensor or enable the optional robot.

The assumed hangar is 10 × 12 × 3.6 m. Each row has nine NetShelter SX
42U racks. An InRow RC cooler follows racks 2, 5 and 8. This puts cooling
near the GPU racks and leaves a 6.3 m clear run between the end doors.
Each rack holds seven or eight nodes, a UPS at the bottom, a switch and a
patch panel. The centre rack of each row also has a second switch.
Equipment models, room size, rack count and U positions are estimates.
The published power capacities apply to the GLEAMM site. The actual
rack loads are unknown. The reference photos stay outside the distribution.

## Build the assets

`make hall-app` checks the saved assets and replays. It builds `web/dist/`.
`make app` does the same work. The supplied hall uses FreeCAD meshes,
Blender bevels, PBR finishes and a Cycles occlusion bake. Orbit hides
the ceiling and the walls between you and the hall. Walk shows the full room.
The saved gripper uses FreeCAD and Blender with a baked AO texture.

Use `make hall-artifacts` for the production path. It builds the gripper
first. Set `FREECAD` to the FreeCADCmd executable and `BLENDER` to Blender
5.3 if necessary. A missing program stops the build. Use `make all` to
build the production assets and web client together.

| Stage | Command | Output |
| --- | --- | --- |
| Gripper | `make gripper-artifacts` | CAD, GLB, Cycles still, MJCF, JSONL, compressed GLB and native USD |
| Hall CAD | `FreeCADCmd cad/build_hall.py` | STEP in mm, STL in metres and `build/cad/hall/parts.json` with STL hashes |
| Assembly | `blender -b --python-exit-code 1 -P asset/build_hall.py` | `build/asset/hall.glb`, `hall_ao.png` and `hall_render.png` |
| Optimisation | `node optimize/hall.mjs` | `artifacts/hall.opt.glb` and `build/optimize/hall.json` |
| OpenUSD | `.venv/bin/python usd/export_hall_usd.py` | `build/usd/hall.usda` with native mesh prototypes, SI units and metadata |
| Facility | `.venv/bin/python -m server.facility` | A 24 s loop in `artifacts/facility.jsonl` |

To rebuild only the portable preview, run `node optimize/hall.mjs --preview`.
This replaces the saved hall. The preview and USD use the same parametric
parts as the CAD script. Each production GLB must pass texture encoding.
The optimiser uses sharp and the Basis WASM in ktx2-encoder. It writes
ETC1S for colour and UASTC for normal and AO maps. The client uses the
local Basis transcoder. A failed encoding stops the build. Check the
gripper report in `build/optimize/report.json`. The old gripper
`--preview` path is for geometry checks only. It omits textures.

## Streams and plug-ins

Add a manifest under `scene/plugins/`. The default scene includes the
temperature strip. To try the [optional gripper cart](docs/ARCHITECTURE.md#add-a-gripper-cart),
run `VITE_ROBOT=CART-1 make hall-app` and restart the preview. See the
[plug-in fields](scene/schema.md) and the [gripper contract](contract/schema.md).
The gripper crank range is 0 to 1.6 rad. Its nominal opening goes from
50 mm to 0.598 mm. Rapier follows the MuJoCo pose. Browser contacts stay local.

| Interface | Data |
| --- | --- |
| `GET /api/layout` | Layout and plug-ins |
| `GET /api/racks/R-A01` | Rack placement, elevation and latest readings |
| `PUT /api/doors/D-N` | Set the north door with `{"open":true}`. Use a rack ID for a rack door. |
| `WS /ws/facility` | 5 Hz. Rack temperatures in °C, kW, load fraction, door states, water temperatures, site solar and wind inputs and shared crank target |
| `WS /ws/state` | 50 Hz. MuJoCo time, joints, contacts and source |
| `POST /cmd` | Set the shared target in radians with `{"target":0.8}`. |
| `WS /ws/robots/{id}` and `POST /api/robots/{id}/cmd` | Read and control an additional gripper with its own target. |
| `GET /health` | Read the robot source and rate. A failed clock returns HTTP 503. |
| `window.__twin` | Read `backend`, `ready`, `fps`, `view`, `selected`, `player`, `lastFacility`, `lastState`, `opening` and `browserContacts`. |

The client uses the local recording after a disconnect or five seconds
without a valid frame. Door changes during static playback stay local.
After a socket closes, the client retries after 0.5 s. The delay doubles
up to 8 s. A valid live frame restores the shared door states.
Start the API with `--replay artifacts/replay.jsonl` for a read-only
robot stream. The API rejects commands in this mode.

## Checks

Run `make test` for the Python and Node tests. They include offline Basis
decoding, Rapier motion, sensor sampling and persistence, stream failures,
layout checks and USD round trips. Use an acceptance host with Playwright
Chromium for the following commands. Record new reference images after you change the assets.
Review the images before you use them.

```sh
VITE_ROBOT=CART-1 make hall-app
.venv/bin/python acceptance/run_acceptance.py --update-goldens
make acceptance
```

The runner checks both backends, the 5 m walk, rack picking, overlay
pixels, socket frames, shared commands, static motion, the 0.5 mm opening
tolerance and local contacts. Each GLB must be smaller than 5,000,000 bytes.
A fixed cart view uses seed 37. Each golden needs an adjacent
`.sha256.json` file for both GLBs. A stale reference fails the check.
The minimum SSIM is 0.98. The maximum mean absolute pixel error is 2.5.

The fixed aisle camera uses `?camera=IMG_7624&mode=replay`. OpenCV checks
long line segments at 800 × 600. The provisional minimum structural edge F1
is 0.33. Each north door corner must be within 12 pixels of its reference.
The runner keeps Canny SSIM as a diagnostic. It never copies the photo.
A missing photo or a WebGPU fallback gives `unverified` and exit code 2.
A failed check returns exit code 1. Read `build/acceptance/report.json`
for the backend at each navigation and the Chromium flags. Metal applies
only on macOS. Use `--allow-unsafe-gpu` only for an explicit diagnostic
run with the GPU blocklist and unsafe WebGPU overrides.

## Deploy

For GitHub Pages, install the locked web dependencies with `npm ci --prefix web`
and run `make pages`. It builds `build/pages/` from the committed assets,
selects replay and checks asset URLs under `/repacss-digital-twin/`. No
Python, FreeCAD or Blender installation is needed for this target. Select
**GitHub Actions** under **Settings → Pages**. The [Pages workflow](.github/workflows/pages.yml)
publishes on pushes to `main` or a manual run.

Run `make deploy`. Extract `build/deploy/repacss-offline.zip` and serve
the directory over HTTP. The ZIP selects replay mode. For a live site,
copy `web/dist/` to `/usr/share/nginx/html/` and use `deploy/nginx.conf`.
Run one API process per shared simulation. Use a trusted network.
The sample has no authentication. Use HTTPS for remote WebGPU.
Keep the [licence notices](LICENSES.md) with the client.
