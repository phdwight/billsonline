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
    ("offline", "/offline"),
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


@pytest.mark.smoke
def test_pwa_manifest_and_icons(page: Page, monitor: ErrorMonitor, base_url: str):
    manifest_resp = page.request.get(f"{base_url}/manifest.webmanifest")
    assert manifest_resp.ok, f"manifest returned {manifest_resp.status}"
    assert manifest_resp.headers.get("content-type", "").startswith("application/manifest+json")
    manifest = manifest_resp.json()
    assert manifest["display"] == "standalone"
    assert manifest["display_override"] == ["standalone", "minimal-ui"]
    assert manifest["scope"] == "/"
    assert manifest["start_url"] == "/"
    assert len(manifest["icons"]) >= 4
    for icon in manifest["icons"]:
        icon_resp = page.request.get(f"{base_url}{icon['src']}")
        assert icon_resp.ok, f"icon {icon['src']} returned {icon_resp.status}"
        assert icon_resp.headers.get("content-type", "").startswith("image/png")

    assert len(manifest["shortcuts"]) >= 3
    for shortcut in manifest["shortcuts"]:
        sc_resp = page.request.get(f"{base_url}{shortcut['url']}", max_redirects=0)
        assert sc_resp.status == 200, f"shortcut {shortcut['url']} returned {sc_resp.status}"
        for icon in shortcut["icons"]:
            sc_icon_resp = page.request.get(f"{base_url}{icon['src']}")
            assert sc_icon_resp.ok and sc_icon_resp.headers.get("content-type", "").startswith("image/png")

    sw_resp = page.request.get(f"{base_url}/sw.js")
    assert sw_resp.ok, f"sw.js returned {sw_resp.status}"
    assert sw_resp.headers.get("content-type", "").startswith("text/javascript")
    assert "no-cache" in sw_resp.headers.get("cache-control", "")
    assert sw_resp.headers.get("service-worker-allowed") == "/"

    monitor.assert_clean("pwa manifest and icons")


@pytest.mark.smoke
def test_pwa_service_worker_and_offline(page: Page, monitor: ErrorMonitor, base_url: str):
    page.goto(f"{base_url}/", wait_until="networkidle")
    page.wait_for_function(
        "async () => { const reg = await navigator.serviceWorker.ready; return Boolean(reg && navigator.serviceWorker.controller); }",
        timeout=15000,
    )
    scope = page.evaluate("async () => (await navigator.serviceWorker.ready).scope")
    assert scope.endswith("/"), f"expected root scope, got {scope!r}"

    # First visit: "/" was loaded before the worker controlled the page, so no
    # navigation handler ever saw it. The worker caches it at install instead.
    # It is deliberately not revisited online before the offline checks below.
    home_precached = page.evaluate(
        """async () => {
            const name = (await caches.keys()).find((k) => k.startsWith('billsonline-runtime-v'));
            if (!name) return null;
            const hit = await (await caches.open(name)).match('/');
            return hit ? { status: hit.status, type: hit.headers.get('content-type') } : null;
        }"""
    )
    assert home_precached is not None, "home page was not cached on the first visit"
    assert home_precached["status"] == 200
    assert home_precached["type"].startswith("text/html")

    # Visit /settings/ and /reports/ under SW control so they are cached in RUNTIME_CACHE.
    page.goto(f"{base_url}/settings/", wait_until="networkidle")
    page.goto(f"{base_url}/reports/", wait_until="networkidle")
    cache_keys = page.evaluate("async () => await caches.keys()")
    assert any(k.startswith("billsonline-static-v") for k in cache_keys), cache_keys
    assert any(k.startswith("billsonline-runtime-v") for k in cache_keys), cache_keys
    assert_page_healthy(page, monitor, "pwa online ready")

    try:
        page.context.set_offline(True)

        # Unvisited write-only route should fall back to precached /offline.
        page.goto(f"{base_url}/months/new", wait_until="domcontentloaded")
        expect(page.locator("h1")).to_have_text("You're offline")
        expect(page.locator("#pwa-offline-banner")).to_be_visible()

        # Home, visited only once before the worker took control, renders from RUNTIME_CACHE.
        page.goto(f"{base_url}/", wait_until="domcontentloaded")
        expect(page.locator("h1")).to_have_text("Billing Periods")
        expect(page.locator("#pwa-offline-banner")).to_be_visible()
        assert page.evaluate("() => document.body.classList.contains('is-offline')") is True

        # Cached /settings/ disables POST submit & auto-submitting file input while offline.
        page.goto(f"{base_url}/settings/", wait_until="domcontentloaded")
        expect(page.locator("#db-file-input")).to_be_disabled()
        expect(page.locator("label.file-input-label")).to_have_class(re.compile(r"is-offline-disabled"))
        assert page.locator("form[method='post'] button[type='submit']").first.is_disabled() is True

        # Cached /reports/ keeps GET "Generate Report" button enabled and returns 503 JSON for uncached data.
        page.goto(f"{base_url}/reports/", wait_until="domcontentloaded")
        expect(page.locator("#report-form button[type='submit']")).to_be_enabled()
        report_offline = page.evaluate(
            """async () => {
                const r = await fetch('/reports/data?from_year=2099&from_month=1&to_year=2099&to_month=1');
                return { status: r.status, body: await r.json() };
            }"""
        )
        assert report_offline["status"] == 503
        assert "offline" in report_offline["body"]["error"].lower()

        assert monitor.page_errors == [], f"uncaught page errors while offline: {monitor.page_errors}"
    finally:
        page.context.set_offline(False)

    # Clear intentional offline disconnect console/resource noise before online recovery check.
    monitor.console_errors.clear()
    monitor.bad_responses.clear()
    page.goto(f"{base_url}/", wait_until="networkidle")
    expect(page.locator("#pwa-offline-banner")).to_be_hidden()
    assert page.evaluate("() => document.body.classList.contains('is-offline')") is False
    assert_page_healthy(page, monitor, "pwa online recovery")

    # Simulate multi-tab controllerchange hiding an open update banner without reloading.
    banner_hidden = page.evaluate(
        """() => {
            const banner = document.getElementById('pwa-update-banner');
            banner.hidden = false;
            navigator.serviceWorker.dispatchEvent(new Event('controllerchange'));
            return banner.hidden;
        }"""
    )
    assert banner_hidden is True
