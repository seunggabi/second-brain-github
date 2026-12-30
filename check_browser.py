"""Run only against a fresh, empty test repository."""
import os

from playwright.sync_api import expect, sync_playwright


target = os.environ.get("BRAIN_TEST_REPO")
if not target:
    raise SystemExit("Set BRAIN_TEST_REPO to an empty disposable private repository.")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    page.set_default_timeout(90000)
    page.goto("http://127.0.0.1:8765")
    page.wait_for_load_state("networkidle")
    print(page.locator("#status").inner_text(), flush=True)
    expect(page.locator("#status")).to_have_text("0 of 0 memories")
    expect(page.locator("#repo")).to_have_text("Private / " + target)
    for count, text in enumerate(["A car with four wheels", "Fresh bread recipe"], 1):
        page.click("#new")
        page.fill("#folder", "test")
        page.fill("#body", text)
        page.click("#entry .primary")
        expect(page.locator("article")).to_have_count(count)
    page.fill("#query", "automobile")
    page.select_option("#mode", "semantic")
    expect(page.locator("article small")).to_have_count(2)
    print(page.locator("#list").inner_text(), flush=True)
    expect(page.locator("article p").first).to_have_text("A car with four wheels")
    page.set_viewport_size({"width": 375, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator(".edit").first.click()
    page.fill("#body", "Electric vehicle")
    page.click("#entry .primary")
    expect(page.get_by_text("Electric vehicle", exact=True)).to_be_visible()
    page.on("dialog", lambda dialog: dialog.accept())
    for text in ["Electric vehicle", "Fresh bread recipe"]:
        page.locator("article").filter(has_text=text).locator(".danger").click()
        expect(page.get_by_text(text, exact=True)).to_have_count(0)
    expect(page.locator("#status")).to_have_text("0 of 0 memories")
    browser.close()
