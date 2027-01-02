"""Run against a real API, separate worker process, PostgreSQL and Chromium."""
from contextlib import ExitStack
import os
from pathlib import Path
import re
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


@pytest.fixture
def workspace_url(workspace):
    assert Path("frontend/dist/index.html").exists(), "Build frontend before the browser suite."
    models = os.getenv("DOCINTEL_E2E_MODELS") == "1"
    env = dict(os.environ, DOCINTEL_FILES=str(workspace.files), PDF_PARSER="docling" if models else "native",
               EMBEDDING_PROVIDER="bge" if models else "test",
               GENERATION_PROVIDER="openai" if os.getenv("DOCINTEL_BROWSER_OPENAI") == "1" else "test")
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

        yield url


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser.new_page(viewport={"width": 1440, "height": 900})
        finally:
            browser.close()


@pytest.mark.browser
def test_upload_question_and_cited_page(workspace_url, page):
    check_citation_journey(workspace_url, page, models=os.getenv("DOCINTEL_E2E_MODELS") == "1")


def check_citation_journey(url, page, *, models=False):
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
    answer = page.locator('.questions [aria-live="polite"]')
    expect(answer.locator("div > p").filter(has_text=re.compile(r"\b120\s*(ms|milliseconds?)\b", re.I)).first).to_be_visible(timeout=90000)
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
    expect(page.get_by_role("heading", name="Evidence gap")).to_be_visible(timeout=90000)
    expect(cite).to_have_count(0)
    expect(page.locator("canvas")).to_have_count(0)
    assert errors == []


@pytest.mark.browser
def test_individual_upload_retry_and_partial_answer(workspace_url, page, mixed_scan):
    attempts = {"trial.pdf": 0, "comparison.pdf": 0, "mixed.pdf": 0}

    def upload(route):
        if route.request.method == "POST":
            for name in attempts:
                if f'filename="{name}"'.encode() in route.request.post_data_buffer:
                    attempts[name] += 1
                    if name == "mixed.pdf" and attempts[name] == 1:
                        route.fulfill(status=503, json={"detail": "Upload unavailable"})
                        return
        route.continue_()

    page.route("**/api/documents", upload)
    page.goto(workspace_url)
    page.get_by_label("Question", exact=True).fill("What happened at weeks 8 and 12?")
    ask = page.get_by_role("button", name="Ask", exact=True)
    expect(ask).to_be_disabled()
    page.get_by_label("Select PDF files").set_input_files([PAPERS / "trial.pdf", mixed_scan, PAPERS / "comparison.pdf"])
    failed = page.get_by_role("alert").filter(has_text="mixed.pdf")
    expect(failed).to_contain_text("Upload unavailable")
    trial = page.get_by_role("checkbox", name="trial.pdf")
    expect(trial).to_be_enabled(timeout=30000)
    trial.check()
    expect(page.get_by_role("checkbox", name="comparison.pdf")).to_be_enabled(timeout=30000)
    failed.get_by_role("button", name="Retry upload").click()
    expect(page.get_by_role("checkbox", name="mixed.pdf")).to_be_enabled(timeout=30000)
    expect(trial).to_be_checked()
    assert attempts == {"trial.pdf": 1, "comparison.pdf": 1, "mixed.pdf": 2}
    docs = page.request.get(workspace_url + "/api/documents").json()
    version = next(d["version_id"] for d in docs if d["filename"] == "trial.pdf")
    citation = {"id": "fixture-row", "version_id": version, "page": 4, "filename": "trial.pdf",
                "text": "Group: Group B | Visit: Week 8 | Median latency (ms): 120", "section": "Results", "region": None}
    protocol = dict(citation, id="protocol", page=1, section="Trial protocol",
                    text="Latency study using a synthetic workload.")
    partial = {"status": "partial", "question": "What happened at weeks 8 and 12?", "coverage": [],
               "version_ids": [version], "provider": "test",
               "claims": [{"text": "Group B recorded 120 ms at week 8.", "citations": [citation]},
                          {"text": "The study used a synthetic workload.", "citations": [protocol]}],
               "gaps": ["Week 12 was not reported."]}
    retried = False

    def retry(route):
        nonlocal retried
        retried = True
        route.fulfill(status=202, json={"job_id": "question-test"})

    def status(route):
        route.fulfill(json={"status": "done" if retried else "failed", "result_id": "question-test",
                            "error": None if retried else "The provider is unavailable."})

    page.route("**/api/analyses", lambda r: r.fulfill(status=202, json={"job_id": "question-test"}))
    page.route("**/api/jobs/question-test", status)
    page.route("**/api/jobs/question-test/retry", retry)
    page.route("**/api/analyses/question-test", lambda r: r.fulfill(json=partial))
    ask.click()
    expect(page.get_by_role("alert")).to_contain_text("The provider is unavailable.")
    expect(page.get_by_role("heading", name="Answer", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Retry question").click()
    expect(page.get_by_text(partial["claims"][0]["text"], exact=True)).to_be_visible()
    expect(page.get_by_text(partial["gaps"][0], exact=True)).to_be_visible()
    expect(page.locator("blockquote")).to_have_text(citation["text"])
    expect(page.get_by_label("Original PDF page 4")).to_have_attribute("data-state", "ready")
    expect(page.get_by_label("Cited region")).to_have_count(0)
    page.get_by_role("button", name="trial.pdf, PDF p. 1").focus()
    page.keyboard.press("Enter")
    expect(page.locator("blockquote")).to_have_text(protocol["text"])
    expect(page.get_by_label("Original PDF page 1")).to_have_attribute("data-state", "ready")
    trial.uncheck()
    expect(ask).to_be_disabled()
    expect(page.locator("blockquote")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("DOCINTEL_COMPOSE_URL"), reason="requires a fresh Compose project")
def test_clean_compose_workspace(page):
    url = os.environ["DOCINTEL_COMPOSE_URL"].rstrip("/")
    response = page.request.get(url + "/api/documents")
    assert response.ok and response.json() == [], "Use a fresh Compose project with empty volumes"
    check_citation_journey(url, page, models=os.getenv("DOCINTEL_E2E_MODELS") == "1")
