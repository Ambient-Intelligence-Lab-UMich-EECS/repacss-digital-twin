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

## Published facts (use these for rack contents)

Sources: REPACSS user guide, architecture page <https://nsfcac.github.io/repacss-user-guide/understanding/repacss-system/architecture.html>; ACCESS resource pages <https://support.access-ci.org/documentation/resources/repaccs-cpu>, <https://support.access-ci.org/documentation/resources/repacss-gpu>.

- 110 CPU nodes, each 2 × AMD EPYC 9754 (256 cores per node).
- 8 GPU nodes, each 4 × NVIDIA H100 NVL 94 GB, 2 × Intel Xeon Gold 6448Y, 512 GB RAM, 2 × ConnectX-7 NDR 200 Gb/s.
- 9 storage nodes, ~2.94 PB in total.
- Ethernet: Dell PowerSwitch S5248-ON and S5232-ON, 25 Gb/s per node.
- Site: Texas Tech Reese National Security Complex (RNSC); designed for variable (renewable) energy.
- Not published (estimate from photos and mark as estimate in the UI): rack count, rack model, server chassis model, cooling unit model, room size.

## Quality requirements (Brian, 2026-12-17, quoted): "交互 UI 风格要有设计 本身的twin要准确 真实 专业"

- **Accurate:** rack elevations hold the real node counts above (CPU 1U/2U, GPU 2U, storage, switches, patch panels, UPS at the bottom), in a plausible rack plan. Every number that is an estimate has a `source: "estimate-photo"` field, every published number has `source: <url>`; the UI shows which is which.
- **Realistic:** PBR materials matched to the photos (powder-coated black steel with hex perforation, smoked glass, brushed aluminium frames, sealed concrete, drop-ceiling tiles, LED panels, insulated black pipe), baked lighting (Cycles lightmap/AO) plus real-time reflections, server front panels with emissive status LEDs, cable trays with cables. Target: a screenshot from the same position as a reference photo looks like the photo (acceptance compares edges/layout with OpenCV, not pixel colour).
- **Professional, designed UI:** a real visual system (not default controls): dark operations-console style, one typeface pair, consistent spacing scale, a rack inspector panel (elevation diagram U by U, node list, live temp/power sparklines), a floor-plan minimap with the user position, metric overlay legend (inlet temp, power, utilisation), alerts list, walk/orbit/plan view switch, keyboard help. Use the frontend-design approach; no emoji, no generic gradients.

## Research round 1 (Codex web search + owner checks, 2026-12-17)

Checked by the owner: official facility page <https://www.repacss.org/resources/> states "All nodes are housed in 2U rack-mounted chassis with redundant power supplies". Delivery photos (`refs/repacss/delivery_sheet.jpg`, gallery <https://www.repacss.org/gallery/equipment-delivery/>) show **Schneider Electric** cartons, racks that arrive pre-populated and cabled, an in-row cooler with its coil open (IMG_7493/7494), and a grey Schneider-style power cabinet (IMG_7507/7508). The building is a metal hangar (GLEAMM, Reese).

| Item | Value for the model | Status | Source |
|---|---|---|---|
| Nodes | 110 CPU + 8 GPU + 9 storage + 3 login = 130, all 2U | confirmed | repacss.org/resources, guide architecture page |
| Server rack space | 260U before switches/UPS | inferred (130 × 2U) | same |
| Rack | APC NetShelter SX 42U, 1991 × 600 × 1200 mm (AR3300) | inferred: Schneider cartons + photo look; model not confirmed | <https://shop.se.com/pro/us/en/product/apc-netshelter-sx-server-rack-enclosure-42u-black-1991h-x-600w-x-1200d-mm/> |
| In-row cooler | APC InRow RC chilled water ACRC301S, 1991 × 300 × 1095 mm | inferred: Schneider + photos; model not confirmed | <https://www.mouser.com/datasheet/3/187/6/ACRC301S_document.pdf> |
| Containment | Schneider EcoAisle, 1200 mm aisle | inferred | <https://download.se.com/files?p_Doc_Ref=990-5222_EN> |
| CPU server look | 2U AMD EPYC 9754 chassis (vendor not confirmed; Dell switches suggest Dell PowerEdge R7625-class) | inferred | — |
| GPU server look | 2U, 4 × double-width GPU (Dell R760xa class) | inferred | Dell R760xa spec |
| Site power | GLEAMM: 150 kW PV, 900 kW wind interconnect, 500 kW diesel, 48 kW battery | confirmed for the site, not REPACSS load | <https://www.depts.ttu.edu/research/energy-institute/grid-integration-resilience.php> |
| Rack count, room size, kW per rack, floor plan | unknown | not found | — |
| Lead for real power data | PEARC 2026 "Power-Centric Observability for HPC Systems ... on REPACSS" | full text not opened | <https://dblp.uni-trier.de/rec/conf/xsede/ZhaoLNSC26.html> |
