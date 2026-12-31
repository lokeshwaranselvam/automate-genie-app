# API Server Script: visit_distance_report | Allow Guest OFF
# Only these three stages run here: fetch ERP data, calculate Google legs, return totals.
# No backend module or imports required. Paste your key below in ERP Desk only.
GOOGLE_MAPS_API_KEY = ""
VIEW_ALL_ROLES = ["Trainee"]
VIEW_ALL_USERS = []  # Extra ERP login emails permitted to select other employees.
MAX_DAYS = 366
MAX_RECORDS = 5000
BATCH_SIZE = 3
QUERY_TIMINGS = []
CHECK_IN = "Employee Checked In"
CHECK_OUT = "Employee Checked Out"


# ---------------- 1. FETCH AND AUTHORIZE ERP DATA ----------------
def can_select_employee():
    if frappe.session.user in VIEW_ALL_USERS:
        return True
    return bool(VIEW_ALL_ROLES and frappe.db.exists("Has Role", {
        "parent": frappe.session.user, "parenttype": "User", "parentfield": "roles",
        "role": ["in", VIEW_ALL_ROLES],
    }))


def own_employee():
    return (frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
            or frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name"))


def employee_details(name):
    # This site has an Employee list hook returning [] even for readable documents.
    # Check actual document permission, including company/User Permissions, instead.
    doc = frappe.get_doc("Employee", name)
    doc.check_permission("read")
    return {"name": doc.name, "employee_name": doc.get("employee_name") or doc.name,
            "user_id": doc.get("user_id"), "company": doc.get("company")}


def selected_employee(name=None):
    own = own_employee()
    name = name or own
    if not name:
        frappe.throw("Select an employee. Your login is not linked to an Employee record.")
    if name != own and not can_select_employee():
        frappe.throw("You can only view your own visits.", frappe.PermissionError)
    return employee_details(name)


def employees(search=""):
    if not can_select_employee():
        frappe.throw("Employee selection is unavailable for your user.", frappe.PermissionError)
    search = str(search or "").strip()[:100]
    options = {"employee_name": ["like", "%" + search + "%"], "name": ["like", "%" + search + "%"]} if search else None
    candidates = frappe.get_all("Employee", or_filters=options, fields=["name"],
                                order_by="employee_name asc, name asc", limit_page_length=51)
    rows = []
    for candidate in candidates[:50]:
        try:
            rows.append(employee_details(candidate["name"]))
        except frappe.PermissionError:
            pass
    return {"employees": rows, "has_more": len(candidates) > 50}


def date_range(from_date=None, to_date=None):
    today = frappe.utils.nowdate()
    try:
        start = frappe.utils.getdate(from_date) if from_date else frappe.utils.get_first_day(today)
        end = frappe.utils.getdate(to_date) if to_date else frappe.utils.get_last_day(today)
    except Exception:
        frappe.throw("Enter valid start and end dates.")
    if end < start or frappe.utils.date_diff(end, start) >= MAX_DAYS:
        frappe.throw("Choose a date range of 1 to 366 days.")
    return start, end


def bounded_rows(doctype, filters, fields, order_by="creation asc", or_filters=None, limit=None):
    cap = limit or MAX_RECORDS
    started = frappe.utils.now_datetime()
    rows = frappe.get_all(doctype, filters=filters, or_filters=or_filters, fields=fields,
                          order_by=order_by, limit_page_length=cap + 1)
    QUERY_TIMINGS.append({"doctype": doctype, "rows": len(rows), "ms": int((frappe.utils.now_datetime() - started).total_seconds() * 1000)})
    if len(rows) > cap:
        frappe.throw("Too many " + doctype + " records. Narrow the date selection; no truncated total is shown.")
    return rows


def load_data(person, start, end):
    start_time = str(start) + " 00:00:00"
    end_time = str(end) + " 23:59:59.999999"
    prior = frappe.get_all("Employee Checkin", filters={"employee": person["name"], "time": ["<", start_time],
                           "log_type": ["in", ["IN", "OUT"]]}, fields=["time", "log_type"],
                           order_by="time desc, creation desc, name desc", limit_page_length=1)
    lower = str(prior[0]["time"]) if prior and prior[0]["log_type"] == "IN" else start_time
    prior_visit = frappe.get_all("Visit", filters={"employee": person["name"], "event_id": ["in", [CHECK_IN, CHECK_OUT]],
                                "creation": ["<", start_time]}, fields=["event_id", "creation", "date"],
                                order_by="creation desc", limit_page_length=1)
    if prior_visit and prior_visit[0]["event_id"] == CHECK_IN:
        marker = prior_visit[0]
        if (not marker.get("date") or str(marker["date"]) == str(frappe.utils.getdate(marker["creation"]))) and (not prior or str(marker["creation"]) > str(prior[0]["time"])):
            lower = str(marker["creation"])
    logs = bounded_rows("Employee Checkin", {"employee": person["name"], "time": ["between", [lower, end_time]],
                        "log_type": ["in", ["IN", "OUT"]]},
                        ["name", "modified", "employee", "time", "log_type", "custom_latitude", "custom_longitude", "device_id"],
                        "time asc, creation asc, name asc")
    visits = bounded_rows("Visit", {"employee": person["name"]},
        ["name", "modified", "employee", "event_id", "date", "creation", "custom_employee_checkin",
         "custom_check_in_time", "custom_check_out_time", "latitude", "longitude", "destination_lat", "destination_lng",
         "source", "destination", "custom_distance", "meeting_notes"], order_by="employee asc",
        or_filters={"date": ["between", [str(frappe.utils.getdate(lower)), str(end)]],
                    "custom_check_out_time": ["between", [lower, end_time]], "creation": ["between", [lower, end_time]]})
    event_ids = set(row["event_id"] for row in visits if row.get("event_id") and row["event_id"] not in (CHECK_IN, CHECK_OUT))
    visit_event_ids = list(event_ids)
    user = person.get("user_id")
    if user:
        # ToDo has no allocated_to index on this site. Start with date-filtered
        # Events, then use the existing (reference_type, reference_name) index.
        # Values are parameters; employee/user/date scope cannot alter the SQL.
        started = frappe.utils.now_datetime()
        tasks = frappe.db.sql("""
            SELECT DISTINCT task.reference_name
            FROM `tabEvent` event
            STRAIGHT_JOIN `tabToDo` task
              ON task.reference_type = 'Event' AND task.reference_name = event.name
            WHERE task.allocated_to = %(user)s AND task.status != 'Cancelled'
              AND (event.starts_on BETWEEN %(start)s AND %(end)s
                   OR event.custom_check_out BETWEEN %(start)s AND %(end)s)
            LIMIT 20001
        """, {"user": user, "start": start_time, "end": end_time}, as_dict=True)
        QUERY_TIMINGS.append({"doctype": "ToDo", "rows": len(tasks), "ms": int((frappe.utils.now_datetime() - started).total_seconds() * 1000)})
        if len(tasks) > 20000:
            frappe.throw("Too many assignments. Narrow the date selection.")
        for task in tasks:
            if task.get("reference_name"):
                event_ids.add(task["reference_name"])
        participants = bounded_rows("Event Participants", {"parenttype": "Event"}, ["parent"],
            or_filters={"email": user, "reference_docname": user}, order_by="parenttype asc", limit=20000)
        for participant in participants:
            event_ids.add(participant["parent"])
    fields = ["name", "modified", "subject", "owner", "event_type", "event_category", "status", "starts_on", "ends_on",
              "custom_check_in", "custom_check_out", "custom_location", "custom_check_out_location"]
    found = {}
    # Visits establish employee ownership. Also include their assigned/owned Events
    # without a Visit yet so Scheduled/Overdue tabs contain real appointments.
    if visit_event_ids:
        for event in bounded_rows("Event", {"name": ["in", visit_event_ids]}, fields):
            found[event["name"]] = event
    if event_ids:
        for event in bounded_rows("Event", {"name": ["in", list(event_ids)]}, fields, or_filters={
                "starts_on": ["between", [start_time, end_time]], "custom_check_out": ["between", [start_time, end_time]]}):
            found[event["name"]] = event
    if user:
        for event in bounded_rows("Event", {"owner": user}, fields, or_filters={
                "starts_on": ["between", [start_time, end_time]], "custom_check_out": ["between", [start_time, end_time]]}):
            found[event["name"]] = event
    return {"visits": visits, "logs": logs, "events": found}


# ---------------- 2. BUILD JOURNEYS AND CALCULATE GOOGLE LEGS ----------------
def coordinates(lat, lng):
    if lat in (None, "") or lng in (None, ""):
        return None
    try:
        latitude = float(lat)
        longitude = float(lng)
    except Exception:
        return None
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return None
    return [latitude, longitude]


def record_stamp(doctype, row):
    value = row.get("modified")
    return {"doctype": doctype, "name": row["name"], "modified": str(frappe.utils.get_datetime(value)) if value else ""}


def make_points(data):
    visits = data["visits"]
    logs = data["logs"]
    log_names = set(log["name"] for log in logs)
    linked = {row["custom_employee_checkin"]: row for row in visits if row.get("event_id") in (CHECK_IN, CHECK_OUT) and row.get("custom_employee_checkin") in log_names}
    notes = []
    # Legacy Visits often lack custom_employee_checkin even though their saved
    # coordinates are valid. Match only an unambiguous attendance log.
    for row in visits:
        if row.get("event_id") not in (CHECK_IN, CHECK_OUT) or row.get("custom_employee_checkin") in linked:
            continue
        kind = "IN" if row["event_id"] == CHECK_IN else "OUT"
        day = str(row.get("date") or frappe.utils.getdate(row["creation"]))
        candidates = [log for log in logs if log["log_type"] == kind and str(frappe.utils.getdate(log["time"])) == day]
        if len(candidates) > 1:
            candidates = [log for log in candidates if str(frappe.utils.get_datetime(log["time"]))[:19] == str(frappe.utils.get_datetime(row["creation"]))[:19]]
        if len(candidates) == 1 and candidates[0]["name"] not in linked:
            linked[candidates[0]["name"]] = row
            notes.append(row["name"] + ": matched to the day's unambiguous Employee Checkin; its Visit coordinates are used.")
    used_visits = set(row["name"] for row in linked.values())
    points = []
    warnings = []
    for log in logs:
        row = linked.get(log["name"]) or {}
        records = [record_stamp("Employee Checkin", log)]
        if row:
            records.append(record_stamp("Visit", row))
        is_in = log["log_type"] == "IN"
        location = (coordinates(row.get("latitude"), row.get("longitude")) if is_in else
                    coordinates(row.get("destination_lat"), row.get("destination_lng")))
        location = location or coordinates(log.get("custom_latitude"), log.get("custom_longitude"))
        points.append({"visit": row.get("name") or log["name"], "event": CHECK_IN if is_in else CHECK_OUT,
            "kind": "check_in" if is_in else "check_out", "time": str(frappe.utils.get_datetime(log["time"])),
            "coordinates": location, "address": (row.get("source") if is_in else row.get("destination")) or log.get("device_id"),
            "issue": "" if location else "Attendance coordinates are missing.", "source": "Employee Checkin", "records": records})
    for row in visits:
        marker = row.get("event_id")
        if marker in (CHECK_IN, CHECK_OUT):
            if row["name"] in used_visits:
                continue
            day = str(row.get("date") or frappe.utils.getdate(row["creation"]))
            is_in = marker == CHECK_IN
            location = coordinates(row.get("latitude"), row.get("longitude")) if is_in else coordinates(row.get("destination_lat"), row.get("destination_lng"))
            issue = "" if location else "Attendance Visit coordinates are missing."
            if day != str(frappe.utils.getdate(row["creation"])):
                issue = "Attendance Visit date differs from creation date and no unambiguous attendance log was found."
            if not issue:
                notes.append(row["name"] + ": saved Visit creation time is used for this attendance marker because its attendance link is absent.")
            points.append({"visit": row["name"], "event": marker, "kind": "check_in" if is_in else "check_out",
                "time": str(frappe.utils.get_datetime(row["creation"])), "coordinates": location,
                "address": row.get("source") if is_in else row.get("destination"),
                "issue": issue, "source": "Visit", "records": [record_stamp("Visit", row)]})
            continue
        event = data["events"].get(marker) or {}
        records = [record_stamp("Visit", row)]
        if event:
            records.append(record_stamp("Event", event))
        checkout = row.get("custom_check_out_time") or event.get("custom_check_out")
        timestamp = checkout or row.get("custom_check_in_time") or event.get("custom_check_in") or row["creation"]
        issue = "" if checkout else "Event has not checked out."
        try:
            timestamp = str(frappe.utils.get_datetime(timestamp))
        except Exception:
            timestamp = str(frappe.utils.get_datetime(row["creation"]))
            issue = "Event timestamp is invalid."
        location = coordinates(row.get("destination_lat"), row.get("destination_lng"))
        if not location:
            issue = issue or "Event checkout coordinates are missing."
        points.append({"visit": row["name"], "event": marker or row["name"], "kind": "event", "time": timestamp,
            "coordinates": location, "address": row.get("destination") or event.get("custom_check_out_location"),
            "issue": issue, "source": "Visit", "completed": bool(checkout), "notes": row.get("meeting_notes") or "", "records": records})
    points.sort(key=lambda point: (point["time"], point["visit"]))
    return {"points": points, "warnings": warnings, "notes": notes}


def build_legs(points, start, end):
    legs = []
    warnings = []
    counts = {}
    for point in points:
        counts[point["time"]] = counts.get(point["time"], 0) + 1
    previous = None
    session = None
    for point in points:
        if counts[point["time"]] > 1:
            point["issue"] = "Multiple points have the same timestamp; journey order is ambiguous."
        inside = start <= frappe.utils.getdate(point["time"]) <= end
        if point["kind"] == "check_in":
            if session and inside:
                warnings.append("A new check-in starts before the previous checkout: " + point["visit"])
            session = point["visit"]
            previous = point
            continue
        reason = point["issue"]
        if not session or not previous:
            reason = reason or "No employee check-in was found for this journey."
        elif previous["issue"]:
            reason = reason or "Previous point: " + previous["issue"]
        if inside and not (point["kind"] == "event" and point.get("completed") is False):
            legs.append({"id": point["visit"], "session": session, "from": previous, "to": point,
                "kind": "return" if point["kind"] == "check_out" else "event",
                "status": "blocked" if reason else "ready", "error": reason})
        previous = point
        if point["kind"] == "check_out":
            previous = None
            session = None
    if session:
        warnings.append("The last journey has no employee checkout in this date range; its return leg is unknown.")
    return {"legs": legs, "warnings": warnings}


def google_distance(origin, destination):
    try:
        data = frappe.make_get_request("https://maps.googleapis.com/maps/api/distancematrix/json", params={
            "origins": str(origin[0]) + "," + str(origin[1]), "destinations": str(destination[0]) + "," + str(destination[1]),
            "key": GOOGLE_MAPS_API_KEY, "mode": "driving", "units": "metric"}, timeout=10)
        if not isinstance(data, dict) or data.get("status") != "OK":
            status = data.get("status", "UNKNOWN") if isinstance(data, dict) else "INVALID_RESPONSE"
            return {"status": "failed", "error": "Google status: " + str(status)}
        element = data["rows"][0]["elements"][0]
        if element.get("status") != "OK":
            return {"status": "failed", "error": "Google route: " + str(element.get("status", "UNKNOWN"))}
        meters = element["distance"]["value"]
        if isinstance(meters, bool) or not isinstance(meters, int) or meters < 0:
            return {"status": "failed", "error": "Google returned an invalid distance."}
        return {"status": "ok", "meters": meters}
    except Exception:
        return {"status": "failed", "error": "Google distance service unavailable. Retry this leg."}


def leg_signature(person, start, end, payload):
    return frappe.utils.sha256_hash(frappe.session.user + "|" + person["name"] + "|" + str(start) + "|" + str(end) + "|" + payload + "|" + GOOGLE_MAPS_API_KEY)


def scope_version(person):
    # Detect inserted/deleted stops as well as edits, without reloading the report.
    stamps = []
    for doctype in ["Visit", "Employee Checkin"]:
        filters = {"employee": person["name"]}
        changed = frappe.db.get_value(doctype, filters, "modified", order_by="modified desc")
        stamps.append({"doctype": doctype, "count": frappe.db.count(doctype, filters), "modified": str(changed or "")})
    return frappe.utils.sha256_hash(json.dumps(stamps, sort_keys=True))


def calculate_signed(person, start, end, signed_legs):
    items = json.loads(signed_legs) if isinstance(signed_legs, str) else signed_legs
    if not isinstance(items, list) or not 1 <= len(items) <= BATCH_SIZE:
        frappe.throw("Send 1 to 3 signed journey legs.")
    verified = []
    ids = set()
    current_scope = scope_version(person)
    for item in items:
        payload = item.get("payload") if isinstance(item, dict) else None
        if not isinstance(payload, str) or len(payload) > 50000 or item.get("signature") != leg_signature(person, start, end, payload):
            frappe.throw("Invalid journey signature. Refresh the visits.", frappe.PermissionError)
        leg = json.loads(payload)
        if leg.get("scope_version") != current_scope:
            frappe.throw("Journey records changed. Refresh the visits before calculating.")
        if leg["id"] in ids:
            frappe.throw("Duplicate journey legs are not allowed.")
        ids.add(leg["id"])
        # Validate actual source record versions before spending a Google call.
        # This replaces reloading a whole month's assignments for every three legs.
        for point in [leg["from"], leg["to"]]:
            if not point or not point.get("records"):
                frappe.throw("Journey source records are missing. Refresh the visits.")
            for record in point["records"]:
                if record["doctype"] not in ("Visit", "Employee Checkin", "Event"):
                    frappe.throw("Invalid journey source.", frappe.PermissionError)
                current = frappe.db.get_value(record["doctype"], record["name"], "modified")
                if not current or str(frappe.utils.get_datetime(current)) != record["modified"]:
                    frappe.throw("Journey records changed. Refresh the visits before calculating.")
        verified.append(leg)
    if not GOOGLE_MAPS_API_KEY:
        frappe.throw("Set GOOGLE_MAPS_API_KEY at the top of this Server Script.")
    results = []
    for leg in verified:
        result = {"id": leg["id"], "from": leg["from"], "to": leg["to"]}
        result.update({"status": "blocked", "error": leg["error"]} if leg["status"] == "blocked" else
                      google_distance(leg["from"]["coordinates"], leg["to"]["coordinates"]))
        results.append(result)
    return {"results": results, "batch_total_meters": sum(item.get("meters", 0) for item in results),
            "failed_count": sum(item["status"] != "ok" for item in results)}


# ---------------- 3. RETURN VISIT CARDS, LEG RESULTS AND TOTALS ----------------
def visit_cards(data, legs, start, end, policy=None):
    cards = []
    visits_by_event = {}
    for row in data["visits"]:
        visits_by_event.setdefault(row.get("event_id"), []).append(row)
    for event in data["events"].values():
        rows = visits_by_event.get(event["name"]) or []
        checkouts = [str(row["custom_check_out_time"]) for row in rows if row.get("custom_check_out_time")]
        checkout = str(event.get("custom_check_out") or (max(checkouts) if checkouts else ""))
        completed = bool(checkout or event.get("status") in ("Completed", "Closed"))
        when = checkout if completed and checkout else str(event.get("starts_on") or "")
        try:
            day = frappe.utils.getdate(when) if when else None
        except Exception:
            day = None
        if not completed or not day or not start <= day <= end or event.get("status") == "Cancelled":
            continue
        cards.append({"id": event["name"], "title": event.get("subject") or event["name"],
            "type": event.get("event_type") or "", "category": event.get("event_category") or "", "tab": "completed",
            "time": when, "location": event.get("custom_check_out_location") or event.get("custom_location") or "",
            "leg_ids": [leg["id"] for leg in legs if leg["to"]["event"] == event["name"]],
            "notes": [str(row.get("meeting_notes") or "") for row in rows if row.get("meeting_notes")]})
    # A Visit can survive a deleted/missing Event. Keep its distance visible too.
    card_ids = set(card["id"] for card in cards)
    for leg in legs:
        if leg["kind"] == "event" and leg["to"]["event"] not in data["events"] and leg["to"]["event"] not in card_ids:
            name = leg["to"]["event"]
            cards.append({"id": name, "title": name, "type": "", "category": "", "tab": "completed",
                "time": leg["to"]["time"], "location": leg["to"].get("address") or "", "is_verified": False,
                "leg_ids": [item["id"] for item in legs if item["to"]["event"] == name], "notes": []})
            card_ids.add(name)
    cards.sort(key=lambda card: (card["time"], card["id"]), reverse=True)
    return cards


def report(action="fetch", employee=None, from_date=None, to_date=None, leg_ids=None, fingerprint=None, calculation_token=None, signed_legs=None):
    if not frappe.session.user or frappe.session.user == "Guest":
        frappe.throw("Sign in to view site visits.", frappe.PermissionError)
    if action == "employees":
        return employees(frappe.form_dict.get("search"))
    if action == "bootstrap":
        period = date_range()
        own = own_employee()
        person = employee_details(own) if own else None
        return {"api_version": 3, "from_date": str(period[0]), "to_date": str(period[1]),
                "employee": own, "current_employee": person, "can_select_employee": can_select_employee(),
                "batch_size": BATCH_SIZE, "csrf_token": frappe.session.csrf_token or ""}
    if action not in ("fetch", "calculate"):
        frappe.throw("Unknown action.")
    person = selected_employee(employee)
    period = date_range(from_date, to_date)
    start = period[0]
    end = period[1]
    if action == "calculate" and signed_legs is not None:
        return calculate_signed(person, start, end, signed_legs)
    data = load_data(person, start, end)
    point_data = make_points(data)
    leg_data = build_legs(point_data["points"], start, end)
    legs = leg_data["legs"]
    version = frappe.utils.sha256_hash(json.dumps(legs, sort_keys=True))
    # A user-bound calculation token also protects billable GET attempts. Standard
    # Frappe CSRF protection still applies to cookie-authenticated POST requests.
    token = frappe.utils.sha256_hash(frappe.session.user + "|" + person["name"] + "|" + version + "|" + GOOGLE_MAPS_API_KEY)
    if action == "fetch":
        warnings = point_data["warnings"] + leg_data["warnings"]
        cards = visit_cards(data, legs, start, end)
        missing = sum(1 for card in cards if not card["leg_ids"])
        if missing:
            warnings.append(str(missing) + " completed Event(s) have no checkout Visit leg. Their distance is unavailable.")
        scope = scope_version(person)
        for leg in legs:
            leg["scope_version"] = scope
            payload = json.dumps(leg, sort_keys=True)
            leg["signed_payload"] = payload
            leg["signature"] = leg_signature(person, start, end, payload)
        return {"api_version": 3, "employee": person, "from_date": str(start), "to_date": str(end),
            "cards": cards, "legs": legs, "warnings": warnings, "data_notes": point_data.get("notes") or [],
            "fingerprint": version, "calculation_token": token,
            "google_configured": bool(GOOGLE_MAPS_API_KEY),
            "query_timings": QUERY_TIMINGS if frappe.form_dict.get("debug") and can_select_employee() else []}
    if not fingerprint or fingerprint != version:
        frappe.throw("Journey records changed. Refresh the visits before calculating.")
    if not calculation_token or calculation_token != token:
        frappe.throw("Refresh the visits before calculating.", frappe.PermissionError)
    ids = json.loads(leg_ids) if isinstance(leg_ids, str) else leg_ids
    if not isinstance(ids, list) or not 1 <= len(ids) <= BATCH_SIZE or any(not isinstance(value, str) for value in ids):
        frappe.throw("Send 1 to 3 Visit IDs per calculation request.")
    if len(ids) != len(set(ids)):
        frappe.throw("Duplicate Visit IDs are not allowed.")
    indexed = {leg["id"]: leg for leg in legs}
    if any(name not in indexed for name in ids):
        frappe.throw("A requested Visit is outside this employee/date selection.")
    if not GOOGLE_MAPS_API_KEY:
        frappe.throw("Set GOOGLE_MAPS_API_KEY at the top of this Server Script.")
    results = []
    for name in ids:
        leg = indexed[name]
        result = {"id": name, "from": leg["from"], "to": leg["to"]}
        result.update({"status": "blocked", "error": leg["error"]} if leg["status"] == "blocked" else
                      google_distance(leg["from"]["coordinates"], leg["to"]["coordinates"]))
        results.append(result)
    return {"results": results, "batch_total_meters": sum(item.get("meters", 0) for item in results),
            "failed_count": sum(item["status"] != "ok" for item in results)}


frappe.response["message"] = report(
    action=frappe.form_dict.get("action") or "fetch", employee=frappe.form_dict.get("employee"),
    from_date=frappe.form_dict.get("from_date"), to_date=frappe.form_dict.get("to_date"),
    leg_ids=frappe.form_dict.get("leg_ids"), fingerprint=frappe.form_dict.get("fingerprint"),
    calculation_token=frappe.form_dict.get("calculation_token"),
    signed_legs=frappe.form_dict.get("signed_legs"),
)
