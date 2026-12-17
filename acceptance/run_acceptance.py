"""Run the live and static browser checks against a local production build."""

import argparse
import json
import math
import os
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import ROOT, load, opening

SPEC = load()
OUT = ROOT / "build/acceptance"
GOLDEN = ROOT / "acceptance/golden"
WEB = ROOT / "web"
SEED = 37
VIEWPORT = {"width": 1280, "height": 840}
HTTP = build_opener(ProxyHandler({}))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def service(name, command, cwd, probe, env=None):
    log = OUT / f"{name}.log"
    with log.open("w") as stream:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with HTTP.open(probe, timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError, ConnectionError):
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"{name} did not start. See {log}")
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def compare(actual, reference):
    require(reference is not None and actual.shape == reference.shape, "Golden size mismatch")
    a, b = (cv2.cvtColor(x, cv2.COLOR_BGR2GRAY).astype(np.float32) for x in (actual, reference))
    def blur(x):
        return cv2.GaussianBlur(x, (11, 11), 1.5)
    x, y = blur(a), blur(b)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    contrast = (2 * (blur(a*b) - x*y) + c2) / (blur(a*a) - x*x + blur(b*b) - y*y + c2)
    score = float(np.mean(contrast * (2*x*y + c1) / (x*x + y*y + c1)))
    difference = float(np.mean(cv2.absdiff(actual, reference)))
    return {"ssim": score, "mean_abs_pixel_diff": difference}


def check_pose(state):
    joints = state["lastState"]["joints"]
    for j in SPEC["joints"]:
        lo, hi = j["limits"]
        require(lo - 1e-7 <= joints[j["field"]] <= hi + 1e-7, "Joint limit exceeded")
    slide = SPEC["coupling"]["radius"] * (1 - math.cos(joints["crank"]))
    expected = opening(SPEC, {"left": slide, "right": slide})
    require(abs(opening(SPEC, joints) - expected) < 0.0005, "MuJoCo pose mismatch")
    require(abs(state["opening"] - expected) < 0.0005, "Rendered pose mismatch")


def screenshot(page, result, update):
    name = result["profile"] + ".png"
    path, golden = OUT / name, GOLDEN / name
    page.locator("canvas").screenshot(path=str(path), animations="disabled")
    image = cv2.imread(str(path))
    require(image is not None and image.std() > 12, "Empty frame")
    if update:
        GOLDEN.mkdir(exist_ok=True)
        result["golden"] = "recorded"
        golden.write_bytes(path.read_bytes())
        return
    require(golden.exists(), f"Missing {golden}. Run with --update-goldens first.")
    result["diff"] = diff = compare(image, cv2.imread(str(golden)))
    require(diff["ssim"] >= 0.98 and diff["mean_abs_pixel_diff"] <= 2.5, "Golden mismatch")


def exercise(page, url, profile, result, update):
    errors, sockets = [], []
    result["console_errors"] = errors
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("websocket", lambda ws: sockets.append(ws.url))
    # Save one state per rendered change, including the transients between set points.
    page.add_init_script("""
        window.samples = [];
        function observe() {
          const s = window.__twin;
          if (s?.ready && s.lastState.t !== window.samples.at(-1)?.lastState.t)
            window.samples.push({lastState: s.lastState, opening: s.opening});
          requestAnimationFrame(observe);
        }
        requestAnimationFrame(observe);
    """)
    query = f"?renderer={profile}&seed={SEED}"
    page.goto(url + query)
    page.wait_for_function("window.__twin?.ready && window.__twin.fps > 0")
    state = page.evaluate("window.__twin")
    result["backend"] = state["backend"]
    result["asset"] = state["asset"]
    require(state["seed"] == SEED, "Wrong seed")
    require(state["backend"] in ("WebGPU", "WebGL2"), "Unknown backend")
    require(profile != "webgl2" or state["backend"] == "WebGL2", "WebGL2 was not forced")
    require(any(ws.endswith("/ws/state") for ws in sockets), "Missing state socket")
    require(state["lastState"]["source"] == "mujoco", "Unexpected replay fallback")
    page.wait_for_function("t => window.__twin.lastState.t > t", arg=state["lastState"]["t"])
    slider = page.locator("#target")
    result["poses"] = []
    for angle in (0, 0.8, 1.6):
        if angle == 0.8:
            slider.evaluate("""(el, angle) => {
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, angle);
                el.dispatchEvent(new Event('input', { bubbles: true }));
            }""", angle)
        else:
            slider.press("Home" if angle == 0 else "End")
        page.wait_for_function("""theta => window.__twin.lastState.source === 'mujoco'
          && Math.abs(window.__twin.lastState.joints.crank - theta) < 0.0001""", arg=angle)
        current = page.evaluate("window.__twin")
        check_pose(current)
        result["poses"].append({"target": angle, "opening": current["opening"],
                                "joints": current["lastState"]["joints"]})
    require(result["poses"][-1]["opening"] < 0.001, "The slider did not close the gripper")
    samples = page.evaluate("window.samples")
    for sample in samples:
        check_pose(sample)
    result["motion_samples"] = len(samples)
    require(not errors, "Console error")
    # Keep the camera fixed and capture the closed pose before the block drops.
    supported = profile != "webgpu" or result["backend"] == "WebGPU"
    if supported:
        screenshot(page, result, update)
    else:
        result["reason"] = "WebGPU unavailable. The renderer used WebGL2."
    page.get_by_role("button", name="Drop test block").click()
    page.wait_for_function("window.__twin.browserContacts > 0")
    result["browser_local_contacts"] = page.evaluate("window.__twin.browserContacts")
    require(page.evaluate("window.__twin.lastState.contacts.length") == 0, "Contacts leaked to server state")
    sockets.clear()
    page.goto(url + query + "&mode=replay")
    page.wait_for_function("window.__twin?.ready && window.__twin.lastState.source === 'replay'")
    page.wait_for_function("window.__twin.lastState.joints.crank > 0.7")
    require(not sockets and slider.is_disabled(), "Static replay used a socket or accepted commands")
    check_pose(page.evaluate("window.__twin"))
    result["static_replay"] = True
    require(not errors, "Console error")
    result["status"] = ("recorded" if update else "pass") if supported else "unverified"


def run(update):
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    report = {"seed": SEED, "viewport": VIEWPORT, "profiles": [], "status": "fail"}
    try:
        glb = WEB / "dist/assets/gripper.opt.glb"
        report["glb_bytes"] = glb.stat().st_size
        require(0 < report["glb_bytes"] < 5_000_000, "GLB size exceeds the budget")
        with ExitStack() as stack:
            api_port = str(port())
            api = "http://127.0.0.1:" + api_port
            stack.enter_context(service("api", [sys.executable, "server/app.py", "--port", api_port],
                                        ROOT, api + "/health"))
            vite_port = str(port())
            url = "http://127.0.0.1:" + vite_port + "/"
            stack.enter_context(service("vite", [str(WEB / "node_modules/.bin/vite"), "preview", "--host",
                                                "127.0.0.1", "--strictPort", "--port", vite_port],
                                        WEB, url, {**os.environ, "TWIN_API": api}))
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(headless=True)
            stack.callback(browser.close)
            for profile in ("webgl2", "webgpu"):
                result = {"profile": profile, "status": "fail", "backend": "UNKNOWN"}
                report["profiles"].append(result)
                page = browser.new_page(viewport=VIEWPORT, device_scale_factor=1)
                page.set_default_timeout(30000)
                try:
                    reset = Request(url + "cmd", data=b'{"target":0}',
                                    headers={"Content-Type": "application/json"})
                    with HTTP.open(reset, timeout=5) as response:
                        require(response.status == 200, "Command proxy failed")
                    exercise(page, url, profile, result, update)
                except Exception as error:
                    result["error"] = str(error)
                finally:
                    page.close()
            statuses = {p["status"] for p in report["profiles"]}
            report["status"] = next(s for s in ("fail", "unverified", "recorded", "pass") if s in statuses)
    except Exception as error:
        report["error"] = str(error)
    finally:
        text = json.dumps(report, indent=2)
        (OUT / "report.json").write_text(text + "\n")
        print(text)
    return {"fail": 1, "unverified": 2}.get(report["status"], 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-goldens", action="store_true")
    sys.exit(run(parser.parse_args().update_goldens))
