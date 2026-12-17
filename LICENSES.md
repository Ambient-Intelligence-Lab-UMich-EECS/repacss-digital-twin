# Dependency licences

The offline ZIP contains the web client, the GLB, the replay and licence
texts. It has no server or build programs. The gripper uses local geometry.
The table uses the identifiers in the installed packages and lockfiles.

## Web distribution

| Package or component | SPDX identifier |
| --- | --- |
| react, react-dom, scheduler | MIT |
| three, including GLTFLoader, KTX2Loader, TSL and the renderer | MIT |
| three-mesh-bvh | MIT |
| meshoptimizer | MIT |
| @dimforge/rapier3d-compat, including its WASM module | Apache-2.0 |
| Basis Universal transcoder from three | Apache-2.0 |
| ktx-parse | MIT |
| Zstandard decoder in the Three.js loader | BSD-3-Clause |

See `licenses/` in the distribution. The Rapier file contains the Apache
2.0 terms. The Three.js Basis README identifies the same licence for the
transcoder. Keep these notices with copies of the client.

## Live service

Install the server separately. Keep the licence files of the Python
distributions, including notices for the native libraries in each wheel.

| Package | SPDX identifier |
| --- | --- |
| mujoco, mujoco-core, mujoco-studio, mujoco-studio-wasm | Apache-2.0 |
| numpy | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| glfw | MIT |
| PyOpenGL | BSD-3-Clause |
| fastapi, anyio, annotated-doc, annotated-types | MIT |
| starlette, uvicorn, click, websockets | BSD-3-Clause |
| h11, httptools, watchfiles, uvloop, PyYAML | MIT |
| python-dotenv, idna | BSD-3-Clause |
| pydantic, pydantic-core, typing-inspection | MIT |
| typing-extensions | PSF-2.0 |
| opentelemetry-api | Apache-2.0 |
| Nginx (installed by the site) | BSD-2-Clause |

## Build and test tools

FreeCAD and Blender run only at build time. Neither program ships with
the client or the server. Keep their code and plug-ins out of the ZIP.

| Tool | SPDX identifier |
| --- | --- |
| FreeCAD | LGPL-2.0-or-later |
| Blender | GPL-3.0-or-later |
| usd-core | LicenseRef-TOST-1.0 |
| @gltf-transform/core, extensions, functions, cli | MIT |
| Vite, @vitejs/plugin-react, oxlint | MIT |
| TypeScript | Apache-2.0 |
| pytest | MIT |
| httpx, httpcore | BSD-3-Clause |
| Playwright, opencv-python-headless | Apache-2.0 |

The usd-core wheel names its licence `LicenseRef-TOST-1.0`. See its
`LICENSE.txt` for the terms. The optional toktx encoder is an external
build tool. The build does not distribute it.
