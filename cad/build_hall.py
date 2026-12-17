"""FreeCADCmd cad/build_hall.py. Write local STEP (mm) and STL (metres)."""

import hashlib
import json
import math
import sys
from pathlib import Path

import FreeCAD as App
import Part

script = Path(globals().get("__file__", "cad/build_hall.py"))
sys.path.insert(0, str(script.resolve().parents[1]))
from cad.stl import MM, write_stl
from contract import CAD
from scene import load_layout, signature
from scene.geometry import parts

OUTPUT = CAD / "hall"


def vector(values):
    return App.Vector(*(v*MM for v in values))


def solid(s):
    centre = vector(s.at)
    w, d, h = (v*MM for v in s.size)
    if s.form == "box":
        return Part.makeBox(w, d, h, centre - App.Vector(w/2, d/2, h/2))
    if s.form == "hex":
        def prism(r):
            loop = [centre + App.Vector(-w/2, r*math.cos(a), r*math.sin(a))
                    for a in (i*math.pi/3+math.pi/6 for i in range(6))]
            return Part.Face(Part.makePolygon(loop+[loop[0]])).extrude(App.Vector(w, 0, 0))
        return prism(h/2).cut(prism(.88*h/2))
    i = "xyz".index(s.form)
    axis = App.Vector(*(int(i == j) for j in range(3)))
    length = s.size[i]*MM
    return Part.makeCylinder(s.size[(i+1)%3]*MM/2, length, centre-axis*(length/2), axis)


def build():
    OUTPUT.mkdir(exist_ok=True, parents=True)
    manifest = {"layout_sha256": signature(), "parts": {}}
    for key, shapes in parts(load_layout()).items():
        solids, finishes = [], []
        for s in shapes:
            seed = solid(s)
            if not seed.isValid() or seed.Volume <= 0:
                raise ValueError(f"Invalid solid for {key}")
            for item in s.expanded():
                placed = seed.copy()
                placed.translate(vector(item.at)-vector(s.at))
                solids.append(placed)
                finishes.append(s.material)
        Part.makeCompound(solids).exportStep(str(OUTPUT / (key+".step")))
        path = OUTPUT / (key+".stl")
        counts = write_stl(path, solids)
        manifest["parts"][key] = dict(stl_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                      triangles=counts, materials=finishes)
    (OUTPUT / "parts.json").write_text(json.dumps(manifest, indent=2)+"\n")


build()
