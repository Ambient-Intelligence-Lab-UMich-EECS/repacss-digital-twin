"""Record orbit drags for visual inspection on the browser host.

Run python -m tests.check_hall_drag after deploy/make_artifact.py.
"""

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from acceptance.run_acceptance import SEED, VIEWPORT, check_backend, gpu_flags
from contract import ROOT


def record(browser, url, profile):
    folder = ROOT / "build/drag" / profile
    page = browser.new_page(viewport=VIEWPORT, record_video_dir=folder, record_video_size=VIEWPORT)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("requestfailed", lambda request: errors.append(request.url))
    try:
        page.goto(f"{url}?renderer={profile}&seed={SEED}")
        page.wait_for_function("window.__twin?.ready && window.__twin.fps > 0")
        check_backend(page, {"profile": profile}, "orbit")
        assert page.evaluate("window.__twin.view === 'orbit' && window.__twin.link === 'Local replay'")
        rect = page.locator("canvas").bounding_box()
        x, y = rect["x"] + rect["width"]*.5, rect["y"] + rect["height"]*.5
        page.mouse.move(x, y)
        for zoom in (0, -500):
            if zoom:
                page.mouse.wheel(0, zoom)
            page.mouse.down()
            for direction in (-1, 1, 0):
                page.mouse.move(x + direction*rect["width"]*.16, y + direction*45, steps=60)
            page.mouse.up()
        assert not errors, errors
    finally:
        page.close()
        print(profile, page.video.path())


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    site = ROOT / "build/artifact"
    assert (site / "index.html").is_file(), "Run deploy/make_artifact.py first"
    handler = partial(SimpleHTTPRequestHandler, directory=site)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(headless=True, args=gpu_flags(sys.platform))
        try:
            for name in ("webgl2", "webgpu"):
                record(browser, f"http://127.0.0.1:{server.server_port}/", name)
        finally:
            browser.close()
            server.shutdown()
