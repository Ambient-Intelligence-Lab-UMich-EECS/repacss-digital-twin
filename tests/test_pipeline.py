import json
import math
import struct
import subprocess

import mujoco as mj
import numpy as np
import pytest

from contract import CAD, CAD_FILE, ROOT, load, opening, read_stl, signature, with_cad
from sim import Gripper, read_replay

SPEC = load()
ARTIFACTS = ROOT / "artifacts"
GLB = ARTIFACTS / "gripper.opt.glb"
TOL = 0.0005
POSES = (0, 0.8, 1.6)


def analytic(theta):
    return 0.050 - 2 * SPEC["coupling"]["radius"] * (1 - math.cos(theta))


def inspect_glb(path):
    result = subprocess.run(["node", "optimize/optimize.mjs", "--inspect", str(path)],
                            cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def glb():
    assert 0 < GLB.stat().st_size < 5_000_000
    raw = GLB.read_bytes()
    length, = struct.unpack_from("<I", raw, 12)
    assert "EXT_meshopt_compression" in json.loads(raw[20:20 + length])["extensionsRequired"]
    return inspect_glb(GLB)


def test_mappings_and_solver(glb):
    sim = Gripper()
    m = sim.model
    assert m.nbody == 5 and m.njnt == 3 and m.neq == 2
    assert list(glb) == ["base", "crank", "finger_left", "finger_right"]
    assert [j["id"] for j in SPEC["joints"]] == ["crank", "slide_left", "slide_right"]
    assert [j["field"] for j in SPEC["joints"]] == ["crank", "left", "right"]
    for p in with_cad(SPEC):
        body = m.body(p["mjcf"])
        np.testing.assert_allclose(sim.data.body(p["mjcf"]).xpos, p["origin"], atol=1e-8)
        assert body.mass[0] == pytest.approx(p["mass"])
        np.testing.assert_allclose(body.ipos, p["com"], atol=1e-10)
        rotation = np.empty(9)
        mj.mju_quat2Mat(rotation, body.iquat)
        axes = rotation.reshape(3, 3)
        tensor = axes @ np.diag(body.inertia) @ axes.T
        np.testing.assert_allclose(tensor[[0, 1, 2, 0, 0, 1], [0, 1, 2, 1, 2, 2]],
                                   p["inertia"], atol=1e-10)
        assert m.geom(p["id"]).type[0] == mj.mjtGeom.mjGEOM_BOX
        np.testing.assert_allclose(m.geom(p["id"]).size * 2, p["collision"]["size"])
        extras = glb[p["glb"]]["extras"]
        assert extras["id"] == p["id"] and extras["material"] == p["material"]
        assert extras["mass"] == pytest.approx(p["mass"], rel=1e-5)
        np.testing.assert_allclose(extras["com"], p["com"], atol=1e-7)
        np.testing.assert_allclose(extras["inertia"], p["inertia"], atol=1e-9, rtol=1e-5)
        assert extras["contract_sha256"] == signature()
    for j in SPEC["joints"]:
        joint = m.joint(j["id"])
        assert m.body(j["part"]).id == joint.bodyid[0]
        np.testing.assert_allclose(joint.axis, j["axis"])
        np.testing.assert_allclose(joint.range, j["limits"])
    solver = SPEC["solver"]
    assert m.opt.timestep == solver["timestep"] and m.opt.iterations == solver["iterations"]
    assert sim.hz == solver["stream_hz"] and 30 <= sim.hz <= 60
    for i in range(2):
        assert m.eq_type[i] == mj.mjtEq.mjEQ_JOINT
        assert m.eq_obj1id[i] == i + 1 and m.eq_obj2id[i] == 0
        np.testing.assert_allclose(m.eq_data[i, :5], SPEC["coupling"]["polycoef"])
        np.testing.assert_allclose(m.eq_solref[i], solver["solref"])
        np.testing.assert_allclose(m.eq_solimp[i, :3], solver["solimp"])


def check_frame(nodes):
    for part in SPEC["parts"]:
        node = nodes[part["glb"]]
        x, y, z = part["origin"]
        np.testing.assert_allclose(node["origin"], (x, z, -y), atol=1e-6)
    # Pivots alone do not test the orientation or scale of the mesh vertices.
    np.testing.assert_allclose(nodes["finger_left"]["min"], [-0.043, 0.027, -0.034], atol=1e-5)
    np.testing.assert_allclose(nodes["finger_left"]["max"], [-0.025, 0.093, -0.008], atol=1e-5)
    np.testing.assert_allclose(nodes["base"]["min"], [-0.080, 0, -0.044], atol=1e-5)


def test_glb_y_up(glb):
    check_frame(glb)


def check_pose(nodes, theta):
    sim = Gripper()
    sim.set_target(theta)
    for _ in range(sim.hz * 2):
        state = sim.step()
    joints = state["joints"]
    assert joints["crank"] == pytest.approx(theta, abs=1e-6)
    measured = opening(SPEC, joints)
    edges = []
    for j, edge in zip(SPEC["joints"][1:], ("max", "min")):
        x = nodes[j["part"]][edge][0]
        edges.append(x + j["axis"][0] * joints[j["field"]])
    gap = edges[1] - edges[0]
    assert abs(measured - analytic(theta)) < TOL
    assert abs(gap - analytic(theta)) < TOL
    assert abs(gap - measured) < TOL


@pytest.mark.parametrize("theta", POSES)
def test_opening(glb, theta):
    check_pose(glb, theta)


def test_limits_motion_and_penetration():
    sim = Gripper()
    assert SPEC["joints"][0]["limits"] == [0, 1.6]
    for invalid in (-0.01, 1.61, math.nan, math.inf):
        with pytest.raises(ValueError):
            sim.set_target(invalid)
    for target in (1.6, 0, 0.8, 1.6, 0):
        sim.set_target(target)
        for _ in range(sim.hz * 2):
            frame = sim.step()
            for j in SPEC["joints"]:
                low, high = j["limits"]
                assert low - 1e-7 <= frame["joints"][j["field"]] <= high + 1e-7
            assert abs(opening(SPEC, frame["joints"]) - analytic(frame["joints"]["crank"])) < TOL
            assert all(c["depth"] < 0.0001 for c in frame["contacts"])


def test_recorded_timing_and_poses():
    frames = read_replay(ARTIFACTS / "replay.jsonl")
    assert len(frames) == SPEC["solver"]["stream_hz"] * 6
    for frame in frames:
        assert frame["source"] == "replay" and not frame["contacts"]
        assert abs(opening(SPEC, frame["joints"]) - analytic(frame["joints"]["crank"])) < TOL
    for theta in POSES:
        assert min(abs(f["joints"]["crank"] - theta) for f in frames) < 1e-4


def test_contact_recovery():
    # Inject a 0.1 mm overlap. Normal commands stop before any contact.
    sim = Gripper()
    sim.set_target(1.6)
    sim.data.qpos[:] = [1.6, 0.02505, 0.02505]
    mj.mj_forward(sim.model, sim.data)
    assert sim.data.ncon > 0
    for contact in sim.data.contact:
        assert contact.dist == pytest.approx(-0.0001)
        assert {sim.model.geom(int(g)).name for g in contact.geom} == {"finger_left", "finger_right"}
    recovered = sim.step()
    assert recovered["contacts"] == []
    assert opening(SPEC, recovered["joints"]) > 0


def test_cad_precedence_and_stale_data(tmp_path):
    path = tmp_path / "parts_cad.json"
    assert with_cad(SPEC, path) == SPEC["parts"]
    data = {"contract_sha256": signature(), "frame": SPEC["frame"],
            "parts": [dict(p, triangles=[1] * len(p["solids"])) for p in SPEC["parts"]]}
    data["parts"][3]["mass"] *= 1.05
    path.write_text(json.dumps(data))
    model = Gripper(path).model
    assert model.body("finger_right").mass[0] == pytest.approx(data["parts"][3]["mass"])
    data["contract_sha256"] = "old"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="stale"):
        Gripper(path)
    data["contract_sha256"] = signature()
    data["parts"].pop()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="IDs"):
        Gripper(path)


@pytest.mark.skipif(not CAD_FILE.exists(), reason="Run FreeCAD to test the production CAD set")
def test_freecad():
    for actual, expected in zip(with_cad(SPEC, required=True), SPEC["parts"]):
        name = actual["id"]
        assert (CAD / f"{name}.step").stat().st_size > 0
        points, faces = read_stl(CAD / f"{name}.stl")
        assert len(faces) == sum(actual["triangles"])
        assert np.max(np.abs(points)) < 0.1
        for key in ("mass", "com", "inertia"):
            np.testing.assert_allclose(actual[key], expected[key], atol=1e-10, rtol=1e-6)


BLENDER = ROOT / "build/asset/gripper.glb"


@pytest.mark.skipif(not BLENDER.exists(), reason="Run Blender to test the raw baked GLB")
def test_blender():
    nodes = inspect_glb(BLENDER)
    check_frame(nodes)
    for theta in POSES:
        check_pose(nodes, theta)
    for name in ("ao.png", "render.png"):
        assert BLENDER.with_name(name).read_bytes().startswith(b"\x89PNG")
    raw = BLENDER.read_bytes()
    length, = struct.unpack_from("<I", raw, 12)
    doc = json.loads(raw[20:20 + length])
    assert any("occlusionTexture" in m for m in doc["materials"])


def test_replay_rejects_invalid_frames(tmp_path):
    source = json.loads((ARTIFACTS / "replay.jsonl").read_text().splitlines()[0])
    path = tmp_path / "bad.jsonl"
    for change in ({"t": 1.0}, {"source": "browser-local"},
                   {"joints": dict(crank=0, left=0.002, right=0)}):
        path.write_text(json.dumps({**source, **change}))
        with pytest.raises(ValueError):
            read_replay(path)


def test_geometry_and_travel_limits():
    crank, left, right = SPEC["joints"]
    radius = SPEC["coupling"]["radius"]
    pin = SPEC["parts"][1]["solids"][-1]
    assert pin["center"][:2] == [radius, 0]
    assert crank["axis"] == [0, 0, 1]
    assert left["axis"] == [1, 0, 0] and right["axis"] == [-1, 0, 0]
    end = radius * (1 - math.cos(crank["limits"][1]))
    assert left["limits"] == right["limits"] == [0, end]
    theta = np.linspace(*crank["limits"], num=5000)
    travel = np.polynomial.polynomial.polyval(theta, SPEC["coupling"]["polycoef"])
    assert np.all(np.diff(travel) > 0)
    assert max(abs(travel - radius * (1 - np.cos(theta)))) * 2 < TOL
