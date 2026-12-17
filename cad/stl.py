"""Write the shared binary CAD mesh format."""

import struct

MM = 1000.0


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
