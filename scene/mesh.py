"""Triangulate the simple parametric solids for the portable preview and OpenUSD."""

import json
import math

from scene import load_layout, signature
from scene.geometry import FINISH, assembly


def tube_surface(shape):
    # Transport a normal along the centreline. Each ring shares its vertices
    # with the next span so bends stay closed in both USD and Blender.
    def unit(v):
        length = math.hypot(*v)
        return tuple(x/length for x in v)

    def cross(a, b):
        return tuple(a[i-2]*b[i-1] - a[i-1]*b[i-2] for i in range(3))

    path = shape.path
    n = 12
    radius = shape.size[0]/2
    directions = [unit(tuple(y-x for x, y in zip(a, b))) for a, b in zip(path, path[1:])]
    normal = min(((1, 0, 0), (0, 1, 0), (0, 0, 1)), key=lambda v: abs(sum(x*y for x, y in zip(v, directions[0]))))
    vertices, faces = [], []
    for i, center in enumerate(path):
        before, after = directions[max(0, i-1)], directions[min(i, len(directions)-1)]
        tangent = unit(tuple(a+b for a, b in zip(before, after)))
        binormal = unit(cross(tangent, normal))
        normal = cross(binormal, tangent)
        for j in range(n):
            angle = j*math.tau/n
            vertices.append(tuple(c + radius*(a*math.cos(angle)+b*math.sin(angle))
                                  for c, a, b in zip(center, normal, binormal)))
            if i:
                a, b = (i-1)*n+j, (i-1)*n+(j+1)%n
                faces.extend([(a, b, b+n), (a, b+n, a+n)])
    end = len(vertices)-n
    for j in range(1, n-1):
        faces.extend([(0, j+1, j), (end, end+j, end+j+1)])
    return vertices, faces


def surface(shape):
    if shape.form == "tube":
        return tube_surface(shape)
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
