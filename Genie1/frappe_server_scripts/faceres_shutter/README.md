# FaceRes PWA photo-button capture

Replace the code in both existing ERP Server Scripts together:

1. API `mobile_face_auth`: use `mobile_face_auth.py`, keep Allow Guest disabled.
2. Employee Checkin Before Insert event: use `mobile_face_employee_checkin_guard.py`.

Retains the supplied employee/email/department policy, session authentication,
CSRF, private account-owned enrollment, reference reuse, GPS validation and
expiring single-use receipts. No new DocTypes or fields are required. Do not
create duplicate event scripts.

FaceRes supports `capture_mode: shutter`, `blink_completed: false` at the
existing cosine threshold 0.65. Existing SFace clients retain their blink
requirement and threshold 0.5. The API advertises `capture_modes`; the new PWA
reports a script-update error if the old API is still deployed. Never send
`blink_completed: true` for a photo-button capture.

First-time capture validates and saves the private reference photo. Daily
check-in/check-out captures compare locally; the API receives match metadata
and fresh location, not the daily image. Existing enrollment cannot be silently
overwritten. Shutter mode does not check blink motion or liveness. Matching
remains device-reported, as in the previous design.

Build with `python tool/build_pwa.py --face-runtime faceres`. Default SFace web
builds and native APKs retain their existing capture flow. The separate
diagnostic page still has a blink test; test photo capture in the main PWA.

Mocked checks, not live ERP Safe Exec verification:
`python tool/test_supplied_face_scripts.py --api frappe_server_scripts/faceres_shutter/mobile_face_auth.py --guard frappe_server_scripts/faceres_shutter/mobile_face_employee_checkin_guard.py`

After saving both scripts, test enrollment, cancellation, invalid/multiple
faces, wrong-person rejection, check-in, checkout, duplicate receipts and an
existing APK check-in. Physical iPhone and live ERP verification remain required.
The local build does not deploy scripts to ERP.
