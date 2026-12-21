"""Exercise the real Streamlit page in a fresh Chrome profile and save the README screenshot."""

import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "app.py",
            f"--server.port={port}",
            "--server.headless=true",
            "--server.address=127.0.0.1",
            "--server.fileWatcherType=none",
        ],
        cwd=root,
    )
    try:
        for _ in range(100):
            try:
                with urlopen(url + "/_stcore/health", timeout=1) as health:
                    if health.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1420, "height": 1180})
            page.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(url + "/") else route.abort()
                ),
            )
            page.goto(url)
            page.set_default_timeout(30000)
            page.get_by_text("Use the fictional example", exact=True).click()
            page.get_by_text("Jordan Lee", exact=True).wait_for()
            posting = page.get_by_label("Job description (optional)")
            expect(posting).not_to_have_value("")
            page.get_by_role("button", name="Run audit").click()
            page.get_by_text("Skill evidence", exact=True).wait_for()
            expect(page.get_by_test_id("stMetricValue").nth(1)).to_have_text("69/100")
            page.mouse.move(5, 5)
            page.wait_for_timeout(650)
            assert not page.get_by_test_id("stException").count()
            (root / "docs").mkdir(exist_ok=True)
            page.screenshot(path=root / "docs" / "demo.png", animations="disabled")
            page.get_by_role("button", name="Clear session").click()
            expect(posting).to_have_value("")
            expect(page.get_by_test_id("stMetricValue")).to_have_count(0)
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    main()
