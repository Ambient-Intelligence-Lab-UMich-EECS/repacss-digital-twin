from fastapi.testclient import TestClient

from contract import ROOT
from server.app import create_app


def test_live_clock_and_commands():
    with TestClient(create_app()) as client:
        health = client.get("/health").json()
        assert health == {"ok": True, "source": "mujoco", "hz": 50}
        for target in (-0.1, 1.61, "bad", True):
            assert client.post("/cmd", json={"target": target}).status_code == 422
        with client.websocket_connect("/ws/state") as ws:
            start = ws.receive_json()
            assert set(start) == {"t", "joints", "contacts", "source"}
            assert start["source"] == "mujoco"
            assert start["joints"] == dict(crank=0, left=0, right=0)
            assert start["contacts"] == []
            assert client.post("/cmd", json={"target": 1.6}).json() == {"target": 1.6}
            for _ in range(4):
                current = ws.receive_json()
                assert current["t"] > start["t"]
            assert current["joints"]["crank"] > 0
            assert current["joints"]["left"] == current["joints"]["right"] > 0


def test_replay_is_read_only():
    with TestClient(create_app(ROOT / "artifacts/replay.jsonl")) as client:
        assert client.get("/health").json()["source"] == "replay"
        assert client.post("/cmd", json={"target": 0}).status_code == 409
        with client.websocket_connect("/ws/state") as ws:
            assert ws.receive_json()["source"] == "replay"


def test_single_frame_repeat(tmp_path):
    recording = tmp_path / "single.jsonl"
    recording.write_text((ROOT / "artifacts/replay.jsonl").read_text().splitlines()[0] + "\n")
    with TestClient(create_app(recording)) as client:
        with client.websocket_connect("/ws/state") as ws:
            first = ws.receive_json()
            assert ws.receive_json() == first
