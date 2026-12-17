"""Deterministic synthetic telemetry. No readings come from the site."""

import json
import math

from contract import ROOT
from scene import load_layout, positions

HZ = 5
RECORDING = ROOT / "artifacts/facility.jsonl"


class Facility:
    def __init__(self):
        self.layout = load_layout()
        self.racks = {p["id"]: p for p in positions(self.layout, "rack")}
        self.coolers = positions(self.layout, "cooler")
        self.doors = {d["id"]: d["open"] for d in self.layout["pod"]["doors"]}
        self.doors.update(dict.fromkeys(self.racks, False))

    def frame(self, t, target=0.0):
        site = self.layout["site"]
        racks = {}
        for i, (key, rack) in enumerate(self.racks.items()):
            load = 0.55 + 0.38 * math.sin(t * math.tau / 24 + i * 1.8)
            demand = sum({"cpu": 0.92, "gpu": 3.2, "storage": 0.52, "login": 0.46}.get(n["kind"], 0.05)
                         for n in rack["elevation"])
            power = demand * (0.26 + 0.74 * load)
            inlet = 18.8 + power * 0.67 + math.sin(t * math.tau / 12 + i) + 2 * self.doors[key]
            racks[key] = dict(inletC=round(inlet, 2), outletC=round(inlet + 3 + power, 2),
                              powerKW=round(power, 3), utilisation=round(load, 4), doorOpen=self.doors[key])
        coolers = {}
        for c in self.coolers:
            x, y, _ = c["at"]
            nearby = [racks[k]["powerKW"] for k, r in self.racks.items()
                      if r["at"][0] * x > 0 and abs(r["at"][1] - y) < 1.2]
            supply = 12 + 0.5 * math.sin(t * math.tau / 24 + y)
            coolers[c["id"]] = dict(supplyC=round(supply, 2), returnC=round(supply + sum(nearby) * 0.25, 2))
        return dict(t=t, source="simulated", racks=racks, coolers=coolers, target=target,
                    doors={d["id"]: self.doors[d["id"]] for d in self.layout["pod"]["doors"]},
                    site=dict(solarKW=round(site["solarKW"] * (0.65 + 0.15 * math.sin(t * math.tau / 24)), 2),
                              windKW=round(site["windKW"] * (0.32 + 0.06 * math.cos(t * math.tau / 12)), 2)))


def recording():
    facility = Facility()
    for i in range(24 * HZ):
        yield dict(facility.frame(i / HZ), source="replay", target=None)


def check_recording():
    if list(recording()) != [json.loads(line) for line in RECORDING.read_text().splitlines()]:
        raise ValueError("Stale facility replay. Run python -m server.facility.")


def record():
    RECORDING.parent.mkdir(parents=True, exist_ok=True)
    with RECORDING.open("w") as out:
        for frame in recording():
            print(json.dumps(frame, separators=(",", ":"), allow_nan=False), file=out)


if __name__ == "__main__":
    record()
