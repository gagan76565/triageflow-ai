"""Portfolio smoke test using only synthetic tickets."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("TRIAGE_BASE", "http://127.0.0.1:5000")
WORKSPACE = os.environ.get("TRIAGE_WORKSPACE_BASE")
SHOTS = os.environ.get("TRIAGE_SCREENSHOTS")


def capture(page, name):
    if SHOTS:
        folder = Path(SHOTS)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / f"{name}.png", animations="disabled")


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
    page = browser.new_page(viewport={"width": 1360, "height": 900}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto(BASE)
    expect(page.get_by_role("heading", name="Every ticket. A next step.")).to_be_visible()
    capture(page, "intake")
    page.get_by_role("button", name="Production outage").click()
    expect(page.get_by_role("heading", name="Routing recommendation")).to_be_visible()
    expect(page.get_by_text("Critical impact needs confirmation", exact=False)).to_be_visible()
    expect(page.get_by_text("dashboard is down", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="similar", exact=False).first).to_be_visible()
    page.get_by_text("View alternative categories").click()
    expect(page.locator(".score-list li")).to_have_count(3)
    original = page.locator(".route-preview strong").inner_text()
    page.get_by_label("Category", exact=True).select_option("Billing")
    expect(page.locator(".route-preview strong")).to_have_text("Billing → Finance Team")
    expect(page.get_by_role("heading", name="Bug Report", exact=True)).to_be_visible()
    page.get_by_role("button", name="Reset category").click()
    expect(page.locator(".route-preview strong")).to_have_text(original)
    expect(page.get_by_role("button", name="Reset category")).to_be_disabled()
    capture(page, "evidence")
    page.get_by_role("link", name="Explore the sample queue").click()
    expect(page.get_by_role("heading", name="Support queue")).to_be_visible()
    expect(page.locator("tbody tr")).to_have_count(6)
    capture(page, "queue")
    page.locator("tbody td a").first.click()
    first_category = page.get_by_label("Category", exact=True).input_value()
    page.get_by_label("Category", exact=True).select_option("How-To Question")
    expect(page.locator(".route-preview strong")).to_have_text("How-To Question → Customer Success")
    page.reload()
    expect(page.get_by_label("Category", exact=True)).to_have_value(first_category)
    page.get_by_role("link", name="Support queue").click()
    expect(page.locator("tbody tr")).to_have_count(6)
    page.get_by_label("Focus queue").select_option("overdue")
    page.get_by_role("button", name="Filter").click()
    expect(page.locator("tbody tr")).to_have_count(1)
    for width in (375, 768, 1360):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"horizontal page overflow at {width}"
    assert page.locator(".pagehead").evaluate("node => getComputedStyle(node).animationName") == "none"

    if WORKSPACE:
        page.goto(WORKSPACE + "/dashboard")
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        page.get_by_label("Owner passphrase").fill(os.environ["TRIAGE_TEST_PASSWORD"])
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Support queue")).to_be_visible()
        page.get_by_role("link", name="Intake").click()
        page.get_by_role("button", name="Production outage").click()
        expect(page.get_by_role("heading", name="Review and route")).to_be_visible()
        page.get_by_label("Category", exact=True).select_option("Billing")
        page.get_by_label("Team", exact=True).select_option("Finance Team")
        page.get_by_label("Status", exact=True).select_option("Resolved")
        page.get_by_label("Decision note (optional)").fill("Verified with the incident owner.")
        page.get_by_role("button", name="Save review").click()
        expect(page.get_by_text("Verified with the incident owner.", exact=True)).to_be_visible()
        expect(page.get_by_text("Open → Resolved", exact=False)).to_be_visible()
        expect(page.get_by_text("Category: Bug Report → Billing", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Billing", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Bug Report", exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_label("Category", exact=True)).to_have_value("Billing")
        capture(page, "decision")
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    assert not errors, errors
    browser.close()
print("Browser checks passed: incident evidence, related reports, filtering, mobile width, reduced motion"
      + (", sign-in, and audited resolution." if WORKSPACE else "."))
