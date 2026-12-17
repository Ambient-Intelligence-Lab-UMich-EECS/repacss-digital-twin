"""Generate the MJCF and a deterministic open-close-open replay."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contract import ROOT
from sim import Gripper, export_model, validate_frames


def main():
    sim = Gripper()
    export_model(sim)
    path = ROOT / "artifacts/replay.jsonl"
    path.parent.mkdir(exist_ok=True)
    low, high = sim.spec["joints"][0]["limits"]
    frames = []
    for target, seconds in ((low, 1), (high/2, 1), (high, 2), (low, 2)):
        sim.set_target(target)
        frames.extend(sim.step() for _ in range(sim.hz * seconds))
    validate_frames(frames)
    path.write_text("".join(json.dumps(f, separators=(",", ":"), allow_nan=False) + "\n" for f in frames))
    print(f"{len(frames)} frames at {sim.hz} Hz -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
