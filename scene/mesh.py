"""Triangulate the simple parametric solids for the portable preview and OpenUSD."""

import json
import math

from scene import load_layout, signature
from scene.geometry import FINISH, assembly


def surface(shape):
    x, y, z = shape.at
    w, d, h = (v/2 for v in shape.size)
    if shape.form == "box":
        points = [(x+i*w, y+j*d, z+k*h) for k in (-1, 1)
                  for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        sides = [(3, 2, 1, 0), (4, 5, 6, 7)] + [
            (i, (i+1)%4, (i+1)%4+4, i+4) for i in range(4)]
    elif shape.form == "hex":
        # Keep both sides of the perforated sheet with a two-sided finish.
        points = [(x, y+r*math.cos(i*math.pi/3+math.pi/6), z+r*math.sin(i*math.pi/3+math.pi/6))
                  for r in (h, .88*h) for i in range(6)]
        sides = [(i, (i+1)%6, (i+1)%6+6, i+6) for i in range(6)]
    else:
        n = 36 if max(w, d, h) == .5 else 16
        points = []
        axis = "xyz".index(shape.form)
        for end in (-1, 1):
            for i in range(n):
                a = i*math.tau/n
                coords = [end, math.cos(a), math.sin(a)]
                points.append(tuple(v + size*coords[(j-axis)%3]
                                    for j, (v, size) in enumerate(zip(shape.at, (w, d, h)))))
        sides = [(i, (i+1)%n, (i+1)%n+n, i+n) for i in range(n)]
        sides.extend([list(reversed(range(n))), list(range(n, 2*n))])
    return points, [(face[0], face[j], face[j+1]) for face in sides for j in range(1, len(face)-1)]


def triangles(shapes):
    by_material = {}
    for shape in shapes:
        points, faces = by_material.setdefault(shape.material, ([], []))
        for solid in shape.expanded():
            vertices, indices = surface(solid)
            offset = len(points)
            points.extend(vertices)
            faces.extend(tuple(offset+i for i in tri) for tri in indices)
    return by_material


if __name__ == "__main__":
    prototypes, instances = assembly(load_layout())
    print(json.dumps(dict(prototypes={k: triangles(v) for k, v in prototypes.items()},
                          instances=instances, materials=FINISH, layout_sha256=signature())))
