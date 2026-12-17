# dt-pipeline: plan

## Goal

Brian's request (2026-12-17), quoted: "以后我们统一采用这套 全免费、开源、支持商业交付的 Digital Twin 技术栈 ... 然后和你的读到的内容 和codex 一起做一个 做类似这些方向的完整的pipeline".

Build one end-to-end digital twin pipeline that uses only this stack:

| Layer | Tool |
|---|---|
| Parametric CAD | FreeCAD + Python |
| Asset production | Blender + Python (bpy), Geometry Nodes, Shader Nodes, Cycles |
| 3D engine | Three.js |
| Real-time rendering | WebGPU (three/webgpu + TSL), WebGL2 fallback |
| Physics | Rapier (browser, collisions), MuJoCo (Python, joint dynamics = source of truth) |
| Front end | TypeScript + React + Vite |
| Data / back end | Python + FastAPI + WebSocket |
| Asset exchange | OpenUSD (.usda), GLB, KTX2 |
| Optimization | meshoptimizer + glTF Transform + three-mesh-bvh |
| Acceptance | Playwright + Python + OpenCV |
| Versioning | Git |
| Deploy | Nginx + static site |

## Demo subject (default, Brian can change it)

A parametric two-finger crank gripper ("twin gripper"). One FreeCAD script owns all dimensions in `params.json`. Self-contained: no third-party meshes.

## Stages and contracts

Each stage reads the output of the stage before it, writes into `build/`, and can run alone. `make all` runs all stages.

1. `cad/` FreeCAD headless (`FreeCADCmd` or `freecad -c`): `params.json` → one STEP + one STL per part (base, crank, left finger, right finger) + `build/cad/parts.json` (part names, joint axes, joint limits, masses from volume × density).
2. `asset/` Blender headless (`blender -b -P`): STL → assembly, PBR materials from Shader Nodes (aluminium, anodized, rubber pads), a Geometry Nodes detail (for example a knurl or bolt array), Cycles bake of AO into a texture, export `build/asset/gripper.glb` and a Cycles beauty render `build/asset/render.png`. Node names in the GLB equal the part names in `parts.json`.
3. `optimize/` glTF Transform CLI/API: dedup, weld, simplify, meshopt compression, KTX2 textures (toktx or the glTF Transform KTX path) → `web/public/assets/gripper.opt.glb`. A report JSON with sizes before/after.
4. `usd/` Python `usd-core`: write `build/usd/gripper.usda` with the same prim hierarchy, joint metadata and a reference to the GLB-derived meshes, so the scene is exchangeable.
5. `sim/` MuJoCo Python: `parts.json` → MJCF, step the model, give joint states. This is the physics source of truth.
6. `server/` FastAPI: WebSocket `/ws/state` streams `{t, joints:{crank,left,right}, contacts, source}` at 30–60 Hz from the MuJoCo sim; `POST /cmd` sets the gripper target; `GET /health`. A replay mode reads a recorded JSONL so the demo runs without hardware.
7. `web/` React + Vite + TypeScript + Three.js: loads `gripper.opt.glb` (meshopt decoder + KTX2 loader), WebGPURenderer with WebGL2 fallback, a TSL material on one part, three-mesh-bvh for fast raycast picking, Rapier for a droppable test object that collides with the fingers in the browser, a control panel (target slider, connection state, FPS, renderer type). Applies joint states from the WebSocket to the nodes. A static mode (no server) plays the recorded JSONL.
8. `acceptance/` Playwright (Python) + OpenCV: start the stack, open the page, check no console errors, renderer is WebGPU or WebGL2, WebSocket state arrives, the slider closes the gripper; compare screenshots with golden images by SSIM/pixel diff with OpenCV; write `build/acceptance/report.json`.
9. `deploy/` `nginx.conf` for the static `web/dist` + proxy `/ws` to FastAPI; a static-only offline bundle (zip) that uses replay mode.

## Rules

- Every stage is a script; `Makefile` wires them. Pin versions (`package.json`, `pyproject.toml`/`uv`).
- Commit small generated assets (GLB < 5 MB, golden images). Put large outputs in `build/` (git-ignored).
- If FreeCAD or Blender is not installed, the stage stops with a clear message, and later stages use the committed artifacts in `artifacts/` so the web + server + acceptance part still runs.
- Credible ideas from the bookmarks digest (green items) that this pipeline uses: code-as-model assets (Sand3D / Unrender idea: deterministic Python builds), MuJoCo as physics truth, physics-bug awareness from the Argon Robotics sim-to-real article (record solver settings, test contact penetration), SimReady-style physics metadata on assets (mass, material, centre of mass) carried through USD and GLB extras. Hyped items are not used.

## G1 review changes (adopted 2026-12-17)

- **Contract first.** `contract/parts.json` is the single source of identity: immutable IDs (`base`, `crank`, `finger_left`, `finger_right`), joint IDs (`crank`, `slide_left`, `slide_right`), display names, and the mapping to GLB node, MJCF body, USD prim path and WebSocket field. Every stage validates against it.
- **Frame and units.** Canonical frame: right-handed, Z-up, metres, kilograms, radians. CAD works in mm and converts once. glTF export converts Z-up → Y-up; a test checks it. USD sets `metersPerUnit = 1` and `upAxis = Z`.
- **Mechanism.** Crank revolute joint (0 … 1.6 rad) drives both fingers by a coupling: `slide = r_crank * (1 - cos(theta))` per finger, fingers move toward each other. MuJoCo encodes it as joint equality constraints (polynomial fit, coefficients recorded in `parts.json`). Inertia from FreeCAD solids. Collision proxies are boxes. Solver settings (timestep, solref) are recorded. Test: opening width vs crank angle at 3 poses (open, half, closed) agrees across the analytic formula, MuJoCo and the loaded GLB within 0.5 mm.
- **Milestone 1** (must pass before extras): contract → FreeCAD → Blender GLB → MuJoCo → recorded JSONL → Three.js (WebGL2) replay. Then: live FastAPI WebSocket, USD, meshopt/KTX2, WebGPU/TSL, Rapier.
- **Rapier** is browser-local only: finger colliders are kinematic, driven by the MuJoCo poses; its contacts are labelled `browser-local`.
- **USD** contains native `UsdGeom.Mesh` geometry and `UsdPhysics` joints and mass; a test reopens it with a clean reader.
- **Acceptance** has two browser profiles: forced WebGL2 and WebGPU. The report records the real backend; unavailable WebGPU is reported as `unverified`, not pass. Checks: no console errors, state arrives, slider closes gripper, joint limits, pose agreement, GLB size budget, screenshot diff with fixed camera and seed.
- **Make targets.** `make artifacts` (clean build with FreeCAD/Blender) and `make app` (uses committed `artifacts/`); `make all` = both. Nginx proxies `/ws`, `/cmd`, `/health`.
- **Licences.** `LICENSES.md` lists each shipped dependency with its SPDX id; FreeCAD/Blender are build-time only and are not shipped.
