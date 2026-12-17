"""Exercise the same manifest catalog in Python and in the offline Three.js client."""

import json
import subprocess

from contract import ROOT
from scene import load_layout


def test_default_hall_and_sensor_controls():
    plugins = load_layout()["plugins"]
    assert len({p["id"] for p in plugins}) == len(plugins)
    assert [p["id"] for p in plugins if p.get("optIn")] == ["CART-1"]
    subprocess.run(["node", "--experimental-strip-types", "tests/sensors.mjs"],
                   cwd=ROOT, input=json.dumps(plugins), text=True, check=True, timeout=45)
