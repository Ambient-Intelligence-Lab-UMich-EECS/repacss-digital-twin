"""MuJoCo gripper. One instance owns one model, clock and target."""

import json
import math
import xml.etree.ElementTree as ET

import mujoco as mj

from contract import CAD_FILE, PART_IDS, ROOT, load, with_cad


def vector(values):
    return " ".join(map(str, values))


def mjcf(spec, cad_file=CAD_FILE):
    parts = with_cad(spec, cad_file)
    solver = spec["solver"]
    model = ET.Element("mujoco", model="gripper")
    ET.SubElement(model, "compiler", angle="radian", inertiafromgeom="false")
    ET.SubElement(model, "option", timestep=str(solver["timestep"]),
                  iterations=str(solver["iterations"]), integrator="implicitfast", solver="Newton")
    world = ET.SubElement(model, "worldbody")
    joints = {j["part"]: j for j in spec["joints"]}
    for part in parts:
        origin = part["origin"]
        if part["id"] == "base":
            body = base = ET.SubElement(world, "body", name=part["mjcf"], pos=vector(origin))
        else:
            relative = [a - b for a, b in zip(origin, parts[0]["origin"])]
            body = ET.SubElement(base, "body", name=part["mjcf"], pos=vector(relative))
            j = joints[part["id"]]
            ET.SubElement(body, "joint", name=j["id"], type=j["type"],
                          axis=vector(j["axis"]), limited="true", range=vector(j["limits"]),
                          armature="0.0005" if j["type"] == "hinge" else "0",
                          solreflimit=vector(solver["solref"]))
        ET.SubElement(body, "inertial", mass=str(part["mass"]), pos=vector(part["com"]),
                      fullinertia=vector(part["inertia"]))
        box = part["collision"]
        ET.SubElement(body, "geom", name=part["id"], type="box", pos=vector(box["center"]),
                      size=vector(x / 2 for x in box["size"]), solref=vector(solver["solref"]))
    crank, *slides = spec["joints"]
    equality = ET.SubElement(model, "equality")
    for slide in slides:
        ET.SubElement(equality, "joint", joint1=slide["id"], joint2=crank["id"],
                      polycoef=vector(spec["coupling"]["polycoef"]),
                      solref=vector(solver["solref"]), solimp=vector(solver["solimp"]))
    ET.SubElement(ET.SubElement(model, "actuator"), "position", name="drive",
                  joint=crank["id"], kp="0.25", kv="0.026", ctrllimited="true",
                  ctrlrange=vector(crank["limits"]))
    return ET.tostring(model, encoding="unicode")


class Gripper:
    def __init__(self, cad_file=CAD_FILE):
        self.spec = load()
        self.xml = mjcf(self.spec, cad_file)
        self.model = mj.MjModel.from_xml_string(self.xml)
        self.data = mj.MjData(self.model)
        self.hz = self.spec["solver"]["stream_hz"]
        self.substeps = round(1 / (self.hz * self.model.opt.timestep))
        if not math.isclose(self.substeps * self.model.opt.timestep, 1 / self.hz):
            raise ValueError("The stream period must contain whole simulation steps")
        mj.mj_forward(self.model, self.data)

    def set_target(self, target):
        low, high = self.spec["joints"][0]["limits"]
        if not low <= target <= high:
            raise ValueError(f"Target must be in [{low}, {high}] rad")
        self.data.ctrl[0] = target

    def step(self):
        mj.mj_step(self.model, self.data, nstep=self.substeps)
        contacts = [
            {"parts": [self.model.geom(int(g)).name for g in c.geom],
             "depth": max(0.0, -float(c.dist))}
            for c in self.data.contact
        ]
        joints = {j["field"]: float(self.data.joint(j["id"]).qpos[0]) for j in self.spec["joints"]}
        return {"t": round(self.data.time, 9), "joints": joints, "contacts": contacts, "source": "mujoco"}


def finite(value):
    return type(value) in (int, float) and abs(value) <= 1.7976931348623157e308


def valid_contact(contact):
    if not isinstance(contact, dict) or set(contact) != {"parts", "depth"}:
        return False
    parts = contact["parts"]
    return (isinstance(parts, list) and len(parts) == 2 and parts[0] != parts[1]
            and all(p in PART_IDS for p in parts)
            and finite(contact["depth"]) and contact["depth"] >= 0)


def validate_frames(frames):
    spec = load()
    if not frames:
        raise ValueError("Replay is empty")
    for n, frame in enumerate(frames, 1):
        if (not isinstance(frame, dict) or not finite(frame.get("t"))
                or abs(frame["t"] - n / spec["solver"]["stream_hz"]) > 1e-8
                or frame.get("source") not in ("mujoco", "replay")
                or not isinstance(frame.get("contacts"), list)
                or not all(map(valid_contact, frame["contacts"]))
                or not isinstance(frame.get("joints"), dict)
                or set(frame["joints"]) != {j["field"] for j in spec["joints"]}):
            raise ValueError(f"Invalid frame {n}")
        for j in spec["joints"]:
            low, high = j["limits"]
            value = frame["joints"][j["field"]]
            if not finite(value) or not low - 1e-7 <= value <= high + 1e-7:
                raise ValueError(f"Invalid joint in frame {n}")
        travel = spec["coupling"]["radius"] * (1 - math.cos(frame["joints"]["crank"]))
        if any(abs(frame["joints"][field] - travel) >= 0.00025 for field in ("left", "right")):
            raise ValueError(f"Invalid slide coupling in frame {n}")


def read_replay(path):
    frames = [json.loads(line) for line in path.read_text().splitlines()]
    validate_frames(frames)
    return [dict(frame, source="replay") for frame in frames]


def export_model(gripper):
    folder = ROOT / "build/sim"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "gripper.xml").write_text(gripper.xml + "\n")
    settings = {**gripper.spec["solver"], "mujoco": mj.__version__,
                "mass_source": "CAD" if CAD_FILE.exists() else "contract"}
    (folder / "solver.json").write_text(json.dumps(settings, indent=2) + "\n")
