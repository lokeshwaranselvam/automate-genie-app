# FaceRes PWA blink investigation

The reported Android Chrome scan reaches the blink prompt, but a screenshot
with both eyes closed still reports normalized openness 0.79 / 0.78. Those
values exceed the controller's open cutoff 0.75 and never meet the closed
cutoff 0.30. The report also includes one transient missing-landmark failure.
FaceRes initialization and repeated synthetic inference passed on that phone
with stable tensor count 374; HTTPS secure context is true.

This identifies an eye-landmark/openness measurement problem before identity
matching. A screenshot alone does not establish the raw aspect ratios across
an open/closed cycle or whether sampling also misses short blinks.

## Diagnostic update

`face/faceres_diagnostics.html?blink=3` now explicitly requests
`human_bridge.js?model=faceres&eyes=refined`. The runtime uses the pinned
FaceMesh attention model to refine eyelid coordinates only when that query
option is selected. `stats.eyeLandmarks` is `attention` in this diagnostic.
The FaceRes pilot attendance bridge now requests the same refinement. Other
browser runtimes and the native APK retain their existing configuration.

Reports now contain up to 240 frame measurements: both raw eye aspect ratios,
normalized openness, face count, sample latency, frame interval, pose and
ephemeral tracking ID. Reports stay in memory until the user downloads them;
no camera images, reference photos, embeddings, account IDs or GPS are saved.

Transient incomplete live meshes return `landmarksReady: false` and reset
continuity; still-image matching continues to reject incomplete geometry.
The PWA capture source resets the blink controller for these frames and uses
capture-start timestamps instead of inference-completion times. The closed
cutoff, two-eye requirement, face continuity and identity matching threshold
are not relaxed. Native code and backend scripts are unchanged.

## Local checks

- Eye-geometry tests passed, including raw EAR measurements.
- Refined landmarks loaded in desktop Chrome. Repeated 1024-D inference kept
  stable tensor count 1315 (tensor count is not total process memory).
- Recognition-only refined-landmark test: 25 public photos, 38/38 same-person
  pairs matched, 0/262 different-person pairs matched at cosine 0.65, three
  repeated passes with no vector drift.
- The strict still-image eye gate rejects the squinting public portrait.
  That rejection remains required; the eye cutoff has not been lowered to
  make this fixture pass. A second public portrait passes the full Dart
  reference and recompressed-capture pipeline with the refined landmarks.

Detailed recognition-only results:
`build/face_retest/faceres-refined-landmark-results.json`.
Reproduce with `node tool/test_faceres_landmarks.mjs`.

## Physical Android report and PWA pilot correction

The supplied report has 13 observed cycles, 44 both-open frames and 20
both-closed frames. Refined openness is near 1 for open eyes and 0 for fully
closed eyes. The screenshot shows 8 observed cycles at an earlier moment.
Sampling generally takes 325-460 ms, with frame intervals around 430-560 ms.

The Human blink controller now measures its 900 ms maximum closure only
until the first reopened frame. The second consecutive open frame is still
required, but no longer extends the closure duration. For example, the
report's closed frame at 8129 ms reopens at 8607 ms and stabilizes at 9079 ms:
closure is 478 ms, rather than the incorrect 950 ms. Reclosure during that
stabilization rejects the attempt. Face count, continuity, quality, 650 ms
maximum frame gap, timeout, open/closed cutoffs and matching threshold stay
unchanged. Native and MediaPipe configurations retain their prior timing.

The reference cache identity now includes the attention-landmark revision
so an earlier standard-landmark template is not reused. ERP model version
and threshold remain unchanged. The diagnostic cycle counter does not run
the full attendance challenge; the physical attendance page must be retested.
This Android evidence does not establish iPhone reliability.

## iPhone zero-frame report

The subsequent iPhone report passes all initialization stages and six model
runs with stable 1315 tensors, but every camera attempt fails with the generic
`Face verification stopped` message and the frame list is empty. That is a
failure before blink measurements. The old bridge discarded the reason for
release, so this report cannot prove whether a live timeout, frame error or
explicit cancellation caused it. A first-live timeout is the leading hypothesis:
the live request had a 10 second limit, and blank-detector warmup does not
exercise mesh inference on a real face.

The bridge now allows up to 60 seconds until the first complete face-landmark
result, then retains its 10 second per-frame bound. Each timeout identifies
the operation, and initialization/frame failures retain their specific reason.
Diagnostic version 5 records camera permission, stream readiness, request and
response events without images. Stop/background cancellation still releases
the runtime immediately. Human PWA challenge timing starts after the first
sample, so shader preparation does not consume the 35 second blink challenge.
Blink cutoffs and identity matching are unchanged. Physical iPhone confirmation
remains required; longer startup time is not evidence of a successful fix.
