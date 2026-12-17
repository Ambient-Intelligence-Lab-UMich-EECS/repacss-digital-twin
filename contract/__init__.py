"""Shared contract reader. FreeCAD and Blender only need the standard library."""

import hashlib
import io
import json
import math
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "contract/parts.json"
CAD = ROOT / "build/cad"
CAD_FILE = CAD / "parts_cad.json"
PART_IDS = ("base", "crank", "finger_left", "finger_right")
JOINT_FIELDS = {"crank": "crank", "slide_left": "left", "slide_right": "right"}


def signature():
    return hashlib.sha256(PATH.read_bytes()).hexdigest()


def load():
    spec = json.loads(PATH.read_text())
    if spec["version"] != 1 or spec["frame"] != dict(
        up="Z", handedness="right", length="m", mass="kg", angle="rad", time="s"
    ):
        raise ValueError("Unsupported contract frame or version")
    if tuple(p["id"] for p in spec["parts"]) != PART_IDS:
        raise ValueError("Invalid part IDs or order")
    for p in spec["parts"]:
        name = p["id"]
        if p["glb"] != name or p["mjcf"] != name or p["usd"] != "/Gripper/" + name:
            raise ValueError(f"Invalid mapping for {name}")
        check_inertia(p)
    if tuple(j["id"] for j in spec["joints"]) != tuple(JOINT_FIELDS):
        raise ValueError("Invalid joint IDs or order")
    for j, name in zip(spec["joints"], PART_IDS[1:]):
        if j["part"] != name or j["field"] != JOINT_FIELDS[j["id"]]:
            raise ValueError(f"Invalid joint mapping for {name}")
    return spec


def check_inertia(p):
    if (len(p["com"]) != 3 or len(p["inertia"]) != 6
            or not all(math.isfinite(x) for x in [p["mass"], *p["com"], *p["inertia"]])
            or min(p["mass"], *p["inertia"][:3]) <= 0):
        raise ValueError(f"Invalid mass properties for {p['id']}")


def with_cad(spec, path=CAD_FILE, required=False):
    """Use one complete CAD set, or the contract if no CAD file exists."""
    if not required and not path.exists():
        return spec["parts"]
    data = json.loads(path.read_text())
    if data["contract_sha256"] != signature() or data["frame"] != spec["frame"]:
        raise ValueError("CAD data is stale. Run make artifacts.")
    if tuple(p["id"] for p in data["parts"]) != PART_IDS:
        raise ValueError("CAD part IDs do not match the contract")
    result = []
    for src, cad in zip(spec["parts"], data["parts"]):
        check_inertia(cad)
        # Mass-only simulation can run without meshes. Every geometry importer
        # requires a complete hash manifest, including alternate CAD sets.
        digest = cad.get("stl_sha256")
        if required and (not isinstance(digest, str) or len(digest) != 64):
            raise ValueError("Missing STL digest. Rebuild the CAD set.")
        if "stl_sha256" in cad:
            src = dict(src, stl_sha256=cad["stl_sha256"])
        result.append({**src, **{k: cad[k] for k in ("mass", "com", "inertia", "triangles")}})
    return result


def read_stl(path, expected_sha256=None):
    """Read the binary, part-local metre STL that build_gripper writes."""
    points, faces, indices = [], [], {}
    if expected_sha256 is None:
        manifest = path.with_name("parts_cad.json")
        if not manifest.exists():
            raise ValueError(f"Missing STL digest for {path.name}")
        parts = with_cad(load(), manifest, required=True)
        expected_sha256 = next((p["stl_sha256"] for p in parts if p["id"] == path.stem), None)
    data = path.read_bytes()
    if not expected_sha256 or hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"STL digest mismatch for {path.name}")
    with io.BytesIO(data) as f:
        f.seek(80)
        count, = struct.unpack("<I", f.read(4))
        for _ in range(count):
            values = struct.unpack("<12x9f2x", f.read(50))
            face = []
            for i in (0, 3, 6):
                pos = values[i:i+3]
                if pos not in indices:
                    indices[pos] = len(points)
                    points.append(pos)
                face.append(indices[pos])
            faces.append(face)
        if not count or f.read(1):
            raise ValueError(f"Invalid STL length in {path}")
    return points, faces


def opening(spec, joints):
    left, right = spec["parts"][2:]
    gap = right["origin"][0] - left["origin"][0]
    gap -= sum(p["collision"]["size"][0] / 2 for p in (left, right))
    return gap - joints["left"] - joints["right"]
