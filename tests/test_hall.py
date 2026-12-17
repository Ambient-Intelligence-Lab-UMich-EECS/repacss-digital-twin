import json
import math
import struct
import subprocess
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from pxr import Tf, Usd, UsdGeom

from contract import ROOT
from scene import load_layout, positions, signature
from scene.geometry import assembly
from server.app import create_app
from server.facility import Facility, HZ, RECORDING
from usd.export_hall_usd import export

HALL = load_layout()
RACKS = {p["id"]: p for p in positions(HALL, "rack")}
COOLERS = {p["id"] for p in positions(HALL, "cooler")}


def test_unique_ids_sources_and_facts():
    ids = []

    def visit(obj, source=None):
        if isinstance(obj, dict):
            if "id" in obj:
                ids.append(obj["id"])
            for v in obj.values():
                visit(v, obj.get("source"))
        elif isinstance(obj, list):
            for v in obj:
                visit(v, source)
        elif type(obj) in (int, float):
            assert math.isfinite(obj)
            assert source and (source.startswith("https://") or source == "estimate-photo")
    visit(HALL)
    assert len(set(ids)) == len(ids)
    assert {"room", "POD-1", "R-A01", "R-B01", "COOL-A01", "COOL-B01"} <= set(ids)
    assert HALL["room"]["source"] == "estimate-photo"
    for key in ("rack", "cooler", "pod"):
        assert HALL[key]["status"] == "inferred"
    for key in ("inventory", "network", "site"):
        assert HALL[key]["status"] == "published"
    assert HALL["serverSpace"]["status"] == "inferred"
    assert [HALL["site"][k+"KW"] for k in ("solar", "wind", "diesel", "battery")] == [150, 900, 500, 48]
    assert HALL["network"]["rateGbps"] == 25
    assert HALL["camera"]["view"] == "IMG_7624"
    assert HALL["equipment"]["gpu"]["spec"]["accelerators"] == 4
    assert HALL["equipment"]["cpu"]["spec"]["cores"] == 256
    assert HALL["equipment"]["storage"]["spec"]["approxTotalPB"] == 2.94


def test_pod_alignment_and_elevations():
    assert HALL["pod"]["aisle"] == 1.2
    for key, dimensions in [("rack", (.6, 1.2, 1.991)), ("cooler", (.3, 1.095, 1.991))]:
        assert tuple(HALL[key][k] for k in ("width", "depth", "height")) == dimensions
    assert len(HALL["rows"]) == 2
    assert len(RACKS) == 18 and len(COOLERS) == 6
    for row, sign in zip(HALL["rows"], (-1, 1)):
        edge = -HALL["pod"]["roof"]["size"][1]/2
        assert row["facing"] == ("+X" if sign < 0 else "-X")
        for position in row["positions"]:
            model = HALL[position["kind"]]
            x, y, z = position["at"]
            assert x*sign-model["depth"]/2 == pytest.approx(.6)
            assert y-model["width"]/2 == pytest.approx(edge)
            assert z == 0 and position["source"] == "estimate-photo"
            edge += model["width"]
        assert edge == pytest.approx(3.15)
    totals = Counter()
    assert HALL["rack"]["units"] == 42
    for rack in RACKS.values():
        occupied = set()
        for item in rack["elevation"]:
            kind, start = item["kind"], item["u"]
            spec = HALL["equipment"][kind]
            units = set(range(start, start+spec["heightU"]))
            assert 1 <= min(units) <= max(units) <= 42 and not units & occupied
            assert item["source"] == "estimate-photo"
            occupied |= units
            if kind == "ups":
                assert start == 1
            if kind in ("cpu", "gpu", "login", "storage"):
                assert spec["heightU"] == 2 and spec["status"] == "published"
                totals[kind] += 1
            if kind.startswith("S52"):
                assert spec["heightU"] == 1
        assert {"ups", "S5248-ON", "patch"} <= {n["kind"] for n in rack["elevation"]}
    assert sum(n["kind"] == "S5232-ON" for r in RACKS.values() for n in r["elevation"]) == 2
    assert totals == {"cpu": 110, "gpu": 8, "storage": 9, "login": 3}
    assert all(HALL["inventory"][k] == n for k, n in totals.items())
    assert sum(totals.values())*2 == HALL["serverSpace"]["units"] == 260


def test_mounts_and_plugins():
    mounts = {m["id"]: m for m in HALL["mounts"]}
    assert {m["kind"] for m in mounts.values()} == {"rack-top", "rack-door", "aisle-ceiling", "floor-grid"}
    w, d, h = HALL["room"]["size"]
    for m in mounts.values():
        x, y, z = m["at"]
        assert abs(x) < w/2 and abs(y) < d/2 and 0 <= z <= h
        if m["kind"].startswith("rack-"):
            rack = RACKS[m["parent"]]
            assert y == rack["at"][1]
            if m["kind"] == "rack-door":
                assert x == rack["at"][0]/2 and 0 < z < HALL["rack"]["height"]
            else:
                assert x == rack["at"][0] and z == HALL["rack"]["height"]
        elif m["kind"] == "floor-grid":
            assert m["parent"] == "room" and z == 0
            assert all(abs(x-p["at"][0]) >= HALL[p["kind"]]["depth"]/2 or
                       abs(y-p["at"][1]) >= HALL[p["kind"]]["width"]/2 for p in positions(HALL))
        else:
            assert m["parent"] == "POD-1" and abs(x) < .6 and z == pytest.approx(2.2)
    assert {p["type"] for p in HALL["plugins"]} == {"robot", "sensor"}
    for p in HALL["plugins"]:
        assert p["label"] and p["mount"] in mounts
        if p["type"] == "sensor":
            assert set(p["racks"]) <= RACKS.keys() and p["pitch"] > 0
            assert p["metric"] in ("inletC", "powerKW", "utilisation", "outletC")
        else:
            assert mounts[p["mount"]]["kind"] == "floor-grid"
            assert (ROOT / "artifacts" / p["asset"]).is_file()
            assert (ROOT / "artifacts" / p["replay"]).is_file()
            if p["id"] == "CART-1":
                assert (p["joints"], p["stream"]) == ("contract/parts.json", "/ws/state")


def assert_frame(f):
    assert f.keys() == {"t", "source", "racks", "coolers", "doors", "site", "target"}
    assert f["racks"].keys() == RACKS.keys() and f["coolers"].keys() == COOLERS
    assert f["doors"].keys() == {"D-N", "D-S"} and all(type(b) is bool for b in f["doors"].values())
    for r in f["racks"].values():
        assert 0 < r["inletC"] < r["outletC"] and 0 < r["powerKW"] < 20
        assert 0 <= r["utilisation"] <= 1 and type(r["doorOpen"]) is bool
    for c in f["coolers"].values():
        assert c["supplyC"] < c["returnC"]
    for key in ("solarKW", "windKW"):
        assert 0 <= f["site"][key] <= HALL["site"][key]


def test_facility_clock_replay_and_door_controls():
    assert 2 <= HZ <= 5
    simulator = Facility()
    frames = [json.loads(line) for line in RECORDING.read_text().splitlines()]
    assert len(frames) == 24*HZ
    for i, frame in enumerate(frames):
        assert_frame(frame)
        assert frame == dict(simulator.frame(i/HZ), source="replay", target=None)
    assert frames[0]["racks"] != frames[-1]["racks"]
    with TestClient(create_app()) as client:
        assert client.get("/api/layout").json() == HALL
        assert client.get("/api/racks/R-B02").json()["elevation"] == RACKS["R-B02"]["elevation"]
        assert client.get("/api/racks/unknown").status_code == 404
        assert client.put("/api/doors/unknown", json={"open": True}).status_code == 404
        assert client.put("/api/doors/D-N", json={"open": 1}).status_code == 422
        with client.websocket_connect("/ws/facility") as ws:
            start = ws.receive_json()
            assert_frame(start)
            assert start["target"] == 0 and start["source"] == "simulated"
            assert client.post("/cmd", json={"target": 1.6}).is_success
            for key in ("D-N", "R-A01"):
                assert client.put("/api/doors/"+key, json={"open": True}).is_success
            next_frame = ws.receive_json()
            assert next_frame["t"]-start["t"] == pytest.approx(1/HZ)
            assert next_frame["doors"]["D-N"] and next_frame["racks"]["R-A01"]["doorOpen"]
            assert next_frame["target"] == 1.6
            with client.websocket_connect("/ws/facility") as other:
                assert other.receive_json()["target"] == 1.6
                assert client.post("/cmd", json={"target": 0}).is_success
                assert other.receive_json()["target"] == 0
    with TestClient(create_app(ROOT/"artifacts/replay.jsonl")) as client:
        assert client.put("/api/doors/D-N", json={"open": True}).status_code == 409


def test_usd_layout(tmp_path):
    parts, items = assembly(HALL)
    assert len(items) == len({item["id"] for item in items})
    assert all(item["part"] in parts for item in items)
    path = tmp_path/"hall.usda"
    export(path)
    stage = Usd.Stage.Open(str(path))
    assert UsdGeom.GetStageMetersPerUnit(stage) == 1
    assert UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z
    assert stage.GetDefaultPrim().GetCustomDataByKey("layout_sha256") == signature()
    for item in items:
        prim = stage.GetPrimAtPath("/Hall/"+Tf.MakeValidIdentifier(item["id"]))
        assert prim.IsInstance() and prim.GetCustomDataByKey("id") == item["id"]
        assert tuple(prim.GetAttribute("xformOp:translate").Get()) == pytest.approx(item["at"])
        if "u" in item:
            assert prim.GetCustomDataByKey("parent") in RACKS
            assert prim.GetCustomDataByKey("u") == item["u"]
            assert prim.GetCustomDataByKey("heightU") == HALL["equipment"][item["part"]]["heightU"]
    assert UsdGeom.Mesh.Get(stage, "/Hall/R_A01/powder").GetPointsAttr().Get()


def test_production_texture_format_and_instances():
    for name, budget in [("gripper", 5_000_000), ("hall", 15_000_000)]:
        path = ROOT / "artifacts" / (name+".opt.glb")
        raw = path.read_bytes()
        assert 0 < len(raw) <= budget
        size, = struct.unpack_from("<I", raw, 12)
        doc = json.loads(raw[20:20+size])
        assert {"EXT_meshopt_compression", "KHR_texture_basisu"} <= set(doc["extensionsRequired"])
        assert all("KHR_texture_basisu" in t["extensions"] for t in doc["textures"])
        assert doc["images"] and all(i["mimeType"] == "image/ktx2" for i in doc["images"])
        if name == "hall":
            assert "EXT_mesh_gpu_instancing" in doc["extensionsRequired"]
            report = json.loads(subprocess.check_output(["node", "optimize/hall.mjs", "--inspect", path], cwd=ROOT))
            assert report["layout_sha256"] == signature() and report["batches"] > 0
            assert report["placements"] == len(assembly(HALL)[1])
            assert {m["codec"] for m in report["textures"]} == {"UASTC", "ETC1S"}
        else:
            subprocess.run(["node", "optimize/optimize.mjs", "--inspect", path, "--production"], cwd=ROOT, check=True)


def test_manifest_extension_and_rejections():
    from scene import validate_plugins

    robot = next(p for p in HALL["plugins"] if p["type"] == "robot")
    sensor = next(p for p in HALL["plugins"] if p["type"] == "sensor")
    joint = dict(node="arm", field="arm", type="hinge", axis=[0, 0, 1])
    extra = dict(robot, id="CART-2", mount="GRID-0-8", joints=[joint])
    validate_plugins(dict(HALL, plugins=[robot, sensor, extra]))
    for invalid in (dict(sensor, id="R-A01"), dict(sensor, mount="missing"),
                    dict(sensor, racks=["unknown"]), dict(robot, mount=sensor["mount"]),
                    dict(extra, joints=[dict(joint, axis=[0, 0, 0])])):
        with pytest.raises(ValueError):
            validate_plugins(dict(HALL, plugins=[invalid]))
