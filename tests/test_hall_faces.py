"""Check generated geometry with pytest, or the additional Blender bevels with
python -m tests.test_hall_faces build/asset/hall.glb
"""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from scene import load_layout
from scene.geometry import assembly
from scene.mesh import surface

GAP = .0005
EPS = 1e-10


def hall_faces():
    parts, instances = assembly(load_layout())
    prototypes = {}
    for key, shapes in parts.items():
        faces, labels = [], []
        for i, shape in enumerate(shapes):
            for solid in shape.expanded():
                vertices, indices = surface(solid)
                faces.append(np.asarray(vertices)[indices])
                labels.extend([f"{key}[{i}]/{shape.material}"] * len(indices))
        prototypes[key] = np.concatenate(faces), labels
    world, names = [], []
    for item in instances:
        faces, labels = prototypes[item["part"]]
        sign = -1 if item["flip"] else 1
        world.append(faces * [sign, sign, 1] + item["at"])
        names.extend(labels)
    return np.concatenate(world), names


def blender_faces(path):
    """Read the uncompressed indexed triangles and flat Y-up nodes from build_hall.py."""
    raw = path.read_bytes()
    end = 20 + int.from_bytes(raw[12:16], "little")
    doc = json.loads(raw[20:end])

    def array(index):
        accessor = doc["accessors"][index]
        view = doc["bufferViews"][accessor["bufferView"]]
        assert "byteStride" not in view and "sparse" not in accessor
        start = end+8 + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        dtype = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[accessor["componentType"]]
        count = accessor["count"] * {"SCALAR": 1, "VEC3": 3}[accessor["type"]]
        return np.frombuffer(raw, dtype, count, start).reshape(-1, 3)

    world, labels = [], []
    for node in doc["nodes"]:
        assert not {"children", "matrix", "scale"}.intersection(node)
        x, y, z, w = node.get("rotation", [0, 0, 0, 1])
        assert x == z == 0
        rotation = np.array([[1-2*y*y, 0, 2*y*w], [0, 1, 0], [-2*y*w, 0, 1-2*y*y]])
        for prim in doc["meshes"][node["mesh"]]["primitives"]:
            assert prim.get("mode", 4) == 4
            vertices = array(prim["attributes"]["POSITION"]).astype(float)
            vertices = vertices @ rotation.T + node.get("translation", [0, 0, 0])
            world.append(vertices[array(prim["indices"])])
            material = doc["materials"][prim["material"]]["name"]
            labels.extend([node["name"]+"/"+material] * len(world[-1]))
    return np.concatenate(world), labels


def candidates(faces, normals):
    # Group nearby triangles into a binary bounding box hierarchy. Sorting
    # by the dominant axis and interleaved centre coordinates keeps adjacent
    # triangles together, but only the actual bounds can exclude a pair.
    low, high = faces.min(axis=1), faces.max(axis=1)
    mid = low + high
    xyz = ((mid - mid.min(axis=0)) / np.maximum(np.ptp(mid, axis=0), EPS) * 1023).astype(int)
    key = abs(normals).argmax(axis=1)
    for bit in range(9, -1, -1):
        for column in xyz.T:
            key = key*2 + ((column >> bit) & 1)
    order = key.argsort()
    levels = [(low[order], high[order])]
    while len(levels[-1][0]) > 1:
        lo, hi = levels[-1]
        starts = np.arange(0, len(lo), 2)
        levels.append((np.minimum.reduceat(lo, starts), np.maximum.reduceat(hi, starts)))
    a = b = np.array([0])
    for lo, hi in reversed(levels[:-1]):
        a = (a[:, None]*2 + [0, 0, 1, 1]).ravel()
        b = (b[:, None]*2 + [0, 1, 0, 1]).ravel()
        keep = (a <= b) & (b < len(lo))
        a, b = a[keep], b[keep]
        for x, y in zip(lo.T, hi.T):
            keep = (x[a] <= y[b]+GAP) & (x[b] <= y[a]+GAP)
            a, b = a[keep], b[keep]
    for i in range(0, len(a), 50000):
        left, right = a[i:i+50000], b[i:i+50000]
        mask = left < right
        yield order[left[mask]], order[right[mask]]


def overlapping(faces, edge_tol=EPS):
    # Bound peak memory for the full export. Include both sides of every
    # partition in the overlap band and count duplicate pairs just once.
    if len(faces) > 100000:
        centers = faces.mean(axis=1)
        axis = np.ptp(centers, axis=0).argmax()
        cut = np.median(centers[:, axis])
        coord = faces[:, :, axis]
        halves = (np.flatnonzero(coord.min(axis=1) <= cut+GAP),
                  np.flatnonzero(coord.max(axis=1) >= cut-GAP))
        if max(map(len, halves)) < len(faces)*.9:
            return {(ids[i], ids[j]) for ids in halves
                    for i, j in overlapping(faces[ids], edge_tol)}
    edges = np.roll(faces, -1, axis=1) - faces
    normals = np.cross(edges[:, 0], edges[:, 1])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    assert np.all(lengths > 0), "Degenerate triangle"
    normals /= lengths
    hits = set()
    for a, b in candidates(faces, normals):
        parallel = abs(np.einsum("ij,ij->i", normals[a], normals[b])) > 1 - 1e-12
        gap = abs(np.einsum("ij,ij->i", normals[a], faces[b, 0] - faces[a, 0]))
        near = parallel & (gap < GAP - EPS)
        if not near.any():
            continue
        a, b = a[near], b[near]
        # Separating axis test in the common plane. Each edge normal points
        # inward. Strict overlap excludes neighbours sharing an edge or point.
        overlap = np.ones(len(a), dtype=bool)
        for src, dst in ((a, b), (b, a)):
            inward = np.cross(normals[src, None], edges[src])
            offsets = faces[dst, None, :, :] - faces[src, :, None, :]
            distances = np.einsum("ijk,ijlk->ijl", inward, offsets)
            inside = distances.max(axis=2) > edge_tol * np.linalg.norm(inward, axis=2)
            overlap &= inside.all(axis=1)
        hits.update(zip(np.minimum(a, b)[overlap], np.maximum(a, b)[overlap]))
    return hits


def test_shared_edges_and_parallel_planes():
    tri = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0]])
    other = [1, 1, 0] - tri
    for gap, count in [(0, 1), (.00049, 1), (.0005, 0), (.001, 0)]:
        raised = tri[::-1] + [0, 0, gap]
        assert len(overlapping(np.array([tri, other, raised]))) == count
    tilted = tri.copy()
    tilted[2, 2] = 1
    assert not overlapping(np.array([tri, tilted]))
    assert len(overlapping(np.array([tilted, tilted+[0, -.0003, .0003]]))) == 1


def check(faces, labels, edge_tol=EPS):
    hits = overlapping(faces, edge_tol)
    print(f"{len(faces)} hall triangles, {len(hits)} overlapping parallel face pairs (< 0.5 mm)")
    if hits:
        for pair, count in Counter((labels[a], labels[b]) for a, b in hits).most_common(20):
            print(*pair, count)
    assert not hits


def test_hall_faces():
    check(*hall_faces())


if __name__ == "__main__":
    # Float32 export can perturb shared edges by a fraction of a micron.
    # The 0.5 mm plane-distance threshold is identical on both paths.
    check(*blender_faces(Path(sys.argv[1])), edge_tol=3e-7)
