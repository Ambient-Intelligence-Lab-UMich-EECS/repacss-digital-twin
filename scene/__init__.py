"""Read the same hall and plug-in records in Python, FreeCAD and Blender."""

import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAYOUT = HERE / "layout.json"


def signature():
    return hashlib.sha256(LAYOUT.read_bytes()).hexdigest()


def positions(layout, kind=None):
    return [p for row in layout["rows"] for p in row["positions"]
            if kind is None or p["kind"] == kind]


def load_layout():
    layout = json.loads(LAYOUT.read_text())
    layout["plugins"] = [json.loads(path.read_text()) for path in sorted((HERE / "plugins").glob("*.json"))]
    validate_plugins(layout)
    return layout


def validate_plugins(layout):
    mounts = {m["id"]: m for m in layout["mounts"]}
    racks = {r["id"] for r in positions(layout, "rack")}
    used = set(mounts) | {layout["pod"]["id"], layout["room"]["id"]}
    commands, streams = set(), set()
    for obj in positions(layout) + layout["fixtures"] + layout["pod"]["doors"] + layout["rows"]:
        used.add(obj["id"])
        used.update(item["id"] for item in obj.get("elevation", []))
    for plugin in layout["plugins"]:
        mount = mounts.get(plugin.get("mount"))
        if not mount or not plugin.get("id") or not plugin.get("label"):
            raise ValueError("Missing plug-in ID, label or mount")
        if plugin["id"] in used:
            raise ValueError("Duplicate plug-in ID")
        used.add(plugin["id"])
        if plugin["type"] == "sensor":
            if (not plugin["racks"] or set(plugin["racks"]) - racks or plugin["pitch"] <= 0
                    or plugin["metric"] not in ("inletC", "outletC", "powerKW", "utilisation")):
                raise ValueError("Invalid sensor strip")
        elif plugin["type"] == "robot":
            if (mount["kind"] != "floor-grid" or not plugin["stream"].startswith("/ws/")
                    or not plugin["asset"].endswith(".glb") or not plugin["replay"].endswith(".jsonl")
                    or plugin["deck"] <= 0 or plugin.get("hz", 1) <= 0):
                raise ValueError("Invalid robot cart")
            joints = plugin.get("joints")
            if joints == "contract/parts.json":
                command = plugin.get("command")
                if command is not None:
                    stream = plugin["stream"]
                    cart_stream = f'/ws/robots/{plugin["id"]}'
                    cart_command = f'/api/robots/{plugin["id"]}/cmd'
                    if (not isinstance(command, str) or not command.startswith(("/api/", "/cmd"))
                            or (command == "/cmd") != (stream == "/ws/state")
                            or ((stream.startswith("/ws/robots/") or command.startswith("/api/robots/"))
                                and (stream != cart_stream or command != cart_command))
                            or command in commands or stream in streams):
                        raise ValueError("Invalid or duplicate gripper command or stream")
                    commands.add(command)
                    streams.add(stream)
                continue
            if not isinstance(joints, list) or not joints:
                raise ValueError("Missing robot joint bindings")
            for joint in joints:
                if (not joint.get("node") or not joint.get("field") or joint.get("type") not in ("hinge", "slide")
                        or len(joint.get("axis", [])) != 3 or not math.isclose(math.hypot(*joint["axis"]), 1)):
                    raise ValueError("Invalid robot joint binding")
        else:
            raise ValueError("Unknown plug-in type")
