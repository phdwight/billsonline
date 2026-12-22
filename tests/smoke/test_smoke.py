"""
Playwright smoke tests against a real local deployment.

Two layers:
1. A sweep of every top-level page — loads, screenshots, and error-checks each.
2. A minimal end-to-end flow (add participant -> create month -> view detail)
   exercising real form posts with CSRF enabled, screenshotting the populated
   month detail page.

Run via: bash scripts/smoke.sh   (builds billsonline:local, deploys, runs this)
"""
import json
import re

import pytest
from playwright.sync_api import Page, expect

from .conftest import ErrorMonitor, assert_page_healthy, snap

PAGES = [
    ("home", "/"),
    ("admin", "/admin"),
    ("new-month", "/months/new"),
    ("archived", "/months/archived"),
    ("participants", "/participants"),
    ("reports", "/reports"),
    ("settings", "/settings"),
]


@pytest.mark.smoke
@pytest.mark.parametrize("name,path", PAGES, ids=[p[0] for p in PAGES])
def test_page_renders_without_errors(page: Page, monitor: ErrorMonitor, base_url: str, name: str, path: str):
    response = page.goto(f"{base_url}{path}", wait_until="networkidle")
    assert response is not None and response.ok, f"{path} returned {response and response.status}"
    snap(page, name)
    assert_page_healthy(page, monitor, name)


@pytest.mark.smoke
def test_favicon_animates(page: Page, monitor: ErrorMonitor, base_url: str):
    """The canvas-driven favicon swaps in data-URL frames that change over time."""
    page.goto(f"{base_url}/", wait_until="networkidle")
    icon_href = "document.querySelector('link[rel=icon]').href"
    page.wait_for_function(f"{icon_href}.startsWith('data:image/png')")
    first = page.evaluate(icon_href)
    page.wait_for_function(f"{icon_href} !== {json.dumps(first)}", timeout=5000)
    assert_page_healthy(page, monitor, "favicon animation")


@pytest.mark.smoke
def test_month_creation_flow(page: Page, monitor: ErrorMonitor, base_url: str):
    # Add a participant through the real admin form (CSRF token included).
    page.goto(f"{base_url}/admin", wait_until="networkidle")
    form = page.locator(".card-header:has-text('Participants') + form")
    form.locator("input[name='name']").fill("Smoke Tester")
    form.locator("button[type='submit']").click()
    page.wait_for_load_state("networkidle")
    assert_page_healthy(page, monitor, "admin after add-participant")

    # Create a month; all participants are selected by default, but year and
    # the legacy amounts are required with no defaults.
    page.goto(f"{base_url}/months/new", wait_until="networkidle")
    page.locator("input[name='year']").fill("2026")
    page.locator("select[name='month']").select_option("1")
    page.locator("input[name='electricity_amount']").fill("1000")
    page.locator("input[name='water_amount']").fill("300")
    page.locator("input[name='internet_amount']").fill("500")
    page.locator("button:has-text('Create Month')").click()
    page.wait_for_load_state("networkidle")

    # Success redirects to the billing-periods home with a "Month created"
    # flash and a card linking to the new month.
    assert "Month created" in page.locator("body").inner_text(), (
        f"month creation did not confirm (url: {page.url})"
    )
    page.locator("a.month-card").first.click()
    page.wait_for_load_state("networkidle")
    assert re.search(r"/months/\d+", page.url), f"expected month detail page, got {page.url}"

    # Enter meter readings (tenths of a kWh: 1250 - 1000 = 250 / 10 = 25.00 kWh)
    # and confirm the live total updates before saving.
    page.locator("input[name^='previous_']").first.fill("1000")
    page.locator("input[name^='current_']").first.fill("1250")
    expect(page.locator("[data-total-usage]").first).to_have_text("25.00")
    page.locator("button:has-text('Save Readings')").click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("[data-total-usage]").first).to_have_text("25.00")
    snap(page, "month-detail")
    assert_page_healthy(page, monitor, "month detail")

    # Verify Ledger view total consumption summary and switch back to Grid.
    page.locator("label.seg-opt:has(input[name='bo-layout'][value='ledger'])").click()
    ledger_total = page.locator(".meter-ledger-grand")
    expect(ledger_total).to_be_visible()
    expect(ledger_total).to_contain_text("25.00")
    snap(page, "month-detail-ledger")
    assert_page_healthy(page, monitor, "month detail ledger")
    page.locator("label.seg-opt:has(input[name='bo-layout'][value='grid'])").click()

    # Home card shows the month's total consumption.
    month_url = page.url
    page.goto(f"{base_url}/", wait_until="networkidle")
    expect(page.locator("a.month-card").first).to_contain_text("25.00 kWh")
    snap(page, "home-populated")
    assert_page_healthy(page, monitor, "home with populated month")

    # Reports page displays consolidated KPIs, dual-axis trend, toggleable participant chart,
    # and the single unified Monthly Electricity Breakdown table without redundant sections.
    page.goto(f"{base_url}/reports/", wait_until="networkidle")
    kpi_strip = page.locator("#report-kpis")
    expect(kpi_strip).to_be_visible(timeout=10000)
    expect(kpi_strip).to_contain_text("₱1,800.00")
    expect(kpi_strip).to_contain_text("25.0 kWh")
    expect(kpi_strip).to_contain_text("₱40.00/kWh")
    expect(kpi_strip).to_contain_text("Smoke Tester")
    expect(page.locator("#total-usage-chart")).to_be_visible()
    expect(page.locator("#participant-usage-chart")).to_be_visible()
    participant_summary = page.locator("#participant-usage-summary")
    participant_summary.locator("table").wait_for(state="visible", timeout=10000)
    expect(participant_summary).to_contain_text("Smoke Tester")
    expect(participant_summary).to_contain_text("Jan 2026")
    expect(participant_summary).to_contain_text("25.0")
    expect(participant_summary).to_contain_text("₱40.00")
    expect(participant_summary).to_contain_text("Share")
    expect(participant_summary).to_contain_text("100.0%")
    expect(page.locator("#usage-chart-section")).to_have_count(0)
    expect(page.locator("#usage-summary")).to_have_count(0)
    expect(page.locator("#total-usage-summary")).to_have_count(0)
    page.locator("label.seg-opt:has(input[name='bo-usage-mode'][value='stacked'])").click()
    expect(page.locator("#participant-usage-chart")).to_be_visible()
    assert page.evaluate("() => localStorage.getItem('bo-usage-chart-mode')") == "stacked"
    assert page.evaluate("() => window.Chart.getChart('participant-usage-chart').config.type") == "bar"
    assert_page_healthy(page, monitor, "reports stacked mode")
    page.locator("label.seg-opt:has(input[name='bo-usage-mode'][value='lines'])").click()
    assert page.evaluate("() => localStorage.getItem('bo-usage-chart-mode')") == "lines"
    assert page.evaluate("() => window.Chart.getChart('participant-usage-chart').config.type") == "line"
    snap(page, "reports-populated")
    assert_page_healthy(page, monitor, "reports with populated month")

    # Archive the month and confirm home renders it as a greyed-out card with usage.
    page.goto(month_url, wait_until="networkidle")
    page.locator("form[action$='/archive'] button:has-text('Archive')").click()
    page.wait_for_load_state("networkidle")
    page.goto(f"{base_url}/", wait_until="networkidle")
    archived_cards = page.locator("a.month-card.is-archived")
    expect(archived_cards).to_have_count(1)
    expect(archived_cards.first).to_contain_text("25.00 kWh")
    snap(page, "home-archived")
    assert_page_healthy(page, monitor, "home with archived month")
