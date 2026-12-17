# Demo subject: REPACSS data hall (Brian, 2026-12-17)

Brian's request, quoted: "https://www.repacss.org/gallery/enclosure-installation/ https://www.repacss.org/gallery/rack-assembly/ 给这个整个3D digital twin出来？最好能自己探索，然后后面我可以往里面放sensor和robot".

Reference photos (26) are in `refs/repacss/` (git-ignored, reference only, do not ship them: they are not ours). Contact sheets: `refs/repacss/enclosure_sheet.jpg`, `refs/repacss/rack_sheet.jpg`.

## What the photos show (estimates, not measured)

- Room: industrial hall, white walls, drop ceiling with square LED panels, sealed grey concrete floor, a roll-up door, grey electrical panels and a white electrical cabinet on one wall, a fire alarm panel, a white cylindrical water tank (~1 m dia, ~1.5 m high) with blue cartridge filters on the wall.
- Containment pod: two facing rows of black racks with a closed aisle between them (aisle ~1.2 m). Each row ~10 cabinets. Smoked-glass panels in black aluminium frames close the two ends (sliding doors) and the top-front sides; a black steel ladder-frame roof over the aisle with LED strip lights inside.
- Racks: black 42U–48U cabinets, ~0.6 m wide, ~1.2 m deep, ~2.2 m high, perforated front doors, some with green LED server lights. Some cabinets are wider in-row cooling units (~0.3–0.6 m) with fans. Red IEC 60309 power plugs and black power whips on top of each rack.
- Overhead: cable trays (ladder type) above the racks, black insulated chilled-water pipes with bends going down into the in-row coolers, grey electrical conduit.
- Inside a rack: 1U/2U servers, network switches, blue patch cables, an APC UPS at the bottom.

## Twin requirements

- Explorable: first-person walk (WASD + mouse look, collision with walls/racks) and orbit/fly view; open the pod doors; click a rack to see its info.
- Extensible: a `scene/layout.json` holds rooms, rows, racks (ids like `R-A01`), and **mount points**. Sensors and robots are added later as plug-ins attached to mount points or floor positions, without changing the core code.
- Live data: FastAPI WebSocket streams simulated per-rack inlet/outlet temperature, power (kW), and door state; the viewer colours racks by a selected metric.
- Robots: MuJoCo stays the physics source of truth for robots. The gripper from the first plan is the first example robot plug-in.
