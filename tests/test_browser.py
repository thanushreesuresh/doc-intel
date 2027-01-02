"""Run against a real API, separate worker process, PostgreSQL and Chromium."""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import PAPERS


def stop(process):
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


@pytest.mark.browser
def test_upload_question_and_cited_page(workspace):
    assert Path("frontend/dist/index.html").exists(), "Build frontend before the browser suite."
    models = os.getenv("DOCINTEL_E2E_MODELS") == "1"
    env = dict(os.environ, DOCINTEL_FILES=str(workspace.files), PDF_PARSER="docling" if models else "native",
               EMBEDDING_PROVIDER="bge" if models else "test", GENERATION_PROVIDER="test")
    with ExitStack() as resources:
        # Let the OS allocate a port, then pass the bound socket directly to Uvicorn.
        listener = resources.enter_context(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        api = subprocess.Popen([sys.executable, "-m", "uvicorn", "docintel.api:create_app", "--factory",
                                "--fd", str(listener.fileno())], env=env, pass_fds=(listener.fileno(),))
        resources.callback(stop, api)
        worker = subprocess.Popen([sys.executable, "-m", "docintel.worker"], env=env)
        resources.callback(stop, worker)
        for _ in range(80):
            try:
                if httpx.get(url + "/api/health", timeout=.5).is_success:
                    break
            except httpx.RequestError:
                pass
            time.sleep(.1)
        else:
            pytest.fail("API failed to start")

        playwright = resources.enter_context(sync_playwright())
        browser = playwright.chromium.launch()
        resources.callback(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.get_by_label("Select PDF files").set_input_files([PAPERS / "trial.pdf", PAPERS / "comparison.pdf"])
        trial = page.get_by_role("checkbox", name="trial.pdf")
        other = page.get_by_role("checkbox", name="comparison.pdf")
        expect(trial).to_be_enabled(timeout=600000 if models else 30000)
        expect(other).to_be_enabled(timeout=600000 if models else 30000)
        trial.check()
        expect(other).not_to_be_checked()
        page.get_by_label("Question", exact=True).fill("What was Group B's median latency at week 8?")
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(page.get_by_text("Median latency was 120 ms (Group: Group B, Visit: Week 8).", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("Reference", exact=True)).to_be_visible()
        expect(page.locator("blockquote")).to_contain_text("Median latency (ms): 120")
        cite = page.get_by_role("button", name="trial.pdf, PDF p. 4")
        expect(cite).to_be_visible(timeout=15000)
        cite.focus()
        page.keyboard.press("Enter")
        expect(page.locator("blockquote")).to_contain_text("Median latency (ms): 120")
        expect(page.get_by_label("Original PDF page 4")).to_have_attribute("data-state", "ready", timeout=15000)
        expect(page.get_by_label("Cited region")).to_be_visible()
        if screenshot := os.getenv("DOCINTEL_TEST_SCREENSHOT"):
            page.screenshot(path=screenshot)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.get_by_label("Question", exact=True).fill("What was Group B's median latency at week 12?")
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(page.get_by_role("heading", name="Evidence gap")).to_be_visible(timeout=15000)
        expect(cite).to_have_count(0)
        expect(page.locator("canvas")).to_have_count(0)
        assert errors == []
