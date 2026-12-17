# Handoff: REPACSS data hall twin (2026-12-17)

Use this file to continue the work in Codex or in a new Claude session.

## State

- Repo: `~/Downloads/dt-pipeline` (local git, branch `main`, no remote; ask Brian before a push).
- Read first: `SUBJECT.md` (facts and their sources, quality requirements), `PLAN.md` (stages), `README.md`.
- Done and verified on the Mac: `make hall-artifacts hall-app` (FreeCAD 26.3 + Blender 5.3.1), pytest 37 passed, acceptance with WebGL2 and real WebGPU profiles.
- Done: Codex round 2 (brief `.agentctx/briefs/hall-round2.md`): fix the 12 findings in `.agentctx/briefs/review-hall-findings.md`, more realism for room/pod/roof, `docs/ARCHITECTURE.md`.

## Next steps (round 2 is verified: pytest 47 passed, acceptance WebGL2 + WebGPU pass, photo structural F1 0.35 / 0.38 vs threshold 0.33)

1. Check the round-2 result: run
   `PATH=/Applications/FreeCAD.app/Contents/Resources/bin:$PATH make hall-artifacts hall-app`,
   `.venv/bin/python -m pytest -q`,
   `.venv/bin/python acceptance/run_acceptance.py --update-goldens` (a browser runs here, so the Codex sandbox cannot run it).
2. Look at `build/asset/hall_render.png` and a UI screenshot against `refs/repacss/enclosure_sheet.jpg`.
3. Get a code review of the round-2 diff, fix, commit.
4. Open items for Brian: a floor plan or the real rack count; the PEARC 2026 REPACSS power paper (ACM full text) for real power data; where to push the repo.

## Traps found

- FreeCAD reads files as ASCII unless the locale is UTF-8: the Makefile exports `PYTHONUTF8=1` and `LC_ALL=en_US.UTF-8`.
- `test a -nt b` fails in the same second: the Makefile sleeps 1 s after `touch`.
- Blender 5.3 Principled BSDF socket is `Anisotropic`, not `Anisotropic IOR Level`.
- Headless Chromium without GPU flags runs the hall at 1 fps, and the viewer used to fall back to replay for ever.
- `toktx` has no Homebrew formula: KTX2 uses the npm package `ktx2-encoder` (Basis WASM).

## Claude artifact copy (2026-12-17)

- Link: https://claude.ai/artifact/A9y6Ut3fwA5SgJ6FhT2wUQ (slug 4a22c47e-d8b4-496f-a0e6-a89702b6e195), private to Brian, replay mode (no FastAPI).
- Build: `.venv/bin/python deploy/make_artifact.py`, then by hand: rename `*.jsonl` to `*.txt` (the artifact host does not serve .jsonl or .glb), upload the two GLBs with upload_asset (needs the `assets` capability), and patch the bundle to load `/_blob/<id>` for them. Automate this step next time.
