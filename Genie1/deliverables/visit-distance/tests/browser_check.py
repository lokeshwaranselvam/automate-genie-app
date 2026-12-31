"""UI regression checks. All network traffic is mocked; no live credentials."""
import copy
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "visit-distance.html").read_text(encoding="utf-8")
PERSON = {"name": "EMP-SELF", "employee_name": "Test employee", "user_id": "self@example.test", "company": "Company"}


def point(name, kind, hour):
    return {"visit": name, "event": name, "kind": kind, "time": "2026-12-07 " + hour + ":00:00", "coordinates": [12, 77], "issue": ""}


POINTS = [point("IN", "check_in", "09"), point("E1", "event", "10"), point("E2", "event", "11"), point("OUT", "check_out", "18")]
LEGS = [{"id": POINTS[i]["visit"], "from": POINTS[i-1], "to": POINTS[i], "status": "ready", "error": "", "kind": "return" if i == 3 else "event"} for i in range(1, 4)]
for leg in LEGS:
    leg["signed_payload"] = json.dumps({key: value for key, value in leg.items() if key not in ("signed_payload", "signature")})
    leg["signature"] = "test-signature"


def card(name, tab, legs):
    return {"id": name, "title": "Customer " + name, "type": "Public", "category": "Site Visit", "tab": tab,
            "time": "2026-12-07 10:00:00", "location": "Saved ERP address", "leg_ids": legs,
            "is_verified": False, "notes": ["Saved meeting notes"]}


REPORT = {"api_version": 3, "employee": PERSON, "from_date": "2026-12-01", "to_date": "2026-12-31",
          "cards": [card("E1", "completed", ["E1"]), card("E2", "verification", ["E2"]), card("S", "scheduled", []), card("O", "overdue", [])],
          "legs": LEGS, "warnings": [], "verification_available": True, "fingerprint": "snapshot",
          "calculation_token": "signed-token", "google_configured": True}
REPORT["cards"][0]["location"] = '<img src=x onerror="window.injected=true">'


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("VD_BROWSER_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"), headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        mode = {"fail": False, "stale": False, "guest": False, "empty": False, "trainee": True}
        calls = []

        def route_request(route):
            req = route.request
            if urlparse(req.url).path == "/GOVHP":
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML)
                return
            if urlparse(req.url).path != "/api/method/visit_distance_report":
                route.fulfill(status=404, body="")
                return
            values = {key: values[0] for key, values in parse_qs(req.post_data or urlparse(req.url).query).items()}
            action = values["action"]
            calls.append((action, values))
            if mode["guest"]:
                route.fulfill(status=403, json={"exc_type": "PermissionError"})
                return
            if action == "bootstrap":
                result = {"api_version": 3, "from_date": "2026-12-01", "to_date": "2026-12-31", "employee": PERSON["name"],
                          "current_employee": PERSON, "can_select_employee": mode["trainee"], "batch_size": 3, "csrf_token": "csrf-from-api"}
            elif action == "employees":
                # Reproduce the original failure: empty employee list must not
                # prevent the signed-in employee from loading or being selected.
                query = values.get("search", "").lower()
                rows = [PERSON, {"name": "EMP-TEAM", "employee_name": "Test teammate", "company": "Company"}] if "test" in query else []
                result = {"employees": rows, "has_more": False}
            elif action == "fetch":
                assert values["employee"] == "EMP-SELF"
                result = copy.deepcopy(REPORT)
                result["from_date"] = values["from_date"]
                result["to_date"] = values["to_date"]
                if mode["empty"]:
                    result["cards"] = []
                    result["legs"] = []
            elif action == "calculate":
                assert req.method == "POST"
                assert req.headers.get("x-frappe-csrf-token") == "csrf-from-api"
                assert values["calculation_token"] == "signed-token"
                assert "key" not in values and "coordinates" not in values
                if mode["stale"]:
                    route.fulfill(status=417, json={"exc_type": "ValidationError", "_server_messages": json.dumps([json.dumps({"message": "Journey records changed. Refresh the visits."})])})
                    return
                results = []
                for signed in json.loads(values["signed_legs"]):
                    name = json.loads(signed["payload"])["id"]
                    leg = next(leg for leg in LEGS if leg["id"] == name)
                    # Frappe decodes the signed, sorted JSON payload. Point values
                    # stay identical while object property insertion order changes.
                    reordered_from = json.loads(json.dumps(leg["from"], sort_keys=True))
                    reordered_to = json.loads(json.dumps(leg["to"], sort_keys=True))
                    assert list(reordered_from) != list(leg["from"])
                    item = {"id": name, "from": reordered_from, "to": reordered_to, "status": "ok", "meters": 1234}
                    if mode["fail"] and name == "E2":
                        item.update({"status": "failed", "error": "Google route: ZERO_RESULTS"})
                        item.pop("meters")
                    results.append(item)
                result = {"results": results}
            else:
                raise AssertionError(action)
            route.fulfill(status=200, json={"message": result})

        page.route("**/*", route_request)
        page.goto("https://erp.example.test/GOVHP")
        page.wait_for_function("document.querySelector('#sv-total').textContent==='3.70 km' && !document.querySelector('#sv-refresh').disabled")
        assert page.locator("#sv-cards .sv-card").count() == 2
        assert page.locator('[role="tab"]').count() == 0
        assert page.locator("#sv-result-count").inner_text() == "2 completed events"
        assert "Customer E2" in page.locator("#sv-cards").inner_text()
        assert "Customer S" not in page.locator("#sv-cards").inner_text()
        assert "Customer O" not in page.locator("#sv-cards").inner_text()
        assert not any(action == "employees" for action, _ in calls)
        assert page.locator("#sv-app img").count() == 0
        assert page.locator("h1").inner_text() == "Completed Visits"
        assert "1. Fetch" not in page.locator("body").inner_text()
        page.locator(".sv-report-button").first.click()
        assert page.locator("#sv-report-dialog").is_visible()
        assert "Saved meeting notes" in page.locator("#sv-report-content").inner_text()
        page.locator('[data-close="report-dialog"]').click()
        page.locator("#sv-search").fill("Customer E2")
        assert page.locator("#sv-cards .sv-card").count() == 1
        page.locator("#sv-search").fill("")
        output = Path(os.environ.get("TEMP", ".")) / "visit-distance-preview"
        output.mkdir(exist_ok=True)
        page.screenshot(path=str(output / "desktop.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=str(output / "mobile.png"))
        page.locator("#sv-open-filter").click()
        page.wait_for_function("document.querySelector('#sv-employee-note').textContent.includes('No matching')")
        assert page.locator("#sv-employee").input_value() == "EMP-SELF"
        search = page.locator("#sv-employee-search")
        search.fill("Test")
        page.locator("#sv-employee-suggestions [role=option]").first.wait_for()
        assert page.locator("#sv-employee-suggestions [role=option]").count() == 2
        assert search.get_attribute("aria-expanded") == "true"
        assert page.locator("#sv-employee").input_value() == ""
        search.press("ArrowDown")
        search.press("Enter")
        assert page.locator("#sv-employee").input_value() == "EMP-SELF"
        assert not page.locator("#sv-employee-suggestions").is_visible()
        assert "Selected: Test employee" in page.locator("#sv-selected-employee").inner_text()
        search.fill("missing")
        page.wait_for_function("document.querySelector('#sv-employee-suggestions').textContent.includes('No matching')")
        assert page.locator("#sv-employee").input_value() == ""
        search.fill("Test")
        page.locator("#sv-employee-suggestions [role=option]").first.wait_for()
        page.locator("#sv-employee-suggestions [role=option]").first.click()
        assert page.locator("#sv-employee").input_value() == "EMP-SELF"
        page.locator("#sv-from").fill("2026-07-01")
        page.locator("#sv-apply").click()
        page.wait_for_function("document.querySelector('#sv-total').textContent==='3.70 km' && !document.querySelector('#sv-refresh').disabled")
        assert "Period travelled" in page.locator("#sv-total-label").inner_text()
        assert any(action == "fetch" and values["from_date"] == "2026-07-01" for action, values in calls)

        mode["fail"] = True
        page.locator("#sv-refresh").click()
        page.wait_for_function("document.querySelector('#sv-total').textContent==='2.47 km' && !document.querySelector('#sv-refresh').disabled")
        assert "Partial" in page.locator("#sv-total-label").inner_text()
        assert "ZERO_RESULTS" in page.locator("#sv-cards").inner_text()
        assert page.locator("#sv-retry").is_visible()
        mode["fail"] = False
        page.locator("#sv-retry").click()
        page.wait_for_function("document.querySelector('#sv-total').textContent==='3.70 km' && !document.querySelector('#sv-refresh').disabled")
        assert [json.loads(item["payload"])["id"] for item in json.loads(calls[-1][1]["signed_legs"])] == ["E2"]

        mode["stale"] = True
        page.locator("#sv-refresh").click()
        page.wait_for_function("document.querySelector('#sv-status').textContent.includes('Journey records changed')")
        assert page.locator("#sv-total").inner_text() != "0.00 km"
        mode["stale"] = False
        mode["empty"] = True
        page.locator("#sv-refresh").click()
        page.wait_for_function("document.querySelector('#sv-total').textContent==='0.00 km' && !document.querySelector('#sv-refresh').disabled")
        assert "No completed events were recorded" in page.locator("#sv-cards").inner_text()
        mode["trainee"] = False
        page.reload()
        page.wait_for_function("document.querySelector('#sv-total').textContent==='0.00 km'")
        page.locator("#sv-open-filter").click()
        assert not page.locator("#sv-employee-field").is_visible()
        page.locator('[data-close="filter-dialog"]').click()
        page.set_viewport_size({"width": 320, "height": 640})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        mode["guest"] = True
        page.reload()
        page.wait_for_function("document.querySelector('#sv-status').textContent.includes('Access denied')")
        assert page.locator("#sv-open-filter").is_disabled()
        assert not errors, errors
        browser.close()
        print("PASS: completed-only list including pending verification, no status tabs, employee suggestions, mouse/keyboard selection, reordered JSON keys, exact distances, report, filters, retry, explicit route errors, responsive layout and access states.")
        print("Screenshots:", output)


if __name__ == "__main__":
    run()
