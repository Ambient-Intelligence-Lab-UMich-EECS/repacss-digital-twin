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
PHOTO_MIN_F1 = .33
GLB_LIMIT = 5_000_000
METRICS = {
    "inletC": (18, 27, "°C"),
    "powerKW": (0, 12, "kW"),
    "utilisation": (0, 100, "%"),
}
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


def structural_edges(image):
    scaled = cv2.resize(image, (800, 600), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY)
    segments = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    edges = np.zeros(gray.shape, dtype=np.uint8)
    if segments is not None:
        for line in segments.reshape(-1, 4):
            if np.linalg.norm(line[:2] - line[2:]) > 40:
                x, y, u, v = np.rint(line).astype(int)
                cv2.line(edges, (x, y), (u, v), 1)
    return edges


def structural_f1(image, reference):
    a, b = structural_edges(image), structural_edges(reference)
    if not a.any() or not b.any():
        return 0.

    def matched(source, target):
        distance = cv2.distanceTransform(1-target, cv2.DIST_L2, 5)
        return float(np.mean(distance[source > 0] <= 6))

    precision, recall = matched(a, b), matched(b, a)
    return 2*precision*recall/(precision+recall) if precision+recall else 0.


def photo_match(image, refs):
    path = next(refs.glob("IMG_7624*.webp"), None)
    if not path:
        return {"status": "skipped" if refs.is_dir() else "unverified",
                "reason": "No local IMG_7624 reference in refs/repacss/enclosure"}
    reference = cv2.imread(str(path))
    require(reference is not None, "Unreadable IMG_7624")
    height, width = reference.shape[:2]
    resized = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    def edges(bgr):
        grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        canny = cv2.Canny(cv2.GaussianBlur(grey, (5, 5), 1), 48, 128)
        return cv2.cvtColor(canny, cv2.COLOR_GRAY2BGR)
    return {"status": "measured", "reference": path.name, "structural_f1": structural_f1(image, reference),
            "minimum_f1": PHOTO_MIN_F1, "edge_ssim": compare(edges(resized), edges(reference))["ssim"]}


class Unverified(Exception):
    """The profile has no matching backend or reference."""


def check_photo(result, image, refs, corners):
    result["photo_match"] = match = photo_match(image, refs)
    if match["status"] != "measured":
        match["status"] = "unverified"
        raise Unverified(match["reason"])
    require(match["structural_f1"] >= PHOTO_MIN_F1, "Aisle structural edge F1 below 0.33")
    expected = np.array([[567, 210], [657, 204], [563, 317], [649, 324]])
    require(np.shape(corners) == expected.shape, "Missing north door corners")
    match["max_corner_error_px"] = float(np.linalg.norm(corners-expected, axis=1).max())
    require(match["max_corner_error_px"] < 12, "Aisle door projection error")


def gpu_flags(platform, override=False):
    flags = ["--enable-gpu"]
    if platform == "darwin":
        flags.append("--use-angle=metal")
    if override:
        flags.extend(["--enable-unsafe-webgpu", "--ignore-gpu-blocklist"])
    return flags


def check_backend(page, result, stage):
    backend, seed = page.evaluate("[window.__twin.backend, window.__twin.seed]")
    result["backend"] = backend
    result.setdefault("backends", {})[stage] = backend
    require(seed == SEED, "Wrong seed")
    require(backend in ("WebGPU", "WebGL2"), "Unknown backend")
    if result["profile"] == "webgpu" and backend == "WebGL2":
        raise Unverified(f"WebGPU unavailable at {stage}. The renderer used WebGL2.")
    require(backend.lower() == result["profile"], "WebGL2 was not forced")


def screenshot(page, result, update):
    check_backend(page, result, "capture")
    name = result["profile"] + ".png"
    path, golden = OUT / name, GOLDEN / name
    page.locator("canvas").screenshot(path=str(path), animations="disabled")
    image = cv2.imread(str(path))
    require(image is not None and image.std() > 12, "Empty frame")
    assets = hashes(WEB / "dist/assets")
    result["sha256"] = assets
    check_backend(page, result, "golden")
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


def check_overlay(metric, frame, overlay, limits, colors):
    """Compare the viewer to the socket data, with independent units and limits."""
    lo, hi, unit = METRICS[metric]
    require(limits == [str(lo), f"{hi} {unit}"], f"Wrong {metric} legend")
    require(len(frame["racks"]) > 1 and frame["racks"].keys() == overlay.keys() == colors.keys(),
            "Rack set mismatch")
    expected = {}
    for key, readings in frame["racks"].items():
        value = readings[metric] * (100 if metric == "utilisation" else 1)
        expected[key] = min(1., max(0., (value-lo)/(hi-lo)))
        require(abs(expected[key]-overlay[key]) < 1e-6, f"Incorrect {metric} for {key}")
    # BGR channel difference measures the blue-to-orange direction independently
    # of exposure. Leave headroom for a 5 Hz tick during the screenshot.
    warmth = {k: float(rgb[2])-float(rgb[0]) for k, rgb in colors.items()}
    pairs = [(a, b) for a in expected for b in expected if expected[b]-expected[a] >= .15]
    require(pairs and all(warmth[b] > warmth[a]+1 for a, b in pairs), f"Wrong {metric} colour order")
    return {"racks": len(expected), "limits": limits, "ordered_pairs": len(pairs), "time": frame["t"]}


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

    def patches():
        image = cv2.imdecode(np.frombuffer(canvas.screenshot(), np.uint8), cv2.IMREAD_COLOR)
        samples = {}
        for rack in positions(layout, "rack"):
            rx, ry = int(w/2+rack["at"][0]*px), int(h/2-rack["at"][1]*px)
            samples[rack["id"]] = image[ry-5:ry+5, rx-10:rx+10].astype(np.float32)
        return samples

    natural = patches()[key]
    result["overlays"] = {}
    for metric in METRICS:
        page.locator(f'[data-metric="{metric}"]').click()
        page.wait_for_function("m => window.__twin.metric === m", arg=metric)
        legend = page.locator(".legend")
        require(legend.is_visible(), "Missing legend")
        limits = [legend.locator(f'[data-limit="{end}"]').inner_text() for end in ("min", "max")]
        samples = patches()
        frame, overlay = page.evaluate("[window.__twin.lastFacility, window.__twin.overlay]")
        received = next((f for f in reversed(frames) if f == frame), None)
        require(received is not None, "Overlay frame did not arrive on the facility socket")
        colors = {k: patch.mean(axis=(0, 1)) for k, patch in samples.items()}
        result["overlays"][metric] = check_overlay(metric, received, overlay, limits, colors)
        if metric == "inletC":
            page.wait_for_function("([id,v]) => Math.abs(window.__twin.overlay[id]-v) > .12",
                                   arg=[key, overlay[key]])
            change = float(np.abs(samples[key]-patches()[key]).mean())
            require(float(np.abs(natural-samples[key]).mean()) > 5 and change > 1,
                    "Rack colour did not follow live data")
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
        for suffix, channel in (("/ws/state", robot), ("/ws/facility", facility)):
            if ws.url.endswith(suffix):
                ws.on("framereceived", lambda payload, frames=channel: frames.append(json.loads(payload)))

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
    check_backend(page, result, "live")
    state = page.evaluate("window.__twin")
    result["asset"] = state["asset"]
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
    page.get_by_role("button", name="Drop test block").click()
    page.wait_for_function("window.__twin.browserContacts > 0 && window.__twin.blockHeight > .09")
    result["browser_local_contacts"] = page.evaluate("window.__twin.browserContacts")
    require(page.evaluate("window.__twin.lastState.contacts.length") == 0, "Contacts leaked to server state")

    sockets.clear()
    page.goto(url + query + "&mode=replay&view=robot")
    page.wait_for_function("window.__twin?.ready && window.__twin.lastState.source === 'replay'")
    check_backend(page, result, "replay")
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
    check_backend(page, result, "aisle")
    aisle = OUT / (profile+"-aisle.png")
    page.locator("canvas").screenshot(path=str(aisle))
    require(not errors, "Console error")
    check_photo(result, cv2.imread(str(aisle)), ROOT / "refs/repacss/enclosure",
                page.evaluate("window.__twin.doorCorners"))
    page.set_viewport_size(VIEWPORT)
    page.goto(url + query + "&view=robot")
    page.wait_for_function("window.__twin?.ready && window.__twin.fps > 0")
    check_backend(page, result, "robot")
    page.wait_for_function("""window.__twin.lastState.source === 'mujoco' && window.__twin.target === 1.6 &&
      window.__twin.lastState.joints.crank > 1.5999""")
    require(slider.input_value() == "1.6", "New client missed the shared target")
    screenshot(page, result, update)
    require(not errors, "Console error")
    result["status"] = "recorded" if update else "pass"


def run(update, override=False):
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    flags = gpu_flags(sys.platform, override)
    report = {"seed": SEED, "viewport": VIEWPORT, "profiles": [], "status": "fail",
              "platform": sys.platform, "gpu_override": override, "chromium_args": flags}
    try:
        glb = WEB / "dist/assets/gripper.opt.glb"
        report["glb_bytes"] = glb.stat().st_size
        require(0 < report["glb_bytes"] < GLB_LIMIT, "GLB size exceeds the budget")
        hall = glb.with_name("hall.opt.glb")
        report["hall_bytes"] = hall.stat().st_size
        require(0 < report["hall_bytes"] < GLB_LIMIT, "Hall exceeds the budget")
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
            browser = playwright.chromium.launch(headless=True, args=flags)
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
                except Unverified as error:
                    result.update(status="unverified", reason=str(error))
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
    parser.add_argument("--allow-unsafe-gpu", action="store_true",
                        help="Opt in to Chromium's unsafe WebGPU and GPU blocklist overrides")
    options = parser.parse_args()
    sys.exit(run(options.update_goldens, options.allow_unsafe_gpu))
