# REPACSS hall architecture

Use the [layout](../scene/layout.json) for the hall. Use the
[parts contract](../contract/parts.json) for the gripper. Use the
[subject notes](../SUBJECT.md) to check the evidence for each value.

## Build stages

Run commands from the project root. Run `make hall-artifacts hall-app`
to build all assets and the viewer. Use `make hall-app` to check and
load the saved assets.

| Stage | Input and operation | Output |
| --- | --- | --- |
| 1. Define the scene | `scene/__init__.py` reads the layout and validates the plug-in files. `scene/geometry.py` defines the solids and placements. | One list of prototypes and one list of instances |
| 2. Build the parts | FreeCAD runs `cad/build_gripper.py` and `cad/build_hall.py`. It exports each part in its local frame. | STEP, binary STL, `build/cad/parts_cad.json` and `build/cad/hall/parts.json` |
| 3. Assemble the assets | Blender checks the STL hashes. It adds bevels, materials and repeated geometry. It assembles the room and bakes ambient occlusion with Cycles. | `build/asset/gripper.glb`, `hall.glb`, two AO textures and two PNG renders |
| 4. Record motion | `sim/scripts/record.py` builds the MuJoCo model from the contract and CAD mass properties. It runs an open, close and release cycle. | `build/sim/gripper.xml`, `build/sim/solver.json` and `artifacts/replay.jsonl` |
| 5. Compress the assets | The scripts in `optimize/` share repeated meshes. They encode geometry with meshopt and textures with KTX2. They decode and inspect the result. | `artifacts/gripper.opt.glb`, `artifacts/hall.opt.glb` and reports in `build/optimize/` |
| 6. Export USD | The gripper exporter reads the verified STL files. The hall exporter triangulates the same parametric prototypes that define the hall. | Native meshes in `build/usd/gripper.usda` and `build/usd/hall.usda` |
| 7. Record the facility | `server/facility.py` uses the rack plan to calculate 24 seconds of simulated readings. | `artifacts/facility.jsonl` |
| 8. Build the viewer | Vite reads the layout, the manifests and the named assets. Three.js displays the hall. React displays the controls and readings. | `web/dist/` |
| 9. Serve the viewer | FastAPI supplies live simulation data. Nginx can serve the client and proxy the API. Use `make deploy` for local playback. | Live site or `build/deploy/repacss-offline.zip` |
| 10. Publish the demo | `make pages` uses the committed hall and recording. The Pages workflow runs this target and deploys the output with replay enabled. | `build/pages/` at `/repacss-digital-twin/` |

The gripper stages run first. The hall stages then run for the hall.
Keep intermediate files in `build/`. Keep each saved GLB below 5,000,000
bytes. Use ETC1S for colour and UASTC for normals and occlusion.

## Placement and identity

- Use one unique ID for each row, position, item, fixture, door, mount and
  plug-in. Keep that ID when you move the object.
- Use a right-handed frame. Put the origin on the floor at the aisle centre.
  North is +Y. Up is +Z. Use metres, kilograms, seconds and radians.
- Use millimetres in STEP. Convert to metres once for STL. Keep USD Z-up
  with one metre per unit. Convert revolute limits to degrees in USD.
- Convert a point or an axis from `[x, y, z]` to `[x, z, -y]` in glTF and
  Three.js. Keep the CAD part origin at the joint pivot.
- Put a rack at its base centre. Row A faces +X. Row B faces −X.
  Measure U from the bottom. U1 starts 0.065 m above the base.
  Each U adds 0.04445 m. Recess the equipment face 0.048 m from the
  rack front. Use `equipment[kind].heightU` for the occupied interval.
  Keep intervals separate and within U1 to U42.
- For an instanced GLB mesh, use the hit index in `extras.ids`.
  For equipment, use that index in `extras.parents` and `extras.units`
  to find the rack and first U. The inspector checks each decoded
  translation, rotation, scale, rack, U and part type against the layout.
  A moving door has its own node. Its `parent` identifies the rack or portal.
- In USD, read the original ID from the prim's custom data. A USD path
  can use different characters. See the [layout schema](../scene/schema.md)
  and [gripper schema](../contract/schema.md).

Check the layout SHA-256 before you load the hall. Check the contract
SHA-256 before you use the gripper CAD data. Each STL import requires the
SHA-256 of that file in the CAD manifest. Use the same checks for an
alternate CAD directory. Rebuild the full CAD set if a hash changes.

## Live data and replay

Run `.venv/bin/python server/app.py`. In a second terminal, run
`cd web && npm run preview -- --host 127.0.0.1`. Open the preview URL.
Use `?mode=replay` to run without the API.

| Interface | Contract |
| --- | --- |
| `GET /api/layout` | The layout and all plug-in manifests |
| `GET /api/racks/{id}` | The rack placement, elevation and current readings |
| `WS /ws/facility` | At 5 Hz, send `t`, `source`, `racks`, `coolers`, `doors`, `site` and `target`. Key readings by ID. |
| `PUT /api/doors/{id}` | Send `{"open":true}` or `{"open":false}`. Use a rack ID or a pod door ID. |
| `WS /ws/state` | At 50 Hz, send `t`, `source`, `joints` and `contacts` for the first gripper. The facility frame supplies its target. |
| `POST /cmd` | Set the first crank target. Send `{"target":0.8}`. The range is 0 to 1.6 rad. |
| `WS /ws/robots/{id}` | Send the additional gripper's own pose, contacts and live `target`. |
| `POST /api/robots/{id}/cmd` | Set only this gripper's target. Use the same units and range. |

Read `inletC`, `outletC`, `powerKW`, `utilisation` and `doorOpen` for each
rack. Convert the load fraction to percent for display. The legend ranges
are 18 to 27 °C, 0 to 12 kW and 0 to 100 percent. Clamp each colour to
its legend range. Read `supplyC` and `returnC` for each cooler.

MuJoCo supplies the joint poses. The fields are `crank` in radians and
`left` and `right` in metres. Each slide advances by
`0.024 × (1 − cos(crank))` metres. Apply its signed axis once. Each cart
has its own command queue and Rapier world. The local block test cannot
change the MuJoCo contacts. The walker stops at solid objects. A door
stops if its next movement would intersect the walker.

Use one JSON object per line in each recording. Start the facility clock
at zero. Start the gripper clock at 0.02 s. Repeat samples at the stream
rate. The facility replay has `target: null`. Static playback opens no
socket. It permits local door changes and local block drops.

After five seconds without valid data, the client plays the local recording.
A closed socket also starts playback. The client retries after 0.5 s.
It doubles the delay to a maximum of 8 s. A valid frame stops the local
player for that channel. Live facility data clears local door changes.
Server replay rejects commands.

## Add a sensor strip

The **Sensors** panel opens on first load. Select a strip in the list or
the 3D view to fly to it. A pulsing outline and a floating peak reading
identify the selection. Select a rack reading to open its inspector.
Use the toolbar or press **S** to switch panels. In Walk, **S** moves
backwards, so use the toolbar.

**Aisle position** follows mounts of the same kind on the original line
of travel, ordered south to north. Moving a strip keeps its rack bindings.
The panel and each coloured diode use the same sample from the 5 Hz
facility feed. Choose 0.5, 1, 2.5 or 5 Hz. A reading at or above the
threshold turns red. The supplied inlet strip starts at 5 Hz and 25 °C.
Hiding the strip leaves sampling active. The viewer saves visibility,
mount, rate and threshold in session storage by sensor ID and metric.
They affect only this tab. The manifest remains the default for new sessions.

1. Open [the supplied strip](../scene/plugins/inlet.json). Keep `TEMP-1`
   on `CEILING-2`. Choose a free mount in `scene/layout.json`.
2. Create `scene/plugins/outlet.json` with a new ID. This example uses
   a door mount. The strip moves with the rack door.

```json
{
  "id": "TEMP-2",
  "type": "sensor",
  "label": "A01 outlet",
  "mount": "R-A01-DOOR",
  "metric": "outletC",
  "racks": ["R-A01"],
  "pitch": 0.16,
  "source": "estimate-photo"
}
```

3. Choose `inletC`, `outletC`, `powerKW` or `utilisation`. List one rack
   per diode in display order. Set `pitch` in metres. The strip displays
   simulated facility values. A physical sensor needs a data adapter.
4. Run `make hall-app`. Restart the API and preview server. Check
   `/api/layout` for `TEMP-2`. Open R-A01 and check the strip and reading.

## Add a gripper cart

The [supplied gripper](../scene/plugins/gripper.json) has `"optIn": true`.
The catalog and `/api/layout` include the example so it can be validated.
The default scene skips its model, recording, socket, controls and collision
body. The shared MuJoCo API remains available to other clients.

1. Run `VITE_ROBOT=CART-1 make hall-app` and restart the preview. For the
   development server use `cd web && VITE_ROBOT=CART-1 npm run dev`.
   Select **Gripper cart** to see the cart at `GRID-6-0`. In live mode,
   move the crank slider. Try dropping the block with open and closed jaws.
   Run `make hall-app` without the variable to restore the default build.
2. To add a second cart, choose a free `floor-grid` mount. Allow space for the
   0.72 m × 0.52 m cart and for the walker.
   Create `scene/plugins/cart-2.json`. Use the same ID in both paths.
   Use local asset file names. This example reuses the gripper mesh and
   recording. The live simulation has a separate target.

```json
{
  "id": "CART-2",
  "type": "robot",
  "label": "Second gripper",
  "mount": "GRID-0-8",
  "asset": "gripper.opt.glb",
  "stream": "/ws/robots/CART-2",
  "command": "/api/robots/CART-2/cmd",
  "replay": "replay.jsonl",
  "deck": 0.95,
  "source": "estimate-photo",
  "joints": "contract/parts.json"
}
```

3. Set the deck height in metres. Give each controlled cart a separate
   stream and command path. Omit `command` for read-only motion.
4. Run `VITE_ROBOT=CART-1 make hall-app` to include both carts. Restart both
   services. Select **Second gripper**.
   Close its jaws and drop the block. Select **Gripper cart** and check
   that its target and block did not change.
5. For a different mechanism, supply its own MuJoCo feed, GLB and JSONL
   file. Put the two files in `artifacts/`. Replace `joints` with an array
   of bindings. Each binding needs a node name, a field, a unit axis and
   a type. Use `hinge` for radians or `slide` for metres. Set `hz` to the
   feed rate. Start the recording at one period. The generic viewer
   applies the poses. The crank and drop controls apply only to grippers.

An existing mount needs no change to the hall asset. If you add a mount
or change the layout, run `make hall-artifacts hall-app` and restart both
services. The layout hash changes with the file.

## Evidence and acceptance

- Put a `source` on the same layout or manifest object as each number or
  numeric vector. Use the source URL for a published value. Use
  `estimate-photo` for estimated positions and dimensions.
- Mark published facts as `published`. Keep the catalogue URL for product
  dimensions. Mark the choice of rack, cooler and pod model as `inferred`.
  A catalogue dimension cannot confirm the installed model.
- Keep the published counts of 110 CPU, 8 GPU, 9 storage and 3 login nodes.
  Each chassis occupies 2U. The derived server total is 260U. Exclude
  switches, patch panels and UPS units from this total.
- Label the floor plan, equipment locations and room dimensions as estimates.
  Label telemetry as simulated. The site generation capacities apply to
  GLEAMM. The measured REPACSS load is unknown.
- Keep reference photographs in the local `refs/repacss/` directory.
  Exclude them from assets, source control and deployment packages.

Run `.venv/bin/python -m pytest -q` and `cd web && npm run build && npm run lint`.
For the public demo, run `make pages` and then
`.venv/bin/python -m tests.check_sensors` on a browser host. This checks
the subpath, replay, sensor controls and tab reload without the API.
Run `make acceptance` from the root on a host with a browser. This target
opts into `CART-1` for the existing robot checks. Use seed 37.
Check the actual backend after each navigation. WebGPU fallback and a
missing IMG_7624 reference give `unverified` and exit code 2.

Compare the aisle and photo at 800 × 600. Keep line segments longer than
40 pixels. Match edge pixels in both directions within 6 pixels. The
provisional minimum F1 is 0.33. Keep each north door corner error below
12 pixels. For the robot view, require SSIM of at least 0.98 and mean
absolute pixel error of at most 2.5. Each golden image records both GLB
hashes in its adjacent JSON file. After an asset change, inspect the new
views on the acceptance host. Use
`.venv/bin/python acceptance/run_acceptance.py --update-goldens` to record
the approved views. Run `make acceptance` again. Read
`build/acceptance/report.json` for the measurements and launch flags.
