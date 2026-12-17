# REPACSS hall layout

Use `scene/layout.json` as the placement record. Use the right-handed
Z-up frame. Lengths are in metres. The origin is on the floor at the
centre of the aisle. North is +Y. A point [x, y, z] maps to [x, z, −y]
in glTF and Three.js. STEP uses mm. The binary STL and USD files use metres.

## Evidence

Put `source` on the same object as each number or numeric vector.
Use `estimate-photo` for estimated quantities and placement. Use a URL
for a published value. A catalogue URL gives the dimensions of the
specified product. The `inferred` status on the rack, cooler and pod means
the product choice is uncertain. Keep this status when you use the dimensions.

| Record | Meaning |
| --- | --- |
| `inventory` | Published system counts by node type |
| `equipment[kind]` | Chassis height in U and its evidence. The node spec has its own source. |
| `serverSpace` | Derived sum of server U. Exclude switches, patch panels and UPS units. |
| `network` | Published Ethernet rate and switch families |
| `site` | GLEAMM site capacities. The hall load is unknown. |
| `room.size`, `fixtures` | Estimated XYZ dimensions. Each fixture uses its centre as the origin. |
| `camera` | Estimated eye and aim points, and vertical field of view in degrees |

## Identity and placement

Keep each `id` unique in the layout and the plug-in files. Keep IDs stable
when you move an item. The API, viewer, GLB and USD use these IDs.
Use `room` and `POD-1` as the location IDs. The door IDs are `D-S` and
`D-N`. Each leaf slides out by half of the aisle width. The roof and
the fixtures use centre positions. The door frames start at floor level.

Each `rows[].positions[]` record gives a cabinet base centre in `at`.
Row A faces +X. Row B faces −X. Depth is along X. Width is along Y.
The cabinet `kind` selects `rack` or `cooler`. Each rack has an `elevation`.
The lowest occupied U of an item is `u`. Read the height from
`equipment[item.kind].heightU`. Start at U1 at the bottom. Keep each
interval within U1 to U42. Leave unused U empty. Do not overlap intervals.
The placement of a 2U node is an estimate. Its height is published.

The GLB has one node per movable door. For each batch, use the entry
in `extras.ids` at the GPU instance index. Read the rack ID and the first
occupied U at the same index in `extras.parents` and `extras.units`
for equipment batches. In USD, use the `id` custom
data to recover the original ID from an escaped prim name. For each
node, `parent` identifies the rack, `u` gives its location, and
`heightU` gives its height. The layout SHA-256 binds the exports to the file.

## Mounts and plug-ins

A mount has an `id`, a `kind`, a `parent`, a world position `at` and a
`source`. Use `rack-top` or `rack-door` with a rack ID. Use `aisle-ceiling`
with the pod ID. Use `floor-grid` with the room ID. Add a floor mount
at a free position to place a cart. Keep its footprint clear of the aisle.

Add a JSON file to `scene/plugins/`. Set `id`, `type`, `label`, and
`mount`. Include a source for dimensions. Restart the server and run
`make hall-app`. The server reads all manifests at startup. Vite includes
the same files at build time. A plug-in needs no executable code in the
manifest. The mounted objects are live viewer content.

| Type | Fields | Example |
| --- | --- | --- |
| `sensor` | Set `metric` to `inletC`, `outletC`, `powerKW` or `utilisation`. Set `racks` to a list of rack IDs. Set `pitch` to the spacing in metres. Each diode uses one rack. | [Temperature strip](plugins/inlet.json) |
| `robot` | Set `deck` to the cart height. Set `asset` and `replay` to file names in `artifacts/`. Set `stream` to a same-site WebSocket path. Use a floor mount. | [Gripper cart](plugins/gripper.json) |

For the gripper, set `joints` to `contract/parts.json`. Use `command` for
the same-site POST path. Omit it for read-only motion. Each controlled
gripper needs its own stream and command path. Keep `/ws/state` and `/cmd`
together for the supplied cart. For an additional gripper, set `stream`
to `/ws/robots/{id}` and `command` to `/api/robots/{id}/cmd`. Substitute
the plug-in ID in both paths. See the [second cart example](../docs/ARCHITECTURE.md#add-a-gripper-cart).
Each cart uses MuJoCo joint data and a separate Rapier drop test.
For another robot, use a list of bindings in `joints`. Each binding gives
a GLB `node`, a unit `axis` in the Z-up frame, a `type` of `hinge` or
`slide`, and a `field` in the incoming `joints` object. Keep the GLB pivot
at the joint origin. Use metres for slides and radians for hinges. Supply
a matching MuJoCo feed and a JSONL recording. Set `hz` if the feed differs
from the gripper rate. Frame times start at one period. Use a fresh local
file name for each new asset. A new mechanism needs its own physics model.
