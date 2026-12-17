"""After make pages, run python -m tests.check_sensors on a browser host."""

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from acceptance.run_acceptance import SEED, VIEWPORT, gpu_flags
from contract import ROOT

BASE = "/repacss-digital-twin/"


class Pages(SimpleHTTPRequestHandler):
    def do_GET(self):
        if not self.path.startswith(BASE):
            self.send_error(404)
            return
        self.path = "/" + self.path[len(BASE):]
        super().do_GET()


def check(page, url):
    errors, requests, sockets = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("requestfailed", lambda request: errors.append(request.url))
    page.on("request", lambda request: requests.append(request.url))
    page.on("websocket", lambda ws: sockets.append(ws.url))
    page.goto(url + "?renderer=webgl2")
    ready = "window.__twin?.ready && window.__twin.fps > 0"
    page.wait_for_function(ready)
    assert page.evaluate("window.__twin.link") == "Local replay"
    assert page.evaluate("window.__twin.seed") == SEED
    assert page.evaluate("window.__twin.lastState === null && !window.__twin.focus")
    assert page.get_by_role("button", name="Gripper cart").count() == 0
    pin = page.locator(".sensor-pin")
    pin.wait_for()
    assert "TEMP-1" in pin.inner_text()
    assert page.locator(".sensor-readings button").count() == 6
    page.locator('[data-sensor="TEMP-1"]').click()
    page.wait_for_function("Math.abs(parseFloat(document.querySelector('.sensor-pin').style.top)-50) < .1")
    page.locator("#sensor-position").press("End")
    page.get_by_role("button", name="1 Hz", exact=True).click()
    page.locator("#sensor-alarm").press("Home")
    page.wait_for_function("document.querySelectorAll('.sensor-readings .alarm').length === 6")
    page.get_by_role("button", name="Hide in 3D").click()
    pin.wait_for(state="hidden")
    page.reload()
    page.wait_for_function(ready)
    assert page.evaluate("window.__twin.sensorStates['TEMP-1'].settings") == {
        "visible": False, "mount": "CEILING-3", "hz": 1, "threshold": 18}
    assert not pin.is_visible()
    page.keyboard.press("s")
    page.locator('[data-testid="elevation"]').wait_for()
    page.get_by_role("button", name="Sensors", exact=True).click()
    page.get_by_role("button", name="Show in 3D").click()
    pin.wait_for()
    page.locator('[data-view="walk"]').click()
    page.keyboard.down("s")
    page.wait_for_function("window.__twin.player.y < -2.65")
    page.keyboard.up("s")
    assert page.locator("#sensor-panel").is_visible()
    assert not sockets and not errors, (sockets, errors)
    assert all(r.startswith(url) for r in requests if r.startswith("http"))
    assert not any(r.endswith(("gripper.opt.glb", "replay.jsonl")) for r in requests)


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    folder = ROOT / "build/pages"
    assert (folder / "index.html").is_file(), "Run make pages first"
    handler = partial(Pages, directory=folder)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(headless=True, args=gpu_flags(sys.platform))
        try:
            check(browser.new_page(viewport=VIEWPORT), f"http://127.0.0.1:{server.server_port}{BASE}")
        finally:
            browser.close()
            server.shutdown()
