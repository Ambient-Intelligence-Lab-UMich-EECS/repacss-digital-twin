"""Round 2 regression tests. Browser execution belongs to the acceptance host."""

import hashlib
import json
import re
import struct
import subprocess
from copy import deepcopy

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from acceptance.run_acceptance import (GLB_LIMIT, METRICS, PHOTO_MIN_F1, SEED, Unverified,
                                       check_backend, check_overlay, check_photo, gpu_flags,
                                       screenshot, structural_f1)
from contract import ROOT, load, signature, with_cad
from scene import load_layout, validate_plugins
from scene.geometry import FINISH, assembly
from server.app import create_app
from server.facility import Facility
from tests.test_usd import check_usd
from usd.export_usd import export


def test_offline_stream_doors_cart_picking_sweeps_and_elevations():
    subprocess.run(["node", "--experimental-strip-types", "tests/hall_round2.mjs"],
                   cwd=ROOT, check=True, timeout=45)


def test_structural_edges_and_door_projection(tmp_path):
    image = np.zeros((600, 800, 3), np.uint8)
    for x in (82, 210, 570):
        cv2.line(image, (x, 50), (x, 545), (255,)*3, 4)
    assert PHOTO_MIN_F1 == .33
    assert structural_f1(image, image) == 1
    assert structural_f1(image, np.roll(image, 4, axis=1)) > .95
    assert structural_f1(image, np.roll(image, 30, axis=1)) < PHOTO_MIN_F1
    assert structural_f1(image, np.zeros_like(image)) == 0
    corners = [[567, 210], [657, 204], [563, 317], [649, 324]]
    result = {}
    for path in (tmp_path/"absent", tmp_path):
        with pytest.raises(Unverified):
            check_photo(result, image, path, corners)
        assert result["photo_match"]["status"] == "unverified"
    assert cv2.imwrite(str(tmp_path/"IMG_7624.test.webp"), image)
    check_photo(result, image, tmp_path, corners)
    assert result["photo_match"]["max_corner_error_px"] == 0
    with pytest.raises(ValueError, match="projection"):
        check_photo({}, image, tmp_path, np.array(corners)+[12, 0])
    with pytest.raises(ValueError, match="structural"):
        check_photo({}, np.zeros_like(image), tmp_path, corners)


def test_gpu_profiles_and_overrides():
    assert SEED == 37
    for platform in ("darwin", "linux", "win32"):
        normal = gpu_flags(platform)
        unsafe = gpu_flags(platform, True)
        assert ("--use-angle=metal" in normal) == (platform == "darwin")
        assert ("--use-angle=metal" in unsafe) == (platform == "darwin")
        for flag in ("--enable-unsafe-webgpu", "--ignore-gpu-blocklist"):
            assert flag not in normal and flag in unsafe


def test_backend_fallback_prevents_golden_update():
    class Page:
        backend = "WebGPU"
        seed = 37

        def evaluate(self, expression):
            return [self.backend, self.seed]

    page = Page()
    result = {"profile": "webgpu"}
    for stage in ("live", "replay", "aisle", "robot"):
        check_backend(page, result, stage)
        page.backend = "WebGL2"
        with pytest.raises(Unverified, match=stage):
            check_backend(page, result, stage)
        assert result["backends"][stage] == "WebGL2"
        page.backend = "WebGPU"
    page.backend = "WebGL2"
    with pytest.raises(Unverified, match="capture"):
        screenshot(page, result, update=True)
    page.backend = "WebGPU"
    with pytest.raises(ValueError, match="forced"):
        check_backend(page, {"profile": "webgl2"}, "live")
    page.seed = 38
    with pytest.raises(ValueError, match="seed"):
        check_backend(page, result, "robot")


@pytest.mark.parametrize("metric,limits", [("inletC", ["18", "27 °C"]), ("powerKW", ["0", "12 kW"]),
                                           ("utilisation", ["0", "100 %"])])
def test_overlay_checks_rack_metric_legend_and_colour_order(metric, limits):
    assert set(METRICS) == {"inletC", "powerKW", "utilisation"}
    frame = Facility().frame(2)
    levels = {
        key: {"inletC": (r["inletC"]-18)/9, "powerKW": r["powerKW"]/12,
              "utilisation": r["utilisation"]} for key, r in frame["racks"].items()
    }
    expected = {key: min(1, max(0, r[metric])) for key, r in levels.items()}
    colors = {k: [150-70*v, 108, 52+200*v] for k, v in expected.items()}
    assert check_overlay(metric, frame, expected, limits, colors)["racks"] == 18
    with pytest.raises(ValueError, match="legend"):
        check_overlay(metric, frame, expected, limits[::-1], colors)
    with pytest.raises(ValueError, match="order"):
        check_overlay(metric, frame, expected, limits, {k: c[::-1] for k, c in colors.items()})
    changed = expected.copy()
    changed["R-A01"] = expected["R-B03"]
    with pytest.raises(ValueError, match="R-A01"):
        check_overlay(metric, frame, changed, limits, colors)
    other = next(k for k in METRICS if k != metric)
    with pytest.raises(ValueError, match="Incorrect"):
        check_overlay(metric, frame, {k: v[other] for k, v in levels.items()}, limits, colors)


def test_signed_synthetic_geometry_and_missing_hash(tmp_path):
    spec = load()
    data = {"contract_sha256": signature(), "frame": spec["frame"], "parts": []}
    for i, part in enumerate(spec["parts"]):
        count = len(part["solids"])
        payload = struct.pack("<80sI", part["id"].encode(), count)
        for j in range(count):
            z = (i*100+j)*.001
            payload += struct.pack("<12fH", 0, 0, 1, 0, 0, z, .01, 0, z, 0, .01, z, 0)
        (tmp_path/(part["id"]+".stl")).write_bytes(payload)
        data["parts"].append(dict(part, triangles=[1]*count, stl_sha256=hashlib.sha256(payload).hexdigest()))
    manifest = tmp_path/"parts_cad.json"
    manifest.write_text(json.dumps(data))
    output = tmp_path/"signed.usda"
    export(tmp_path, output)
    check_usd(output, tmp_path)
    for part in data["parts"]:
        del part["stl_sha256"]
    manifest.write_text(json.dumps(data))
    (tmp_path/"finger_left.stl").write_bytes((tmp_path/"finger_right.stl").read_bytes())
    with pytest.raises(ValueError, match="digest"):
        with_cad(spec, manifest, required=True)
    with pytest.raises(ValueError, match="digest"):
        export(tmp_path, tmp_path/"unsigned.usda")


def test_multi_cart_server_and_manifest(monkeypatch):
    layout = load_layout()
    first = next(p for p in layout["plugins"] if p["type"] == "robot")
    guide = (ROOT/"docs/ARCHITECTURE.md").read_text()
    sensor, second = map(json.loads, re.findall(r"```json\n(.*?)\n```", guide, re.S))
    assert sensor["id"] == "TEMP-2" and second["id"] == "CART-2"
    layout["plugins"].extend([sensor, second])
    validate_plugins(layout)
    for bad in (dict(second, command="/cmd"), dict(second, stream="/ws/state"),
                dict(second, command="/api/robots/CART-3/cmd"),
                dict(second, command="https://example.invalid/"), dict(second, id=first["id"])):
        with pytest.raises(ValueError):
            validate_plugins(dict(layout, plugins=[first, bad]))
    monkeypatch.setattr("server.facility.load_layout", lambda: deepcopy(layout))
    with TestClient(create_app()) as client:
        assert client.post("/api/robots/missing/cmd", json={"target": 1.6}).status_code == 404
        with client.websocket_connect(second["stream"]) as ws:
            frame = ws.receive_json()
            assert frame["target"] == 0
            assert client.post(second["command"], json={"target": 1.6}).is_success
            for _ in range(4):
                frame = ws.receive_json()
            assert frame["target"] == 1.6
            assert frame["joints"]["crank"] > 0
        with client.websocket_connect(first["stream"]) as ws:
            assert ws.receive_json()["joints"]["crank"] == 0
        with client.websocket_connect("/ws/facility") as ws:
            assert ws.receive_json()["target"] == 0


def test_strict_budget_and_hall_finishes(tmp_path):
    assert GLB_LIMIT == 5_000_000
    for name in ("hall", "gripper"):
        assert 0 < (ROOT/f"artifacts/{name}.opt.glb").stat().st_size < GLB_LIMIT
    oversized = tmp_path/"oversized.glb"
    oversized.write_bytes(bytes(GLB_LIMIT))
    proc = subprocess.run(["node", "optimize/hall.mjs", "--inspect", oversized],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode and "below 5 MB" in proc.stderr
    layout = load_layout()
    parts, placements = assembly(layout)
    assert sum(p["layer"] == "wall" for p in placements) == 4
    assert sum(p["part"] == "riser" for p in placements) == 12
    assert sum(p["part"] == "whips" for p in placements) == 18
    for wall in ("end-wall", "side-wall"):
        assert parts[wall][0].size[2] == layout["room"]["size"][2]
        assert any(p.material == "cladding" and p.arrays for p in parts[wall])
    assert {"smoke", "strip", "anodized"} <= {p.material for p in parts["roof"]}
    assert FINISH["smoke"][-1] < 1 and FINISH["strip"][-2] > 0
    assert all(p.size[0] == p.size[1] for p in parts["ceiling"] if p.material == "panel")
    assert all(p.form == "tube" for p in parts["whips"])
    assert all(p.material in FINISH for shapes in parts.values() for p in shapes)
