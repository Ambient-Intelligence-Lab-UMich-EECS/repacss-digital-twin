"""Metre, Z-up part definitions shared by CAD, Blender, USD and the saved preview.

The front of a prototype points along +X. Flip the east row by half a turn.
All finish colours are linear. Detail sizes are illustrative.
"""

import math
from dataclasses import dataclass, replace

from scene import positions

U = 0.04445
# RGB, metalness, roughness, emission, alpha
FINISH = {
    "powder": (.029, .031, .034, .38, .46, 0, 1),
    "mesh": (.045, .047, .048, .48, .5, 0, 1),
    "black": (.007, .009, .012, .12, .55, 0, 1),
    "aluminium": (.4, .43, .46, .78, .41, 0, 1),
    "anodized": (.023, .025, .028, .72, .27, 0, 1),
    "steel": (.12, .063, .048, .52, .48, 0, 1),
    "cladding": (.64, .65, .64, .38, .34, 0, 1),
    "gasket": (.115, .114, .105, .01, .81, 0, 1),
    "graphite": (.082, .096, .11, .62, .32, 0, 1),
    "pipe": (.019, .02, .022, .03, .78, 0, 1),
    "smoke": (.135, .17, .21, .28, .095, 0, .24),
    "concrete": (.52, .50, .45, .035, .34, 0, 1),
    "tile": (.72, .70, .65, 0, .88, 0, 1),
    "white": (.78, .77, .74, .08, .62, 0, 1),
    "grey": (.29, .32, .35, .24, .48, 0, 1),
    "panel": (1, .96, .86, 0, .31, 5, 1),
    "strip": (1, .955, .77, 0, .25, 9, 1),
    "signal": (.012, 1, .085, .08, .2, 5, 1),
    "lcd": (.04, .58, .85, .05, .21, 1.5, 1),
    "blue": (.016, .12, .61, .02, .4, 0, 1),
    "red": (.72, .015, .012, .03, .31, 0, 1),
    "amber": (.88, .4, .018, .03, .39, 0, 1),
}


@dataclass
class Shape:
    material: str
    at: tuple
    size: tuple
    form: str = "box"  # x, y, z are cylinder axes
    arrays: tuple = ()
    path: tuple = ()

    def expanded(self):
        if not self.arrays:
            yield self
            return
        count, step = self.arrays[0]
        for i in range(count):
            at = tuple(a + i*b for a, b in zip(self.at, step))
            yield from replace(self, at=at, arrays=self.arrays[1:]).expanded()


def box(mat, x, y, z, w, d, h, form="box", arrays=()):
    return Shape(mat, (x, y, z), (w, d, h), form, arrays)


def tube(mat, diameter, *points):
    """A round service line through a sequence of tangent stations."""
    return Shape(mat, points[0], (diameter,)*3, "tube", path=points)


def port_y(i, count):
    return -.19 + i*.36/(count-1)


def equipment(kind, height):
    # The zero plane is the front bezel. Leave clearance for the door.
    h = height*U - .002
    shapes = [box("graphite", -.373, 0, h/2, .74, .465, h),
              box("black", -.003, 0, h/2, .006, .46, h-.004)]
    if kind in ("S5248-ON", "S5232-ON", "patch"):
        count = {"S5248-ON": 24, "S5232-ON": 16, "patch": 24}[kind]
        for i in range(count):
            for j in range(1 if kind == "patch" else 2):
                y, z = port_y(i, count), .012 + j*.017
                shapes += [box("aluminium", .001, y, z, .006, .014, .012),
                           box("black", .004, y, z, .002, .011, .008)]
    elif kind == "ups":
        shapes += [box("graphite", .001, 0, h/2, .010, .15, .09),
                   box("lcd", .007, 0, h/2, .005, .085, .032)]
    else:
        cols, rows = {"storage": (4, 3), "gpu": (4, 1)}.get(kind, (8, 1))
        for i in range(cols):
            for j in range(rows):
                w, size = .388/cols, .074/rows
                y, z = -.208 + w*(i+.5), .006+size*(j+.5)
                shapes += [box("graphite", .0025, y, z, .008, w-.003, size-.003),
                           box("black", .007, y, z, .003, w-.011, size-.011),
                           box("graphite", .010, y+w*.3, z, .005, .004, size-.013)]
                if kind == "gpu":
                    shapes += [box("grey", .009, y-.022+n*.009, z, .003, .002, .044)
                               for n in range(6)]
                if i % 2 == 0:
                    shapes.append(box("signal", .0095, y-w*.28, z-size*.27, .004, .003, .003))
    shapes += [box("signal", .005, .211, h*.62, .004, .006, .006),
               box("aluminium", 0, -.235, h/2, .016, .008, h-.008)]
    return shapes


def parts(layout):
    rack, cooler = layout["rack"], layout["cooler"]
    w, d, h = rack["width"], rack["depth"], rack["height"]
    # Seat intersecting details into their backing solids. Flush end caps
    # otherwise survive as independent coincident surfaces in the exports.
    proto = {"rack": [
        box("powder", 0, 0, .031, d, w-.002, .066),
        box("powder", 0, 0, h-.02, d, w-.002, .04),
        box("black", -d/2+.014, 0, h/2, .014, w-.005, h-.07),
        box("powder", -d/2+.009, 0, h/2, .014, .032, h-.06),
        box("aluminium", -d/2+.003, .026, 1.08, .006, .013, .13),
    ]}
    occupied = set()
    for position in positions(layout, "rack"):
        for item in position["elevation"]:
            start = item["u"]
            occupied.update(range(start, start + layout["equipment"][item["kind"]]["heightU"]))
    for unit in range(1, rack["units"]+1):
        if unit not in occupied:
            proto["rack"].append(box("powder", d/2-.057, 0, .065+(unit-.5)*U, .012, .472, U-.002))
    for s in (-1, 1):
        proto["rack"].extend([
            box("powder", -d/2+.010, s*(w/2-.024), h/2, .016, .04, h-.06),
            *[box("powder", -d/2+.005, s*.138, .135+j*.047, .008, .233, .009)
              for j in range(38)],
            box("powder", 0, s*(w/2-.011), h/2, d-.04, .012, h-.05),
            box("graphite", d/2-.066, s*.245, h/2, .014, .014, h-.105),
            *[box("powder", t*(d/2-.034), s*(w/2-.034), h/2, .036, .045, h-.02)
              for t in (-1, 1)]])
    # Door origin is the hinge. The two staggered arrays form a honeycomb.
    proto["rack-door"] = [
        box("powder", 0, y, h/2, .021, .049, h-.084) for y in (.027, w-.027)
    ] + [box("powder", 0, w/2, z, .017, w-.093, .067) for z in (.072, h-.072)]
    proto["rack-door"].extend([box("black", .014, w-.029, 1.02, .009, .029, .195),
                               box("aluminium", .019, w-.029, 1.05, .007, .013, .09)])
    r = .013
    pitch = math.sqrt(3)*r
    for parity in range(2):
        proto["rack-door"].append(box("mesh", 0, .058+parity*pitch/2, .112+parity*r*1.5,
                                      .0015, 2*r, 2*r, "hex",
                                      ((22, (0, pitch, 0)), (46, (0, 0, r*3)))))
    # Two independent feeds. The red bodies, collars, glands and strain
    # reliefs sit above the cabinet. Flexible leads are routed at assembly.
    proto["top"] = [box("black", -.21, -.08, .005, .14, .3, .014)]
    for y in (-.153, -.007):
        for mat, bottom, height, diameter in (
                ("red", .012, .045, .074), ("red", .057, .018, .09),
                ("red", .075, .051, .067), ("white", .126, .022, .064),
                ("graphite", .148, .02, .046), ("black", .168, .028, .031)):
            # Recess each collar 2 mm into the preceding cylinder.
            proto["top"].append(box(mat, -.21, y, bottom+height/2-.001, diameter, diameter, height+.002, "z"))
        proto["top"].append(box("red", -.171, y, .077, .018, .027, .065))
    proto["patch-leads"] = []
    # The patch panel sits two units above the switch. Centre the plugs in
    # their sockets to clear the bevels on the port frames.
    for i in range(1, 6):
        y, z = port_y(i, 24), .012
        proto["patch-leads"].extend([
            box("blue", .021, y, z-U, .004, .004, 2*U+.002, "z"),
            box("blue", .012, y, z, .022, .006, .006, "x"),
            box("blue", .012, y, z-2*U, .022, .006, .006, "x")])
    d, w, h = cooler["depth"], cooler["width"], cooler["height"]
    proto["cooler"] = [box("powder", -.018, 0, h/2-.001, d-.036, w-.002, h+.002),
                       box("black", d/2-.018, 0, h/2, .02, w-.04, h-.06),
                       box("powder", d/2-.012, 0, 1.55, .021, w-.027, .22),
                       box("graphite", d/2-.001, 0, 1.55, .005, .19, .094),
                       box("black", d/2+.002, 0, 1.55, .003, .175, .08),
                       box("lcd", d/2+.004, -.019, 1.55, .003, .082, .035),
                       box("signal", d/2+.004, -.076, 1.55, .003, .004, .018),
                       box("black", -d/2, 0, h/2, .005, w-.045, h-.18),
                       box("graphite", -d/2-.0045, 0, h/2, .011, .014, h-.17)]
    for i in range(3):
        proto["cooler"].append(box("grey", d/2+.004, .04+i*.016, 1.55, .003, .01, .012))
    for i in range(40):
        proto["cooler"].append(box("powder", -d/2-.004, 0, .118+i*.045, .005, w-.05, .008))
    for i in range(5):
        z = .18+i*.27
        proto["cooler"].extend([
            box("graphite", d/2-.009, 0, z, .008, .245, .245, "x"),
            box("black", d/2-.0045, 0, z, .004, .209, .209, "x"),
            box("powder", d/2-.002, 0, z, .004, .053, .053, "x")])
        for j in range(12):
            proto["cooler"].append(box("powder", d/2, 0, z+(j-5.5)*.018, .002, .25, .004))
    width = layout["pod"]["aisle"]/2
    top = layout["pod"]["roof"]["at"][2]-.03
    # Leave running clearance at the centre seam, header and floor.
    proto["leaf"] = [box("smoke", 0, 0, top/2, width-.05, .01, top-.072)]
    for s in (-1, 1):
        proto["leaf"].extend([
            box("anodized", s*(width/2-.015), 0, top/2, .027, .04, top-.008),
            box("black", s*(width/2-.03), 0, top/2, .005, .018, top-.078),
            box("anodized", 0, 0, top/2+s*(top/2-.022), width-.052, .036, .039),
            box("anodized", width/2-.07, s*.051, 1.04, .017, .017, .26),
            box("graphite", width/2-.07, 0, 1.04+s*.108, .013, .103, .017)])
    proto["portal"] = [box("anodized", 0, 0, top+.044, width*4, .094, .084),
                       box("graphite", 0, 0, top+.009, width*4-.008, .102, .011)]
    for s in (-1, 1):
        proto["portal"].append(box("anodized", s*(width+.023), -.03, top/2+.002, .046, .018, top+.008))
    for kind, spec in layout["equipment"].items():
        proto[kind] = equipment(kind, spec["heightU"])
    return proto


def fixture_shapes(f, ceiling):
    w, d, h = f["size"]
    kind = f["kind"]
    if kind == "tray":
        rise = ceiling-f["at"][2]
        hangers = ((4, (0, (d-.3)/3, 0)),)
        shapes = [box("graphite", 0, .07-d/2, -.04, w-.008, .032, .016,
                      arrays=((25, (0, (d-.14)/24, 0)),)),
                  box("aluminium", 0, .15-d/2, -.062, w+.12, .032, .032, arrays=hangers)]
        for s in (-1, 1):
            shapes += [box("powder", s*(w/2-.005), 0, 0, .01, d, h),
                       box("graphite", s*(w/2-.016), 0, (h-.004)/2, .028, d-.008, .008),
                       box("aluminium", s*(w/2+.037), .15-d/2, (rise-.07)/2, .012, .012, rise+.09,
                           "z", hangers)]
        for x, mat, count in [(-.16, "black", 5), (.065, "blue", 3)]:
            for z, n in ((-.018, count), (.003, count-1)):
                shapes.append(box(mat, x+(.012 if n < count else 0), 0, z, .023, d, .023, "y",
                                  ((n, (.024, 0, 0)),)))
            shapes.append(box("graphite", x+.012*(count-1), .11-d/2, -.008, .024*count+.006, .012, .044,
                              arrays=((9, (0, (d-.22)/8, 0)),)))
        return shapes
    if kind == "pipe":
        rise = ceiling-f["at"][2]
        hangers = ((4, (0, (d-.6)/3, 0)),)
        return [box("pipe", 0, 0, 0, w, d, h, "y"),
                box("aluminium", 0, .3-d/2, 0, w+.008, .022, h+.008, "y", hangers),
                box("aluminium", 0, .3-d/2, (rise+.01)/2, .012, .012, rise+.01, "z", hangers),
                box("graphite", 0, d/2, 0, w+.01, .032, h+.01, "y"),
                tube("pipe", w, (0, -d/2, 0), (0, -d/2-.06, .012), (0, -d/2-.11, .047),
                     (0, -d/2-.14, .098), (0, -d/2-.15, .15), (0, -d/2-.15, rise+.01)),
                box("graphite", 0, -d/2-.15, rise-.006, .136, .136, .028, "z")]
    if kind == "roll-up":
        return [box("grey", 0, .010, .002, w, d-.052, h-.008),
                box("cladding", 0, .012-d/2, -h/2+h/80, w, .024, h/40-.005, arrays=((40, (0, 0, h/40)),)),
                box("graphite", 0, -d/2, .025-h/2, w-.012, .022, .054),
                box("anodized", -w/2, 0, 0, .074, d+.04, h+.008, arrays=((2, (w, 0, 0)),)),
                box("grey", 0, -.08, h/2+.13, w+.22, .27, .27, "x")]
    if kind == "tank":
        return [box("white", 0, 0, .003, w, d, h-.006, "z"),
                box("grey", 0, 0, -h/2+.024, w+.015, d+.015, .052, "z"),
                box("white", 0, 0, h/2, .94, .94, .042, "z"),
                box("white", 0, 0, h/2+.03, .43, .43, .07, "z"),
                box("black", 0, 0, h/2+.075, .22, .22, .035, "z"),
                box("aluminium", 0, 0, h/2-.043, w+.006, d+.006, .012, "z"),
                box("blue", 0, .31, h/2+.046, .073, .073, .104, "z")]
    if kind == "filters":
        shapes = [box("aluminium", 0, 0, h/2, w, .046, .046, "x"),
                  box("grey", 0, .09, h/2-.06, w, .16, .014)]
        for x in (-.19, .19):
            shapes.extend([box("blue", x, 0, 0, .143, .143, h-.032, "z"),
                           box("black", x, 0, h/2, .17, .17, .057, "z"),
                           box("blue", x, 0, h/2-.042, .164, .164, .031, "z"),
                           box("blue", x, 0, .019-h/2, .129, .129, .038, "z")])
        return shapes
    if kind == "fire-alarm":
        return [box("red", 0, .002, 0, w, d+.004, h), box("black", 0, -d/2, .06, w*.68, .01, .09),
                box("signal", -.11, -d/2-.006, .06, .012, .006, .01),
                box("white", 0, -d/2, -.07, w*.53, .004, .034)]
    finish = "white" if kind == "cabinet" else "grey"
    rise = ceiling-f["at"][2]-h/2
    shapes = [box(finish, -.009, 0, .003, w-.03, d, h-.006),
              box("graphite", w/2-.023, 0, 0, .006, d-.018, h-.014),
              box("graphite", .01, 0, .044-h/2, w-.01, d-.012, .092),
              box("aluminium", -.086, -.21, (h+rise)/2, .045, .045, rise+.02, "z",
                  ((3, (0, .114, 0)),))]
    for side in (-1, 1):
        y = side*d/4
        shapes += [box(finish, w/2-.011, y, .048, .022, d/2-.013, h-.12),
                   box("graphite", w/2, y, .55, .015, d*.29, .13),
                   box("black", w/2+.01, y, .55, .012, .093, .086),
                   box("white", w/2+.007, y-.079, .55, .004, .043, .061),
                   box("black", w/2, .049*side, 0, .036, .025, .19),
                   box("amber", w/2+.002, y, .33, .006, .093, .039),
                   box("graphite", w/2, y, -.75, .004, .28, .006, arrays=((7, (0, 0, .016)),))]
    return shapes


def wall(span, height, along_x):
    """Centre each wall on the inside face. Local depth points outwards."""
    def panel(mat, x, y, z, w, d, h, count=1, step=0):
        offsets = (step, 0, 0) if along_x else (0, -step, 0)
        shape = (x, y, z, w, d, h) if along_x else (y, -x, z, d, w, h)
        return box(mat, *shape, arrays=((count, offsets),) if count > 1 else ())

    seam = height*.64
    ribs = round(span/.105)
    pitch = span/ribs
    # End walls cover the corners. Stop the side trim inside those returns,
    # and bury each trim's back face a different depth in the wall.
    trim = span - (.008 if along_x else .14)
    posts = span - (.16 if along_x else .28)
    return [
        panel("white", 0, .06, height/2-.01, span+.24 if along_x else span-.004, .12, height),
        panel("gasket", 0, -.005, .05, trim, .014, .104),
        panel("cladding", 0, -.003, (height+seam)/2-.01, trim, .010, height-seam-.02),
        panel("cladding", (pitch-span)/2, -.015, (height+seam)/2-.01,
              .027, .019, height-seam-.008, ribs, pitch),
        panel("steel", 0, -.018, seam, trim-.008, .048, .071),
        panel("steel", 0, -.02, height-.063, trim-.008, .052, .114),
        panel("steel", -posts/2, -.02, height/2-.008, .113, .06, height-.008, 4, posts/3),
        panel("aluminium", 0, -.05, 2.177, trim, .026, .029),
        panel("grey", .59-span/2, -.009, 1.04, .094, .022, .132, 5, (span-1.18)/4),
        panel("black", .59-span/2, -.021, 1.04, .048, .006, .078, 5, (span-1.18)/4),
    ]


def roof(pod, rack_height):
    width, length, thickness = pod["roof"]["size"]
    skirt = pod["roof"]["at"][2]-rack_height
    bays = 14
    pitch = length/bays
    rungs = ((bays+1, (0, pitch, 0)),)
    glass = ((bays, (0, pitch, 0)),)
    shapes = [
        box("anodized", 0, -length/2, 0, width-.008, .037, thickness, arrays=rungs),
        box("anodized", .21, 0, -.006, .033, length, thickness),
        box("smoke", 0, (pitch-length)/2, thickness/2, width-.036, pitch-.022, .009, arrays=glass),
        # Long ribs on the upper surface of the translucent panels.
        box("cladding", .02-width/2, 0, thickness/2+.004, .0016, length-.012, .004,
            arrays=((59, ((width-.04)/58, 0, 0)),)),
    ]
    for s in (-1, 1):
        edge = s*width/2
        shapes += [
            box("smoke", edge, (pitch-length)/2, -skirt/2, .012, pitch-.016, skirt-.02, arrays=glass),
            box("anodized", edge, -length/2, -skirt/2, .033, .025, skirt-.008, arrays=rungs),
            box("anodized", edge, 0, -.005, .051, length, thickness+.024),
            box("anodized", edge, 0, .011-skirt, .047, length, .026),
            box("aluminium", edge-s*.029, 0, -.041, .034, length-.008, .024),
            box("panel", edge-s*.036, 0, -.055, .022, length-.016, .012),
            box("strip", edge-s*.048, .025-length/2, -.055, .008, .031, .016,
                arrays=((126, (0, .05, 0)),)),
        ]
    return shapes


def assembly(layout):
    proto = parts(layout)
    instances = []

    def add(key, part, at, flip=False, layer="equipment", **meta):
        instances.append(dict(id=key, part=part, at=at, flip=flip, layer=layer, **meta))

    w, d, h = layout["room"]["size"]
    # Extend the slab under the wall returns, including after float32 rotation.
    proto["floor"] = [box("concrete", 0, 0, -.05, w+.01, d+.01, .1)]
    add("room", "floor", (0, 0, 0))
    # Keep the concrete a single textured primitive. Stagger the inlays in
    # depth so their top and bottom faces stay distinct at every crossing.
    proto["joints"] = [
        box("gasket", -w/2+2, 0, -.002, .004, d-.03, .007, arrays=((4, (2, 0, 0)),)),
        box("gasket", 0, -d/2+2.4, -.0005, w-.04, .004, .007, arrays=((4, (0, 2.4, 0)),)),
    ]
    add("JOINTS", "joints", (0, 0, 0))
    proto["end-wall"] = wall(w, h, True)
    proto["side-wall"] = wall(d, h, False)
    for s in (-1, 1):
        # Individual walls let the orbit camera cut away only the near side.
        for name, part, at in (("N" if s > 0 else "S", "end-wall", (0, s*d/2, 0)),
                               ("E" if s > 0 else "W", "side-wall", (s*w/2, 0, 0))):
            add("WALL-"+name, part, at, s < 0, "wall")
    nx, ny = round(w/.6), round(d/.6)
    tx, ty = w/nx, d/ny
    led = min(tx, ty)-.043
    lights = ((4, (4*tx, 0, 0)), (5, (0, 4*ty, 0)))
    proto["ceiling"] = [
        box("grey", 0, 0, .034, w, d, .03),
        box("tile", (tx-w)/2, (ty-d)/2, .012, tx-.012, ty-.012, .024,
            arrays=((nx, (tx, 0, 0)), (ny, (0, ty, 0)))),
        box("aluminium", -w/2, 0, 0, .014, d-.03, .008, arrays=((nx+1, (tx, 0, 0)),)),
        box("aluminium", 0, -d/2, .002, w-.03, .014, .008, arrays=((ny+1, (0, ty, 0)),)),
        box("white", tx*2.5-w/2, ty*2.5-d/2, -.005, led+.024, led+.024, .014, arrays=lights),
        box("panel", tx*2.5-w/2, ty*2.5-d/2, -.013, led, led, .009, arrays=lights),
    ]
    add("CEILING", "ceiling", (0, 0, h), layer="shell")
    pod = layout["pod"]
    width = pod["aisle"]
    proto["roof"] = roof(pod, layout["rack"]["height"])
    add(pod["id"], "roof", pod["roof"]["at"], layer="overhead")
    for door in pod["doors"]:
        _, y, _ = door["at"]
        add(door["id"], "portal", door["at"])
        for s in (-1, 1):
            add(door["id"]+("-L" if s < 0 else "-R"), "leaf", (s*width/4, y, 0),
                s > 0, "sliding", parent=door["id"])
    for f in layout["fixtures"]:
        kind = f["kind"]
        proto[kind] = fixture_shapes(f, h)
        add(f["id"], kind, f["at"], layer="overhead" if kind in ("pipe", "tray") else "equipment")
    fixtures = {f["kind"]: f for f in layout["fixtures"]}
    fx, fy, fz = fixtures["filters"]["at"]
    tx, ty, tz = fixtures["tank"]["at"]
    high = fz+fixtures["filters"]["size"][2]/2
    proto["water-link"] = [tube("blue", .034, (tx, ty+.31, tz+fixtures["tank"]["size"][2]/2+.09),
                                 (tx, ty+.31, high-.1), (tx+.02, ty+.31, high-.037),
                                 (tx+.073, ty+.31, high), (fx+.39, ty+.31, high),
                                 (fx+.44, ty+.375, high), (fx+.44, fy-.05, high),
                                 (fx+.4, fy, high), (fx+.34, fy, high))]
    add("WATER-LINK", "water-link", (0, 0, 0))
    tray = fixtures["tray"]
    rise = tray["at"][2]-layout["rack"]["height"]
    reach = abs(positions(layout, "rack")[0]["at"][0])-abs(tray["at"][0])
    proto["whips"] = []
    for y in (-.153, -.007):
        proto["whips"].append(tube(
            "black", .022, (-.21, y, .192), (-.21, y, .235), (-.19, y, .284),
            (-.14, y, .32), (reach-.1, y, .32), (reach-.035, y, .344), (reach, y, .39),
            (reach, y, rise+.016), (reach-.016, y, rise+.056), (reach-.055, y, rise+.072),
            (reach-.092, y, rise+.056), (reach-.111, y, rise+.017), (reach-.111, y, rise+.005)))
    # A pair of rigid conduits crosses the south portal between the tray ends.
    span = abs(tray["at"][0])
    proto["bridge"] = [
        tube("aluminium", .046, (-span, y, 0), (-span, y, .106), (.015-span, y, .16),
             (.056-span, y, .2), (.11-span, y, .216), (span-.11, y, .216),
             (span-.056, y, .2), (span-.015, y, .16), (span, y, .106), (span, y, 0))
        for y in (0, .078)
    ]
    add("TRAY-BRIDGE", "bridge", (0, -tray["size"][1]/2+.059, tray["at"][2]), layer="overhead")
    for p in positions(layout):
        x, y, _ = p["at"]
        flip, s = x > 0, -1 if x > 0 else 1
        key = p["id"]
        add(key, p["kind"], p["at"], flip, source=p["source"])
        if p["kind"] == "cooler":
            for f in layout["fixtures"]:
                if f["kind"] == "pipe" and x*f["at"][0] > 0:
                    px, _, pz = f["at"]
                    height = pz-layout["cooler"]["height"]
                    # A branch off each insulated main bends towards its cooler.
                    proto["riser"] = [
                        box("pipe", 0, 0, 0, .102, .105, .102, "y"),
                        tube("pipe", .071, (0, 0, 0), (0, 0, -.081), (.012, 0, -.123),
                             (.041, 0, -.152), (.119, 0, -.197), (.148, 0, -.226),
                             (.16, 0, -.268), (.16, 0, .008-height)),
                        box("aluminium", .16, 0, -.29, .079, .079, .019, "z"),
                        box("aluminium", .16, 0, .12-height, .079, .079, .019, "z"),
                        box("graphite", .16, 0, .021-height, .093, .093, .050, "z"),
                    ]
                    offset = .065 if f["id"].startswith("SUPPLY") else -.065
                    add(key+"-"+f["id"], "riser", (px, y+offset, pz), flip, "overhead", parent=key)
            continue
        add(key+"-door", "rack-door", (x+s*(layout["rack"]["depth"]/2-.014),
            y-s*layout["rack"]["width"]/2, 0), flip, "hinged", parent=key)
        for part in ("top", "whips"):
            add(key+"-"+part, part, (x, y, layout["rack"]["height"]), flip, "overhead", parent=key)
        for n in p["elevation"]:
            at = (x+s*(layout["rack"]["depth"]/2-.048), y, .065+(n["u"]-1)*U)
            add(n["id"], n["kind"], at, flip, parent=key, u=n["u"], source=n["source"])
            if n["kind"] == "patch":
                add(key+"-leads", "patch-leads", at, flip, parent=key)
    return proto, instances
