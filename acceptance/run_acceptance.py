"""Run the live and static browser checks against a local production build."""

import argparse
import hashlib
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
from scene import load_layout, positions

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
    for field in ("left", "right"):
        require(abs(joints[field] - slide) < .00025, f"Slide mismatch for {field}")
    expected = opening(SPEC, {"left": slide, "right": slide})
    require(abs(opening(SPEC, joints) - expected) < 0.0005, "MuJoCo pose mismatch")
    require(abs(state["opening"] - expected) < 0.0005, "Rendered pose mismatch")
    require(abs(state["opening"] - opening(SPEC, joints)) < .0005, "Rendered pose differs from simulation")


def hashes(folder):
    return {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ("hall.opt.glb", "gripper.opt.glb")}


def verify_golden(golden, assets):
    metadata = golden.with_suffix(".sha256.json")
    require(metadata.exists(), f"Missing {metadata}. Regenerate the golden with --update-goldens.")
    require(json.loads(metadata.read_text()) == assets, "Stale golden. The GLB digest changed.")


def check_replay(samples):
    require(len(samples) >= 3, "Insufficient replay samples")
    frames = [s["lastState"] for s in samples]
    require(all(f["source"] == "replay" for f in frames), "Unexpected live data")
    require(all(a["t"] < b["t"] for a, b in zip(frames, frames[1:])), "Replay time did not advance")
    angles = [f["joints"]["crank"] for f in frames]
    require(max(angles)-min(angles) > .4, "Frozen replay pose")
    for sample in samples:
        check_pose(sample)


def check_command(before, target, received, state):
    current = state["lastState"]
    require(current["t"] > before and current["source"] == "mujoco", "No live motion after POST")
    require(abs(current["joints"]["crank"] - target) < .0001, "Target missed")
    require(current in received, "Rendered frame did not arrive on the socket")
    require(any(before < f["t"] < current["t"] and abs(f["joints"]["crank"] - target) > .01
                for f in received), "Missing socket transient")
    check_pose(state)
    for i, joint in enumerate(SPEC["joints"][1:]):
        x = SPEC["parts"][i+2]["origin"][0] + joint["axis"][0]*current["joints"][joint["field"]]
        require(abs(x-state["colliderX"][i]) < .0001, "Stale Rapier finger collider")


def photo_match(image, refs):
    path = next(refs.glob("IMG_7624*.webp"), None)
    if not path:
        return {"status": "skipped", "reason": "No local IMG_7624 reference in refs/repacss/enclosure"}
    reference = cv2.imread(str(path))
    require(reference is not None, "Unreadable IMG_7624")
    height, width = reference.shape[:2]
    resized = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    def edges(bgr):
        grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        canny = cv2.Canny(cv2.GaussianBlur(grey, (5, 5), 1), 48, 128)
        return cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
    return {"status": "measured", "reference": path.name, "edge_ssim": compare(edges(resized), edges(reference))["ssim"]}


def screenshot(page, result, update):
    name = result["profile"] + ".png"
    path, golden = OUT / name, GOLDEN / name
    page.locator("canvas").screenshot(path=str(path), animations="disabled")
    image = cv2.imread(str(path))
    require(image is not None and image.std() > 12, "Empty frame")
    assets = hashes(WEB / "dist/assets")
    result["sha256"] = assets
    if update:
        GOLDEN.mkdir(exist_ok=True)
        result["golden"] = "recorded"
        golden.write_bytes(path.read_bytes())
        golden.with_suffix(".sha256.json").write_text(json.dumps(assets, indent=2)+"\n")
        return
    require(golden.exists(), f"Missing {golden}. Run with --update-goldens first.")
    verify_golden(golden, assets)
    result["diff"] = diff = compare(image, cv2.imread(str(golden)))
    require(diff["ssim"] >= 0.98 and diff["mean_abs_pixel_diff"] <= 2.5, "Golden mismatch")


def hall_checks(page, result, frames):
    layout = load_layout()
    info = page.evaluate("window.__twin")
    require(info["textures"]["hall"] and info["textures"]["robot"], "KTX2 materials failed to load")
    require(info["lastFacility"] in frames and info["link"] == "Live", "Missing live facility socket frame")
    page.locator('[data-view="walk"]').click()
    page.wait_for_function("window.__twin.view === 'walk'")
    start = page.evaluate("window.__twin.player")
    page.keyboard.down("w")
    page.wait_for_function("y => window.__twin.player.y >= y+5", arg=start["y"])
    page.keyboard.up("w")
    end = page.evaluate("window.__twin.player")
    page.keyboard.down("d")
    page.wait_for_function("window.__twin.player.x > .32")
    page.wait_for_timeout(500)
    page.keyboard.up("d")
    wall = page.evaluate("window.__twin.player")
    require(.32 < wall["x"] < layout["pod"]["aisle"]/2-.19 and end["y"] < 3.15, "Walk crossed a rack or door")
    result["walk_m"] = end["y"]-start["y"]
    page.locator('[data-door="D-N"]').click()
    page.wait_for_function("window.__twin.lastFacility.doors['D-N']")
    page.keyboard.down("w")
    page.wait_for_function("window.__twin.player.y > 3.65")
    page.keyboard.up("w")
    page.locator('[data-door="D-N"]').click()
    page.wait_for_function("!window.__twin.lastFacility.doors['D-N']")
    page.locator('[data-view="plan"]').click()
    page.wait_for_function("window.__twin.view === 'plan'")
    # Click the projected centre of a particular rack, without a test-only selection API.
    item = positions(layout, "rack")[4]
    canvas = page.locator("canvas")
    rect = canvas.bounding_box()
    w, h = rect["width"], rect["height"]
    rw, rd, _ = layout["room"]["size"]
    px = min(w/(rw+.6), h/(rd+.6))
    x, y = int(w/2+item["at"][0]*px), int(h/2-item["at"][1]*px)
    canvas.click(position={"x": x, "y": y})
    key = item["id"]
    page.wait_for_function("id => window.__twin.selected === id", arg=key)
    diagram = page.locator(f'[data-testid="elevation"][data-rack="{key}"]')
    require(diagram.is_visible() and diagram.locator("[data-u]").count() == 42, "Missing rack elevation")
    require(all(n["id"] in diagram.inner_text() for n in item["elevation"]), "Missing equipment")
    result["selected"] = key

    def patch():
        image = cv2.imdecode(np.frombuffer(canvas.screenshot(), np.uint8), cv2.IMREAD_COLOR)
        return image[y-6:y+6, x-12:x+12].astype(np.float32)

    natural = patch()
    page.locator('[data-metric="inletC"]').click()
    page.wait_for_function("window.__twin.metric === 'inletC'")
    first = patch()
    value = page.evaluate("id => window.__twin.overlay[id]", key)
    page.wait_for_function("([id,v]) => Math.abs(window.__twin.overlay[id]-v) > .12", arg=[key, value])
    second = patch()
    change = float(np.abs(first-second).mean())
    require(float(np.abs(natural-first).mean()) > 5 and change > 1, "Rack colour did not follow live data")
    result["overlay_pixel_change"] = change
    page.get_by_role("button", name="Natural").click()
    page.get_by_role("button", name="Gripper cart").click()
    page.wait_for_function("window.__twin.view === 'robot'")


def exercise(page, url, profile, result, update):
    errors, sockets, robot, facility = [], [], [], []
    result["console_errors"] = errors
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

    def socket_opened(ws):
        sockets.append(ws.url)
        channel = robot if ws.url.endswith("/ws/state") else facility
        ws.on("framereceived", lambda payload: channel.append(json.loads(payload)))

    page.on("websocket", socket_opened)
    page.add_init_script("""
        window.samples = [];
        function observe() {
          const s = window.__twin;
          if (s?.ready && s.lastState && s.lastState.t !== window.samples.at(-1)?.lastState.t)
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
    for endpoint in ("/ws/state", "/ws/facility"):
        require(any(ws.endswith(endpoint) for ws in sockets), "Missing socket "+endpoint)
    require(state["lastState"]["source"] == "mujoco", "Unexpected replay fallback: " + json.dumps({k: v for k, v in state.items() if k not in ("lastFacility",)})[:600])
    page.wait_for_function("t => window.__twin.lastState.t > t", arg=state["lastState"]["t"])
    hall_checks(page, result, facility)
    slider = page.locator("#target")
    result["poses"] = []
    for angle in (.37, 1.23, 0, .8, 1.6):
        before = robot[-1]["t"]
        with page.expect_response(lambda r: r.url.endswith("/cmd") and r.request.method == "POST") as posted:
            if angle in (0, 1.6):
                slider.press("Home" if angle == 0 else "End")
            else:
                slider.evaluate("""(el, angle) => {
                    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, angle);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }""", angle)
        response = posted.value
        require(response.ok and response.request.post_data_json == response.json() == {"target": angle},
                "Wrong command or acknowledgement")
        page.wait_for_function("""theta => window.__twin.lastState.source === 'mujoco'
          && window.__twin.lastFacility.target === theta
          && Math.abs(window.__twin.lastState.joints.crank - theta) < 0.0001""", arg=angle)
        current = page.evaluate("window.__twin")
        check_command(before, angle, robot, current)
        result["poses"].append({"target": angle, "opening": current["opening"],
                                "joints": current["lastState"]["joints"]})
        if angle == 0:
            page.get_by_role("button", name="Drop test block").click()
            page.wait_for_function("window.__twin.blockHeight !== null && window.__twin.blockHeight < 0")
            require(page.evaluate("window.__twin.browserContacts") == 0, "Open fingers caught the block")
    require(result["poses"][-1]["opening"] < .001, "The slider did not close the gripper")
    samples = page.evaluate("window.samples")
    for sample in samples:
        check_pose(sample)
    result["motion_samples"] = len(samples)
    require(not errors, "Console error")
    supported = profile != "webgpu" or result["backend"] == "WebGPU"
    page.get_by_role("button", name="Drop test block").click()
    page.wait_for_function("window.__twin.browserContacts > 0 && window.__twin.blockHeight > .09")
    result["browser_local_contacts"] = page.evaluate("window.__twin.browserContacts")
    require(page.evaluate("window.__twin.lastState.contacts.length") == 0, "Contacts leaked to server state")

    sockets.clear()
    page.goto(url + query + "&mode=replay&view=robot")
    page.wait_for_function("window.__twin?.ready && window.__twin.lastState.source === 'replay'")
    page.wait_for_function("window.samples.length > 2 && window.__twin.lastState.joints.crank > 0.7")
    require(not sockets and slider.is_disabled(), "Static replay used a socket or accepted commands")
    check_replay(page.evaluate("window.samples"))
    static = page.evaluate("window.__twin.lastFacility")
    require(static["source"] == "replay", "Missing facility replay")
    page.wait_for_function("t => window.__twin.lastFacility.t > t", arg=static["t"])
    result["static_replay"] = True
    page.set_viewport_size({"width": 800, "height": 600})
    page.goto(url + query + "&camera=IMG_7624&mode=replay")
    page.wait_for_function("window.__twin?.ready && window.__twin.fps > 0")
    aisle = OUT / (profile+"-aisle.png")
    page.locator("canvas").screenshot(path=str(aisle))
    result["photo_match"] = photo_match(cv2.imread(str(aisle)), ROOT / "refs/repacss/enclosure")
    require(not errors, "Console error")
    if supported:
        page.set_viewport_size(VIEWPORT)
        page.goto(url + query + "&view=robot")
        page.wait_for_function("""window.__twin?.ready && window.__twin.fps > 0 &&
          window.__twin.lastState.source === 'mujoco' && window.__twin.target === 1.6 &&
          window.__twin.lastState.joints.crank > 1.5999""")
        require(slider.input_value() == "1.6", "New client missed the shared target")
        screenshot(page, result, update)
    else:
        result["reason"] = "WebGPU unavailable. The renderer used WebGL2."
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
        hall = glb.with_name("hall.opt.glb")
        report["hall_bytes"] = hall.stat().st_size
        require(0 < report["hall_bytes"] <= 15_000_000, "Hall exceeds the budget")
        require(hashes(glb.parent) == hashes(ROOT / "artifacts"), "Stale web assets")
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
            browser = playwright.chromium.launch(headless=True, args=["--enable-gpu", "--use-angle=metal", "--enable-unsafe-webgpu", "--ignore-gpu-blocklist"])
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
