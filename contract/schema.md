# Gripper contract v1

Keep the order and IDs in `parts.json`. Map each ID to one glTF node, one MJCF
body and one USD path. The base is fixed. Each other part has one joint to
the base. The joint ID identifies the MJCF joint and USD joint. Use `field`
for its state key. Display names can change.

All vectors use a right-handed Z-up frame. Use metres, kg, radians and seconds.
The part origin is the world pivot at zero. All solid and collision centres,
vertices and centres of mass are relative to this pivot. Box sizes are full
extents. Cylinders point along Z. STEP uses mm. The binary STL stores metres.
glTF maps (x,y,z) to (x,z,-y). Its extras retain the SI Z-up values. USD
revolute limits use degrees as the USD schema requires.

A solid has a material key. Each material gives linear R, G, B, metallic and
roughness values. These are finishes. Use the part density in kg/m³ for
all its solids. The fallback mass properties use sums of the same uniform
solids. Inertia is about the centre of mass in kg m². Store the tensor as
`xx yy zz xy xz yz`. CAD replaces mass, com and inertia as one set.
`parts_cad.json` also gives the contract SHA-256, frame, SHA-256 of each STL,
and triangle count for each solid in STL order. Rebuild the CAD set if the contract changes.

A target is a crank angle from 0 to 1.6 rad. Both slides have positive travel.
Multiply travel by the signed joint axis. Travel is r × (1 − cos θ).
The five coefficients in ascending order fit travel in metres. The fit uses
5000 equally spaced angles, zero initial slope and exact end points. Fit
the quadratic and cubic terms by least squares. Solve for the quartic term
at the upper limit. If the radius changes, scale the coefficients and both
travel limits. Update the crank pin centre and the fallback mass properties.

A state has `t` in seconds, `joints` with `crank`, `left` and `right`,
a list of MuJoCo `contacts`, and `source` (`mujoco` or `replay`). Contact
depths are in metres. Replay repeats the same sample sequence. Browser
contacts stay local and do not enter this stream.
