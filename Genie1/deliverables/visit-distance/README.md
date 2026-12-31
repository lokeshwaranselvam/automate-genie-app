# Completed Visits — live ERP files

Install these two matching files in your live ERP using ERP Desk. No backend
module, app rebuild or bench command is required. This revision has not been
uploaded to production by the assistant.

## Server Script

Open your existing API Server Script with API Method `visit_distance_report`.
Replace its Script with the complete `visit_distance_report.server_script.py`.
Preserve your existing Google key by putting it in the setting at the top:

```python
GOOGLE_MAPS_API_KEY = ""
```

Keep Allow Guest off. Save. The downloadable file contains no Google key.

Employee selector access remains configurable at the top:

```python
VIEW_ALL_ROLES = ["Trainee"]
VIEW_ALL_USERS = []
```

Normal users see their own employee data. Trainee users and optional exact ERP
login emails in VIEW_ALL_USERS may select another readable Employee. Existing
Employee document read/company permissions still apply.

## Web Page

Open your existing live Web Page, preserving its route. Replace all of Main
Section (HTML) with `visit-distance.html`. Content Type is HTML; Published is on.
Dynamic Template is not required. Save, then reload the page.

Replace both files together. They use matching API version 3. The page calls
`/api/method/visit_distance_report` on the same ERP site where it is hosted; it
does not call 16.itgenie.online or a separate backend.

## Result

One list shows completed Events, including completed Events awaiting verification.
There are no Scheduled, Verification or Overdue sections. The page retains the
employee/date filters, employee suggestions while typing, visit search, report
dialog, automatic distance calculation and period total in the header.

The default period is the current calendar month. Dates may be changed up to
366 days. The script fetches employee details, related Event records and Visit
records from ERP. Completed status or a recorded checkout establishes completion;
OTP/verification state never excludes a completed Event.

The server code has three stages: fetch scoped ERP records, build/calculate
journey legs with Google, and return completed Event cards and distance results.
The webpage shows the results directly, without three workflow sections.

Journey order is employee check-in -> Event checkout 1 -> Event checkout 2 ->
subsequent Event checkouts -> employee checkout. Locations come from saved Visit
records, with Employee Checkin data supplying actual timestamps where available.
Each Event receives its incoming leg. No last_lat_lng or phone state is used.

Legacy attendance Visits without a link retain their saved coordinates. An
unambiguous attendance log can supply the time. Otherwise, a saved Visit creation
timestamp is used when it agrees with the recorded Visit date. Ambiguous records
or genuinely absent coordinates produce a specific reason on the affected card;
they are not replaced with an invented zero distance.

The corrected webpage compares endpoint values independently of JSON field order,
so successful Google results are no longer rejected for reordered object keys.
Server-side signed payloads and source-record checks remain enabled. Google
results are summed in integer metres and then displayed in metres or km. The
header total includes the final employee checkout leg where recorded.

Neither file edits Event, Visit, attendance, OTP or verification records. Keep
the Google key only in the private Server Script. The Google project must support
Distance Matrix API. Live ERP access and deployment are separate from these files.
