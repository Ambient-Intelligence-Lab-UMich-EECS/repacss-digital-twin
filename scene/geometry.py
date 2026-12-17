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
    "powder": (.026, .031, .038, .54, .42, 0, 1),
    "mesh": (.036, .041, .048, .62, .4, 0, 1),
    "black": (.007, .009, .012, .12, .55, 0, 1),
    "aluminium": (.45, .49, .52, .86, .31, 0, 1),
    "graphite": (.082, .096, .11, .62, .32, 0, 1),
    "pipe": (.019, .02, .022, .03, .78, 0, 1),
    "smoke": (.16, .21, .27, .22, .13, 0, .32),
    "concrete": (.47, .445, .395, .06, .39, 0, 1),
    "tile": (.72, .70, .65, 0, .88, 0, 1),
    "white": (.78, .77, .74, .08, .62, 0, 1),
    "grey": (.29, .32, .35, .24, .48, 0, 1),
    "panel": (1, .93, .79, 0, .31, 4, 1),
    "signal": (.06, 1, .24, .08, .2, 4, 1),
    "lcd": (.04, .58, .85, .05, .21, 1.5, 1),
    "blue": (.016, .12, .61, .02, .4, 0, 1),
    "red": (.56, .02, .018, .05, .38, 0, 1),
}


@dataclass
class Shape:
    material: str
    at: tuple
    size: tuple
    form: str = "box"  # x, y, z are cylinder axes
    arrays: tuple = ()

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


def equipment(kind, height):
    # The zero plane is the front bezel. Leave clearance for the door.
    h = height*U - .002
    shapes = [box("graphite", -.373, 0, h/2, .74, .465, h),
              box("black", -.003, 0, h/2, .006, .46, h-.004)]
    if kind in ("S5248-ON", "S5232-ON", "patch"):
        count = {"S5248-ON": 24, "S5232-ON": 16, "patch": 24}[kind]
        for i in range(count):
            for j in range(1 if kind == "patch" else 2):
                y, z = -.19 + i*.36/(count-1), .012 + j*.017
                shapes += [box("aluminium", .002, y, z, .004, .014, .012),
                           box("black", .004, y, z, .002, .011, .008)]
    elif kind == "ups":
        shapes += [box("graphite", 0, 0, h/2, .012, .15, .09),
                   box("lcd", .007, 0, h/2, .005, .085, .032)]
    else:
        cols, rows = {"storage": (4, 3), "gpu": (4, 1)}.get(kind, (8, 1))
        for i in range(cols):
            for j in range(rows):
                w, size = .388/cols, .074/rows
                y, z = -.208 + w*(i+.5), .006+size*(j+.5)
                shapes += [box("graphite", .002, y, z, .009, w-.003, size-.003),
                           box("black", .007, y, z, .003, w-.011, size-.011),
                           box("aluminium", .009, y+w*.3, z, .004, .004, size-.013)]
                if kind == "gpu":
                    shapes += [box("grey", .009, y-.025+n*.009, z, .002, .002, .044)
                               for n in range(6)]
                if i % 2 == 0:
                    shapes.append(box("signal", .01, y-w*.28, z-size*.27, .002, .003, .003))
    shapes += [box("signal", .005, .211, h*.62, .004, .005, .005),
               box("aluminium", 0, -.234, h/2, .016, .009, h-.003)]
    return shapes


def parts(layout):
    rack, cooler = layout["rack"], layout["cooler"]
    w, d, h = rack["width"], rack["depth"], rack["height"]
    proto = {"rack": [
        box("powder", 0, 0, .032, d, w-.002, .064),
        box("powder", 0, 0, h-.02, d, w-.002, .04),
        box("black", -d/2+.014, 0, h/2, .014, w-.005, h-.06),
        box("powder", -d/2+.007, 0, h/2, .014, .032, h-.06),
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
            box("powder", -d/2+.007, s*(w/2-.021), h/2, .014, .04, h-.06),
            *[box("powder", -d/2+.005, s*.138, .135+j*.047, .008, .233, .009)
              for j in range(38)],
            box("powder", 0, s*(w/2-.007), h/2, d-.04, .012, h-.05),
            box("aluminium", d/2-.066, s*.245, h/2, .014, .014, h-.105),
            *[box("powder", t*(d/2-.034), s*(w/2-.034), h/2, .036, .045, h-.02)
              for t in (-1, 1)]])
    # Door origin is the hinge. The two staggered arrays form a honeycomb.
    proto["rack-door"] = [
        box("powder", 0, y, h/2, .021, .049, h-.08) for y in (.026, w-.026)
    ] + [box("powder", 0, w/2, z, .021, w-.093, .067) for z in (.072, h-.072)]
    proto["rack-door"].extend([box("black", .014, w-.029, 1.02, .009, .029, .195),
                               box("aluminium", .019, w-.029, 1.05, .007, .013, .09)])
    r = .013
    pitch = math.sqrt(3)*r
    for parity in range(2):
        proto["rack-door"].append(box("mesh", 0, .058+parity*pitch/2, .112+parity*r*1.5,
                                      .0015, 2*r, 2*r, "hex",
                                      ((22, (0, pitch, 0)), (46, (0, 0, r*3)))))
    proto["top"] = [
        box("red", -.18, -.13, .039, .059, .059, .078, "z"),
        box("black", -.18, -.13, .116, .034, .034, .09, "z"),
        box("pipe", -.04, -.13, .163, .31, .033, .033, "x"),
        box("pipe", .105, -.13, .295, .032, .032, .28, "z"),
    ]
    proto["patch-leads"] = []
    for i in range(5):
        y, z = -.17+i*.022, .012+i*.003
        proto["patch-leads"].extend([
            box("blue", .021, y, -.032, .006, .006, .087, "z"),
            box("blue", .012, y, z, .022, .006, .006, "x"),
            box("blue", .012, y, -.076, .022, .006, .006, "x")])
    d, w, h = cooler["depth"], cooler["width"], cooler["height"]
    proto["cooler"] = [box("powder", -.018, 0, h/2, d-.036, w-.002, h),
                       box("black", d/2-.018, 0, h/2, .02, w-.04, h-.06),
                       box("graphite", d/2-.012, 0, 1.55, .021, w-.027, .22),
                       box("lcd", d/2, 0, 1.55, .003, .101, .046)]
    for i in range(5):
        z = .18+i*.27
        proto["cooler"].extend([
            box("graphite", d/2-.009, 0, z, .008, .245, .245, "x"),
            box("black", d/2-.004, 0, z, .003, .209, .209, "x"),
            box("grey", d/2-.002, 0, z, .004, .053, .053, "x")])
        for j in range(12):
            proto["cooler"].append(box("powder", d/2, 0, z+(j-5.5)*.018, .002, .25, .004))
    width = layout["pod"]["aisle"]/2
    top = layout["pod"]["roof"]["at"][2]-.03
    proto["leaf"] = [box("smoke", 0, 0, top/2, width-.04, .01, top-.08)]
    for s in (-1, 1):
        proto["leaf"].extend([
            box("powder", s*(width/2-.012), 0, top/2, .024, .04, top),
            box("powder", 0, 0, top/2+s*(top/2-.02), width-.048, .04, .04)])
    proto["leaf"].append(box("aluminium", .22, 0, 1.04, .016, .078, .22))
    proto["portal"] = [box("powder", 0, 0, top+.033, width*4, .094, .064)]
    for s in (-1, 1):
        proto["portal"].append(box("powder", s*(width+.023), 0, top/2, .046, .075, top))
    for kind, spec in layout["equipment"].items():
        proto[kind] = equipment(kind, spec["heightU"])
    return proto


def fixture_shapes(f):
    w, d, h = f["size"]
    kind = f["kind"]
    if kind == "tray":
        return ([box("powder", s*(w/2-.012), 0, 0, .024, d, h) for s in (-1, 1)]
                + [box("aluminium", 0, -d/2, -.04, w, .028, .02,
                       arrays=((22, (0, d/21, 0)),)),
                   box("pipe", -.16, 0, -.008, .029, d, .029, "y", ((9, (.037, 0, 0)),)),
                   box("blue", -.12, 0, .02, .013, d, .013, "y", ((6, (.016, 0, 0)),))])
    if kind == "pipe":
        return [box("pipe", 0, 0, 0, w, d, h, "y"),
                box("aluminium", 0, -2.9, 0, w+.008, .022, h+.008, "y", ((8, (0, .83, 0)),))]
    if kind == "roll-up":
        return [box("white", 0, 0, 0, w, d, h),
                box("grey", 0, -d/2, -h/2+.025, w, .016, .009, arrays=((40, (0, 0, h/40)),)),
                box("grey", 0, 0, h/2, w+.2, .22, .22, "x")]
    if kind == "tank":
        return [box("white", 0, 0, 0, w, d, h, "z"), box("grey", 0, 0, -h/2+.025, w+.015, d+.015, .05, "z"),
                box("white", 0, 0, h/2, .43, .43, .12, "z"), box("black", 0, 0, h/2+.075, .22, .22, .035, "z")]
    if kind == "filters":
        return [box("blue", x, 0, 0, .16, .16, h, "z") for x in (-.19, .19)] + [
            box("aluminium", 0, 0, h/2, w, .05, .05, "x")]
    if kind == "fire-alarm":
        return [box("red", 0, 0, 0, w, d, h), box("black", 0, -d/2, .06, w*.68, .01, .09)]
    return [box("white" if kind == "cabinet" else "grey", 0, 0, 0, w, d, h),
            box("graphite", w/2, 0, .42, .015, d*.5, .21), box("lcd", w/2+.01, 0, .45, .01, .15, .05),
            box("black", w/2, -.34*d, 0, .041, .025, .19),
            box("aluminium", w/2, .21, h/2+.35, .056, .056, .7, "z")]


def assembly(layout):
    proto = parts(layout)
    instances = []

    def add(key, part, at, flip=False, layer="equipment", **meta):
        instances.append(dict(id=key, part=part, at=at, flip=flip, layer=layer, **meta))

    w, d, h = layout["room"]["size"]
    proto["floor"] = [box("concrete", 0, 0, -.05, w, d, .1)]
    add("room", "floor", (0, 0, 0))
    proto["walls"] = []
    for s in (-1, 1):
        proto["walls"].extend([box("white", s*(w/2+.04), 0, h/2, .08, d, h),
                               box("white", 0, s*(d/2+.04), h/2, w, .08, h)])
    add("WALLS", "walls", (0, 0, 0), layer="shell")
    nx, ny = round(w/.6), round(d/.6)
    tx, ty = w/nx, d/ny
    proto["ceiling"] = [box("grey", 0, 0, .023, w, d, .03),
                        box("tile", (tx-w)/2, (ty-d)/2, 0, tx-.009, ty-.009, .023,
                            arrays=((nx, (tx, 0, 0)), (ny, (0, ty, 0)))),
                        box("panel", tx*2-w/2+tx/2, ty*2-d/2+ty/2, -.02, tx-.03, ty-.03, .02,
                            arrays=((4, (4*tx, 0, 0)), (5, (0, 4*ty, 0))))]
    add("CEILING", "ceiling", (0, 0, h), layer="shell")
    pod = layout["pod"]
    width, length, thickness = pod["roof"]["size"]
    proto["roof"] = [box("smoke", 0, 0, .012, width, length, .014),
                     box("powder", .21, 0, 0, .028, length, thickness),
                     box("aluminium", -width/2, 0, .003, .002, length, .003,
                         arrays=((61, (width/60, 0, 0)),)),
                     box("powder", 0, -length/2, 0, width, .037, thickness,
                         arrays=((15, (0, length/14, 0)),))]
    for s in (-1, 1):
        proto["roof"].extend([
            box("smoke", s*width/2, 0, -.118, .016, length, .237),
            box("powder", s*width/2, 0, 0, .04, length, thickness),
            box("panel", s*(width/2-.019), 0, -.044, .026, length, .027)])
    add(pod["id"], "roof", pod["roof"]["at"], layer="overhead")
    for door in pod["doors"]:
        _, y, _ = door["at"]
        add(door["id"], "portal", door["at"])
        for s in (-1, 1):
            add(door["id"]+("-L" if s < 0 else "-R"), "leaf", (s*width/4, y, 0),
                s > 0, "sliding", parent=door["id"])
    for f in layout["fixtures"]:
        kind = f["kind"]
        proto[kind] = fixture_shapes(f)
        add(f["id"], kind, f["at"], layer="overhead" if kind in ("pipe", "tray") else "equipment")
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
                    proto["riser"] = [box("pipe", 0, 0, -height/2, .071, .071, height, "z"),
                                      box("pipe", 0, 0, 0, .097, .105, .097, "y"),
                                      box("aluminium", 0, 0, -.09, .079, .079, .028, "z")]
                    add(key+"-"+f["id"], "riser", (px, y, pz), layer="overhead")
            continue
        add(key+"-door", "rack-door", (x+s*(layout["rack"]["depth"]/2-.014),
            y-s*layout["rack"]["width"]/2, 0), flip, "hinged", parent=key)
        add(key+"-top", "top", (x, y, layout["rack"]["height"]), flip, "overhead")
        for n in p["elevation"]:
            at = (x+s*(layout["rack"]["depth"]/2-.048), y, .065+(n["u"]-1)*U)
            add(n["id"], n["kind"], at, flip, parent=key, u=n["u"], source=n["source"])
            if n["kind"] == "patch":
                add(key+"-leads", "patch-leads", at, flip)
    return proto, instances
