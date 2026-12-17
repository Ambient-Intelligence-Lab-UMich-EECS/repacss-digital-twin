import hashlib
import json
import math
import struct
import subprocess
from copy import deepcopy

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from acceptance.run_acceptance import (SEED, check_command, check_pose, check_replay, hashes,
                                       photo_match, verify_golden)
from contract import ROOT, load, opening, read_stl, signature
from server.app import create_app
from sim import Gripper, read_replay, validate_frames
from usd.export_usd import export

ARTIFACTS = ROOT/"artifacts"
SPEC = load()


def test_three_basis_rapier_stream_and_command_queue():
    subprocess.run(["node", "--experimental-strip-types", "tests/client.mjs"], cwd=ROOT, check=True, timeout=45)


def test_golden_bound_to_both_glbs(tmp_path):
    assert SEED == 37
    assets = hashes(ARTIFACTS)
    image = tmp_path/"webgl2.png"
    with pytest.raises(ValueError, match="Missing"):
        verify_golden(image, assets)
    image.with_suffix(".sha256.json").write_text(json.dumps(assets))
    verify_golden(image, assets)
    for key in assets:
        with pytest.raises(ValueError, match="Stale golden"):
            verify_golden(image, dict(assets, **{key: "changed"}))


def test_photo_measurement_or_skip(tmp_path):
    image = np.zeros((120, 160, 3), dtype=np.uint8)
    image[:, 60:100] = 255
    assert photo_match(image, tmp_path)["status"] == "skipped"
    assert cv2.imwrite(str(tmp_path/"IMG_7624.synthetic.webp"), image)
    assert photo_match(image, tmp_path)["edge_ssim"] == pytest.approx(1)
    assert photo_match(np.roll(image, 10, axis=1), tmp_path)["edge_ssim"] < .98


def test_clock_failure_stops_updates_and_commands(monkeypatch):
    with TestClient(create_app()) as client:
        with client.websocket_connect("/ws/state") as ws:
            assert ws.receive_json()["source"] == "mujoco"

            def broken(_):
                raise RuntimeError("Injected failure")

            monkeypatch.setattr(Gripper, "step", broken)
            with pytest.raises(WebSocketDisconnect) as closed:
                for _ in range(10):
                    ws.receive_json()
            assert closed.value.code == 1011
        assert client.get("/health").status_code == 503
        assert client.post("/cmd", json={"target": 0}).status_code == 503
        assert client.put("/api/doors/D-N", json={"open": True}).status_code == 503


def test_overflow_command():
    with TestClient(create_app()) as client:
        response = client.post("/cmd", content=b'{"target":1e400}', headers={"content-type": "application/json"})
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid request"}


def test_contact_and_joint_types():
    first = read_replay(ARTIFACTS/"replay.jsonl")[0]
    contact = {"parts": ["finger_left", "finger_right"], "depth": 0}
    validate_frames([dict(first, contacts=[contact])])
    for invalid in (None, {}, dict(contact, parts=["unknown", "base"]), dict(contact, parts=["base"]),
                    dict(contact, parts=["base", "base"]), dict(contact, depth=-.001),
                    dict(contact, depth=math.nan), dict(contact, depth=True), dict(contact, extra=0)):
        with pytest.raises(ValueError):
            validate_frames([dict(first, contacts=[invalid])])
    for invalid in (True, False, "0", math.inf, math.nan):
        with pytest.raises(ValueError):
            validate_frames([dict(first, joints=dict(first["joints"], crank=invalid))])


def test_rubber_faces_in_decoded_glb(tmp_path):
    path = ARTIFACTS/"gripper.opt.glb"
    command = ["node", "optimize/optimize.mjs", "--inspect"]
    nodes = json.loads(subprocess.check_output([*command, path], cwd=ROOT))
    left, right = [nodes["finger_"+s]["pad"] for s in ("left", "right")]
    assert left["max"][0] == pytest.approx(-.025, abs=1e-5)
    assert right["min"][0] == pytest.approx(.025, abs=1e-5)
    for angle in (0, .8, 1.6):
        sim = Gripper()
        sim.set_target(angle)
        for _ in range(sim.hz*2):
            state = sim.step()
        joints = state["joints"]
        measured = right["min"][0]-joints["right"]-left["max"][0]-joints["left"]
        check_pose({"lastState": state, "opening": measured})
    missing = tmp_path/"missing.glb"
    missing.write_bytes(path.read_bytes().replace(b'"rubber"', b'"absent"', 1))
    failed = subprocess.run([*command, missing], cwd=ROOT, capture_output=True, text=True)
    assert failed.returncode and "Missing rubber pad" in failed.stderr


def test_pairwise_pose_and_independent_slides():
    theta = .8
    travel = .024*(1-math.cos(theta))
    state = {"lastState": {"joints": {"crank": theta, "left": travel+.00024, "right": travel+.00024}},
             "opening": .05-2*travel+.00048}
    with pytest.raises(ValueError, match="differs from simulation"):
        check_pose(state)
    state["lastState"]["joints"].update(left=travel-.0004, right=travel+.0004)
    state["opening"] = .05-2*travel
    with pytest.raises(ValueError, match="Slide"):
        check_pose(state)


def test_motion_gate_rejects_frozen_or_unrelated_data():
    frames = read_replay(ARTIFACTS/"replay.jsonl")
    samples = [{"lastState": f, "opening": opening(SPEC, f["joints"])} for f in frames[:100]]
    check_replay(samples)
    with pytest.raises(ValueError, match="time"):
        check_replay([samples[-1]]*3)
    with pytest.raises(ValueError, match="Frozen"):
        check_replay(samples[:4])
    target = .37
    sim = Gripper()
    sim.set_target(target)
    received = [sim.step() for _ in range(80)]
    final = received[-1]
    j = final["joints"]
    state = {"lastState": final, "opening": opening(SPEC, j), "colliderX": [-.034+j["left"], .034-j["right"]]}
    check_command(0, target, received, state)
    with pytest.raises(ValueError, match="socket"):
        check_command(0, target, frames, state)
    with pytest.raises(ValueError, match="collider"):
        check_command(0, target, received, dict(state, colliderX=[-.034, .034]))


def test_equal_count_stl_swap_rejected(tmp_path):
    data = {"contract_sha256": signature(), "frame": SPEC["frame"], "parts": deepcopy(SPEC["parts"])}
    for i, part in enumerate(data["parts"]):
        count = len(part["solids"])
        content = struct.pack("<80sI", part["id"].encode(), count)
        content += struct.pack("<12fH", 0, 0, 1, 0, 0, i, 1, 0, i, 0, 1, i, 0)*count
        (tmp_path/(part["id"]+".stl")).write_bytes(content)
        part.update(triangles=[1]*count, stl_sha256=hashlib.sha256(content).hexdigest())
    (tmp_path/"parts_cad.json").write_text(json.dumps(data))
    left, right = tmp_path/"finger_left.stl", tmp_path/"finger_right.stl"
    assert left.stat().st_size == right.stat().st_size
    left.write_bytes(right.read_bytes())
    with pytest.raises(ValueError, match="digest"):
        read_stl(left, data["parts"][2]["stl_sha256"])
    with pytest.raises(ValueError, match="digest"):
        export(tmp_path, tmp_path/"stale.usda")
