"""Run with FreeCADCmd. STEP is in mm. All other outputs use SI units."""

import json
import struct
import sys
from pathlib import Path

import FreeCAD as App
import Part

script = Path(globals().get("__file__", "cad/build_gripper.py"))
sys.path.insert(0, str(script.resolve().parents[1]))
from contract import CAD, CAD_FILE, check_inertia, load, signature

MM = 1000.0


def solid(s):
    x, y, z = (v * MM for v in s["center"])
    if s["kind"] == "box":
        a, b, c = (v * MM for v in s["size"])
        return Part.makeBox(a, b, c, App.Vector(x - a/2, y - b/2, z - c/2))
    if s["kind"] == "cylinder":
        h = s["height"] * MM
        return Part.makeCylinder(s["radius"] * MM, h, App.Vector(x, y, z - h/2))
    raise ValueError(s["kind"])


def properties(solids, density):
    # Each solid has its own centroid. Transfer its moments to the part COM.
    masses = [s.Volume * density / MM**3 for s in solids]
    mass = sum(masses)
    centers = [[v / MM for v in s.CenterOfMass] for s in solids]
    com = [sum(m*x for m, x in zip(masses, coord)) / mass for coord in zip(*centers)]
    pairs = [(0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 2)]
    inertia = [0.0] * 6
    for shape, m, c in zip(solids, masses, centers):
        matrix = shape.MatrixOfInertia
        d = [a - b for a, b in zip(c, com)]
        for k, (i, j) in enumerate(pairs):
            moment = getattr(matrix, f"A{i+1}{j+1}") * density / MM**5
            inertia[k] += moment + m * ((sum(x*x for x in d) if i == j else 0) - d[i]*d[j])
    return {"mass": mass, "com": com, "inertia": inertia}


def write_stl(path, solids):
    # Keep triangle order so Blender can restore each solid's finish.
    meshes = [s.tessellate(0.03) for s in solids]
    counts = [len(faces) for _, faces in meshes]
    with path.open("wb") as out:
        out.write(struct.pack("<80sI", b"Local coordinates, metres, Z-up", sum(counts)))
        for vertices, faces in meshes:
            for face in faces:
                a, b, c = (vertices[i] for i in face)
                normal = (b - a).cross(c - a)
                if normal.Length:
                    normal.normalize()
                coords = [value / MM for point in (a, b, c) for value in point]
                out.write(struct.pack("<12fH", *normal, *coords, 0))
    return counts


def build():
    spec = load()
    CAD.mkdir(parents=True, exist_ok=True)
    data = {"frame": spec["frame"], "contract_sha256": signature(), "parts": []}
    for part in spec["parts"]:
        name = part["id"]
        solids = [solid(s) for s in part["solids"]]
        if not all(s.isValid() and s.Volume > 0 for s in solids):
            raise ValueError(f"Invalid solid in {name}")
        Part.makeCompound(solids).exportStep(str(CAD / f"{name}.step"))
        counts = write_stl(CAD / f"{name}.stl", solids)
        result = {"id": name, "triangles": counts, **properties(solids, part["density"])}
        check_inertia(result)
        data["parts"].append(result)
        print(f"{name}: {result['mass']:.6f} kg, {sum(counts)} triangles")
    CAD_FILE.write_text(json.dumps(data, indent=2) + "\n")


# FreeCAD can import .py files as modules.
build()
