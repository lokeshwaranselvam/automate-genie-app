"""RestrictedPython execution against mocked Frappe APIs; no real Google calls."""
import calendar
import hashlib
import json
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock

from RestrictedPython import compile_restricted
from RestrictedPython.Guards import safe_builtins, safer_getattr, guarded_iter_unpack_sequence


class ReportError(Exception):
    pass


class AccessError(ReportError):
    pass


class Row(dict):
    __getattr__ = dict.get

    def check_permission(self, kind):
        if self.get("denied"):
            raise AccessError("Employee permission denied")


def getdate(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def throw(message, error=ReportError):
    raise error(message)


def load_module():
    module = types.ModuleType("report_test")
    person = Row(name="EMP-SELF", employee_name="Self", user_id="self@example.test", company="Company")
    frappe = types.SimpleNamespace(
        session=Row(user="self@example.test", csrf_token="test-csrf"),
        db=types.SimpleNamespace(get_value=Mock(return_value="EMP-SELF"), exists=Mock(return_value=False), count=Mock(return_value=0), sql=Mock(return_value=[])),
        get_doc=Mock(return_value=person), get_all=Mock(return_value=[]), get_list=Mock(return_value=[]),
        make_get_request=Mock(), call=Mock(return_value={"verification_policy": {"visible": False, "categories": []}}),
        response={}, form_dict={"action": "bootstrap"}, PermissionError=AccessError, throw=throw,
    )
    frappe.utils = types.SimpleNamespace(
        getdate=getdate, nowdate=lambda: "2026-12-07", now_datetime=datetime.now, get_datetime=lambda value: datetime.fromisoformat(str(value)),
        get_first_day=lambda value: getdate(value).replace(day=1),
        get_last_day=lambda value: getdate(value).replace(day=calendar.monthrange(getdate(value).year, getdate(value).month)[1]),
        date_diff=lambda end, start: (getdate(end) - getdate(start)).days,
        sha256_hash=lambda text: hashlib.sha256(text.encode()).hexdigest(),
    )
    module.__dict__.update({
        "frappe": frappe, "json": types.SimpleNamespace(dumps=json.dumps, loads=json.loads), "__builtins__": safe_builtins, "_getattr_": safer_getattr,
        "_getitem_": lambda obj, key: obj[key], "_getiter_": iter, "_write_": lambda obj: obj,
        "_iter_unpack_sequence_": guarded_iter_unpack_sequence,
        "dict": dict, "list": list, "set": set, "tuple": tuple, "any": any, "all": all,
        "sum": sum, "enumerate": enumerate, "max": max, "min": min,
    })
    path = Path(__file__).resolve().parents[1] / "visit_distance_report.server_script.py"
    exec(compile_restricted(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)
    module.GOOGLE_MAPS_API_KEY = "test-key-only"
    return module


def point(name, kind, time, issue=""):
    return {"visit": name, "event": name, "kind": kind, "time": time, "coordinates": [12, 77], "issue": issue}


class JourneyTests(unittest.TestCase):
    def setUp(self):
        self.m = load_module()
        self.start = date(2026, 12, 1)
        self.end = date(2026, 12, 31)

    def test_bootstrap_defaults_to_own_employee_without_employee_list(self):
        result = self.m.frappe.response["message"]
        self.assertEqual(result["employee"], "EMP-SELF")
        self.assertEqual(result["current_employee"]["employee_name"], "Self")
        self.assertEqual(result["from_date"], "2026-12-01")
        self.assertEqual(result["to_date"], "2026-12-31")
        self.m.frappe.get_list.assert_not_called()

    def test_readable_employee_is_not_lost_to_empty_list_hook(self):
        self.assertEqual(self.m.selected_employee()["name"], "EMP-SELF")
        self.m.frappe.get_list.assert_not_called()

    def test_employee_permission_is_still_enforced(self):
        self.m.frappe.get_doc.return_value = Row(name="EMP-SELF", denied=True)
        with self.assertRaises(AccessError):
            self.m.selected_employee()

    def test_normal_user_cannot_override_employee(self):
        with self.assertRaises(AccessError):
            self.m.selected_employee("EMP-OTHER")

    def test_trainee_employee_list_skips_unreadable_documents(self):
        self.m.frappe.db.exists.return_value = "ROLE"
        self.m.frappe.get_all.return_value = [{"name": "A"}, {"name": "B"}]
        self.m.frappe.get_doc.side_effect = [Row(name="A", employee_name="A", denied=True), Row(name="B", employee_name="B")]
        self.assertEqual([row["name"] for row in self.m.employees()["employees"]], ["B"])

    def test_extra_user_selector_access(self):
        self.m.VIEW_ALL_USERS.append("self@example.test")
        self.assertTrue(self.m.can_select_employee())

    def test_date_filter_accepts_screenshot_july_to_december(self):
        self.assertEqual(self.m.date_range("2026-07-01", "2026-12-31"), (date(2026, 7, 1), self.end))

    def test_invalid_dates_rejected(self):
        for start, end in [("invalid", "2026-12-31"), ("2026-12-31", "2026-12-01"), ("2025-01-01", "2026-12-31")]:
            with self.assertRaises(ReportError):
                self.m.date_range(start, end)

    def test_coordinates_zero_allowed_nan_and_out_of_range_rejected(self):
        self.assertEqual(self.m.coordinates(0, "0"), [0.0, 0.0])
        for lat, lng in [(None, 77), ("nan", 77), (12, "inf"), (91, 77), (12, -181)]:
            self.assertIsNone(self.m.coordinates(lat, lng))

    def test_consecutive_events_and_return(self):
        points = [point("IN", "check_in", "2026-12-07 09:00:00")]
        points += [point("E" + str(i), "event", "2026-12-07 " + str(9 + i) + ":00:00") for i in range(1, 4)]
        points += [point("OUT", "check_out", "2026-12-07 18:00:00")]
        data = self.m.build_legs(points, self.start, self.end)
        self.assertEqual([(leg["from"]["visit"], leg["to"]["visit"]) for leg in data["legs"]], [("IN", "E1"), ("E1", "E2"), ("E2", "E3"), ("E3", "OUT")])
        self.assertFalse(data["warnings"])

    def test_new_checkin_starts_new_session(self):
        points = [point("IN1", "check_in", "2026-12-07 09:00:00"), point("E1", "event", "2026-12-07 10:00:00"),
                  point("IN2", "check_in", "2026-12-08 09:00:00"), point("E2", "event", "2026-12-08 10:00:00")]
        data = self.m.build_legs(points, self.start, self.end)
        self.assertEqual(data["legs"][1]["from"]["visit"], "IN2")
        self.assertTrue(data["warnings"])

    def test_orphan_event_is_blocked(self):
        data = self.m.build_legs([point("E", "event", "2026-12-07 10:00:00")], self.start, self.end)
        self.assertEqual(data["legs"][0]["status"], "blocked")

    def test_missing_point_is_not_skipped(self):
        points = [point("IN", "check_in", "2026-12-07 09:00:00"), point("E1", "event", "2026-12-07 10:00:00", "Missing coordinates"), point("E2", "event", "2026-12-07 11:00:00")]
        data = self.m.build_legs(points, self.start, self.end)
        self.assertEqual([leg["status"] for leg in data["legs"]], ["blocked", "blocked"])

    def test_overnight_origin_does_not_add_previous_month_distance(self):
        points = [point("IN", "check_in", "2026-11-30 20:00:00"), point("OLD", "event", "2026-11-30 22:00:00"), point("NEW", "event", "2026-12-01 01:00:00"), point("OUT", "check_out", "2026-12-01 03:00:00")]
        legs = self.m.build_legs(points, self.start, self.end)["legs"]
        self.assertEqual([leg["id"] for leg in legs], ["NEW", "OUT"])
        self.assertEqual(legs[0]["from"]["visit"], "OLD")

    def test_duplicate_timestamps_block_ambiguous_order(self):
        points = [point("IN", "check_in", "2026-12-07 09:00:00"), point("E1", "event", "2026-12-07 10:00:00"), point("E2", "event", "2026-12-07 10:00:00")]
        self.assertTrue(all(leg["status"] == "blocked" for leg in self.m.build_legs(points, self.start, self.end)["legs"]))

    def test_legacy_visit_without_link_does_not_stop_whole_report(self):
        row = {"name": "LEGACY", "employee": "EMP-SELF", "event_id": self.m.CHECK_IN, "creation": "2026-12-07 09:00:00", "date": "2026-12-07"}
        data = self.m.make_points({"visits": [row], "logs": [], "events": {}})
        self.assertIn("coordinates are missing", data["points"][0]["issue"])

    def test_actual_attendance_logs_work_without_visit_marker(self):
        log = {"name": "LOG", "employee": "EMP-SELF", "time": "2026-12-07 09:00:00", "log_type": "IN", "custom_latitude": 12, "custom_longitude": 77}
        data = self.m.make_points({"visits": [], "logs": [log], "events": {}})
        self.assertEqual(data["points"][0]["coordinates"], [12.0, 77.0])
        self.assertFalse(data["points"][0]["issue"])

    def test_event_checkout_time_fallback_uses_event_actual_time(self):
        row = {"name": "V", "event_id": "E", "creation": "2026-12-07 09:00:00", "destination_lat": 12, "destination_lng": 77}
        data = self.m.make_points({"visits": [row], "logs": [], "events": {"E": {"name": "E", "custom_check_out": "2026-12-07 11:00:00"}}})
        self.assertEqual(data["points"][0]["time"], "2026-12-07 11:00:00")

    def test_completed_cards_ignore_verification_and_exclude_open_events(self):
        def event(name, time, completed=False):
            return {"name": name, "subject": name, "starts_on": time, "custom_check_out": time if completed else None, "status": "Completed" if completed else "Open", "event_category": "Site Visit", "custom_validate": "private-code"}
        data = {"visits": [], "events": {"C": event("C", "2026-12-06 10:00:00", True), "O": event("O", "2026-12-01 10:00:00"), "S": event("S", "2026-12-08 10:00:00")}}
        policy = {"visible": True, "categories": ["Site Visit"]}
        cards = self.m.visit_cards(data, [], self.start, self.end, policy)
        self.assertEqual({card["id"]: card["tab"] for card in cards}, {"C": "completed"})
        self.assertNotIn("private-code", str(cards))

    def test_valid_legacy_visit_marker_supplies_origin_without_log(self):
        row = {"name": "IN", "employee": "EMP-SELF", "event_id": self.m.CHECK_IN,
               "creation": "2026-12-07 09:00:00", "date": "2026-12-07", "latitude": 12, "longitude": 77}
        data = self.m.make_points({"visits": [row], "logs": [], "events": {}})
        self.assertEqual(data["points"][0]["coordinates"], [12.0, 77.0])
        self.assertEqual(data["points"][0]["issue"], "")
        self.assertTrue(data["notes"])

    def test_unlinked_visit_keeps_valid_coordinates_with_coordinate_less_log(self):
        row = {"name": "IN-VISIT", "event_id": self.m.CHECK_IN, "creation": "2026-12-07 09:00:01", "date": "2026-12-07", "latitude": 12, "longitude": 77}
        log = {"name": "IN-LOG", "log_type": "IN", "time": "2026-12-07 09:00:00"}
        data = self.m.make_points({"visits": [row], "logs": [log], "events": {}})
        self.assertEqual(len(data["points"]), 1)
        self.assertEqual(data["points"][0]["coordinates"], [12.0, 77.0])
        self.assertEqual(data["points"][0]["issue"], "")

    def test_ambiguous_imported_attendance_time_is_blocked(self):
        row = {"name": "IN", "event_id": self.m.CHECK_IN, "creation": "2026-12-07 09:00:00", "date": "2026-12-06", "latitude": 12, "longitude": 77}
        data = self.m.make_points({"visits": [row], "logs": [], "events": {}})
        self.assertIn("date differs", data["points"][0]["issue"])

    def test_pending_event_is_not_a_completed_journey_destination(self):
        points = [point("IN", "check_in", "2026-12-07 09:00:00"), point("OPEN", "event", "2026-12-07 10:00:00", "Event has not checked out.")]
        points[1]["completed"] = False
        data = self.m.build_legs(points, self.start, self.end)
        self.assertEqual(data["legs"], [])

    def test_completed_list_does_not_call_verification_policy(self):
        self.prepare_report()
        self.m.frappe.call.assert_not_called()

    def test_google_numeric_meters_and_timeout(self):
        self.m.frappe.make_get_request.return_value = {"status": "OK", "rows": [{"elements": [{"status": "OK", "distance": {"value": 1234, "text": "1,2 km"}}]}]}
        self.assertEqual(self.m.google_distance([0, 0], [1, 1]), {"status": "ok", "meters": 1234})
        self.assertEqual(self.m.frappe.make_get_request.call_args.kwargs["timeout"], 10)

    def test_google_denial_and_exception_never_expose_key(self):
        self.m.frappe.make_get_request.return_value = {"status": "REQUEST_DENIED", "error_message": "test-key-only"}
        self.assertNotIn("test-key-only", str(self.m.google_distance([0, 0], [1, 1])))
        self.m.frappe.make_get_request.side_effect = Exception("test-key-only")
        self.assertNotIn("test-key-only", str(self.m.google_distance([0, 0], [1, 1])))

    def prepare_report(self):
        points = [point("IN", "check_in", "2026-12-07 09:00:00"), point("E", "event", "2026-12-07 10:00:00"), point("OUT", "check_out", "2026-12-07 18:00:00")]
        self.m.load_data = Mock(return_value={"visits": [], "logs": [], "events": {}})
        self.m.make_points = Mock(return_value={"points": points, "warnings": []})
        self.m.google_distance = Mock(return_value={"status": "ok", "meters": 1250})
        return self.m.report("fetch")

    def test_calculation_exact_batch_total(self):
        report = self.prepare_report()
        result = self.m.report("calculate", leg_ids=["E", "OUT"], fingerprint=report["fingerprint"], calculation_token=report["calculation_token"])
        self.assertEqual(result["batch_total_meters"], 2500)

    def test_changed_report_blocks_google(self):
        report = self.prepare_report()
        with self.assertRaisesRegex(ReportError, "changed"):
            self.m.report("calculate", leg_ids=["E"], fingerprint="old", calculation_token=report["calculation_token"])
        self.m.google_distance.assert_not_called()

    def test_user_bound_calculation_token_required(self):
        report = self.prepare_report()
        with self.assertRaises(AccessError):
            self.m.report("calculate", leg_ids=["E"], fingerprint=report["fingerprint"], calculation_token="invalid")
        self.m.google_distance.assert_not_called()

    def test_duplicate_outside_and_oversized_ids_rejected(self):
        report = self.prepare_report()
        for ids in [["OTHER"], ["E", "E"], ["E"] * 4]:
            with self.assertRaises(ReportError):
                self.m.report("calculate", leg_ids=ids, fingerprint=report["fingerprint"], calculation_token=report["calculation_token"])
        self.m.google_distance.assert_not_called()

    def test_missing_key_blocks_google(self):
        self.m.GOOGLE_MAPS_API_KEY = ""
        report = self.prepare_report()
        with self.assertRaisesRegex(ReportError, "GOOGLE_MAPS_API_KEY"):
            self.m.report("calculate", leg_ids=["E"], fingerprint=report["fingerprint"], calculation_token=report["calculation_token"])

    def test_guest_denied(self):
        self.m.frappe.session.user = "Guest"
        with self.assertRaises(AccessError):
            self.m.report("bootstrap")

    def test_query_caps_do_not_silently_truncate(self):
        self.m.frappe.get_all.return_value = [{}] * (self.m.MAX_RECORDS + 1)
        with self.assertRaisesRegex(ReportError, "Too many"):
            self.m.bounded_rows("Visit", {}, ["name"])

    def test_assignment_lookup_is_date_scoped_and_parameterized(self):
        person = self.m.selected_employee()
        self.m.load_data(person, self.start, self.end)
        args = self.m.frappe.db.sql.call_args.args
        self.assertIn("STRAIGHT_JOIN", args[0])
        self.assertEqual(args[1], {"user": "self@example.test", "start": "2026-12-01 00:00:00", "end": "2026-12-31 23:59:59.999999"})
        self.assertNotIn("self@example.test", args[0])

    def signed_fixture(self):
        modified = "2026-12-07 09:00:00.000001"
        origin = point("IN", "check_in", "2026-12-07 09:00:00")
        target = point("E", "event", "2026-12-07 10:00:00")
        for item in [origin, target]:
            item["records"] = [{"doctype": "Visit", "name": item["visit"], "modified": modified}]
        leg = {"id": "E", "from": origin, "to": target, "status": "ready", "error": "", "kind": "event", "scope_version": "scope"}
        payload = json.dumps(leg, sort_keys=True)
        person = self.m.selected_employee()
        signature = self.m.leg_signature(person, self.start, self.end, payload)
        self.m.scope_version = Mock(return_value="scope")
        self.m.frappe.db.get_value.side_effect = lambda dt, name, *args, **kwargs: "EMP-SELF" if dt == "Employee" else modified
        self.m.google_distance = Mock(return_value={"status": "ok", "meters": 1250})
        self.m.load_data = Mock(side_effect=AssertionError("Full monthly report must not be reloaded for a batch"))
        return {"payload": payload, "signature": signature}

    def test_signed_batch_avoids_full_month_reload(self):
        signed = self.signed_fixture()
        result = self.m.report("calculate", signed_legs=json.dumps([signed]))
        self.assertEqual(result["batch_total_meters"], 1250)
        self.m.load_data.assert_not_called()

    def test_signed_coordinates_cannot_be_tampered_with(self):
        signed = self.signed_fixture()
        signed["payload"] = signed["payload"].replace("77", "78")
        with self.assertRaises(AccessError):
            self.m.report("calculate", signed_legs=[signed])
        self.m.google_distance.assert_not_called()

    def test_signed_batch_detects_source_record_edits(self):
        signed = self.signed_fixture()
        self.m.frappe.db.get_value.side_effect = lambda dt, name, *args, **kwargs: "EMP-SELF" if dt == "Employee" else "2026-12-07 12:00:00"
        with self.assertRaisesRegex(ReportError, "changed"):
            self.m.report("calculate", signed_legs=[signed])
        self.m.google_distance.assert_not_called()

    def test_signed_batch_detects_new_or_deleted_stops(self):
        signed = self.signed_fixture()
        self.m.scope_version.return_value = "different-scope"
        with self.assertRaisesRegex(ReportError, "changed"):
            self.m.report("calculate", signed_legs=[signed])
        self.m.google_distance.assert_not_called()

    def test_signed_batch_bound_to_date_range(self):
        signed = self.signed_fixture()
        with self.assertRaises(AccessError):
            self.m.report("calculate", from_date="2026-11-01", to_date="2026-11-30", signed_legs=[signed])
        self.m.google_distance.assert_not_called()


if __name__ == "__main__":
    unittest.main()
