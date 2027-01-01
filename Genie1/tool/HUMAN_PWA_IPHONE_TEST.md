# Human + MobileFaceNet iPhone prototype

## Expanded retest, 2026-11-14

The follow-up used 25 public photos representing nine labeled identities,
with 38 same-person pairs and 262 different-person pairs. Ground truth and
photo hashes are pinned in `tool/face_retest_fixtures.json` from DeepFace's
public test fixtures. No employee photos, ERP requests, or attendance records
were used. All 25 photos were detected and aligned; none was excluded.

| Recognition test | Same-person matches | Wrong matches of different people |
|---|---:|---:|
| Experimental PWA MobileFaceNet, cosine threshold 0.65 | 38 / 38 | 262 / 262 |
| Human's own built-in MobileFaceNet cropping, threshold 0.65 | 38 / 38 | 262 / 262 |
| Existing SFace on the same aligned pixels, threshold 0.5 | 38 / 38 | 0 / 262 |

Three full passes through the PWA MobileFaceNet bridge produced identical
vectors (maximum repeat drift 0). Direct graph execution matched the bridge.
CPU and WebGL differed by at most approximately 1.65e-7 per embedding value.
The current MobileFaceNet different-person similarities were 0.999229 to
0.999961, overlapping same-person similarities of 0.999245 to 0.999987.

Six diagnostic input variants were evaluated: RGB normalized to approximately
-1..1, RGB 0..1, raw RGB 0..255, BGR -1..1, BGR 0..1, and per-image
prewhitening. Every variant accepted all 262 different-person pairs at 0.65.
Changing thresholds across the recorded ranges did not establish clean
same/different separation. These variants are diagnostic controls, not
approved model preprocessing contracts.

The independent SFace CPU control rejected every different-person pair while
accepting every same-person pair in this small set. SFace scores were
0.536170..0.863717 for same-person pairs and -0.110122..0.363549 for different
people. This checks the fixture labels and shared five-point alignment.

Conclusion: the failure reproduces beyond two photos, with both CPU/WebGL
and Human's own cropping. It points toward this particular MobileFaceNet
export/model behavior rather than only the Dart bridge or a WebGL numerical
issue. The exact export/weight cause is not yet established; these results do
not establish that every MobileFaceNet implementation is defective.

Reproduce from Genie1:

```powershell
node tool/test_human_retest.mjs
node tool/test_face_retest_controls.mjs
```

The first command intentionally exits nonzero when identity checks fail.
The control command uses the locally installed `onnxruntime-node` package at
`build/face_native_probe/node_modules/onnxruntime-node`.
Detailed results are in `build/face_retest/expanded-results.json` and
`build/face_retest/control-results.json`. Public-fixture aligned pixels remain
under ignored build output and are not included in the PWA package.

These are desktop recognition-only tests. Capture eye/pose/quality gates are
bypassed in the fixture probe to isolate recognition. The 300 pairs share 25
photos and are not 300 independent people or a production accuracy estimate.
They do not measure iPhone memory, blink reliability, or camera behavior.
Attendance remains on SFace and MobileFaceNet remains diagnostic-only.

This is a **diagnostic-only prototype**, not an approved attendance replacement.
The Human/WebGL runtime loads successfully, produces finite normalized 192-D
embeddings, and completes camera/lifecycle tests in desktop Chrome. However,
the available MobileFaceNet export gave cosine similarity about **0.99978**
for two different public sample people. CPU inference reproduced this result;
changing input scaling or disabling experimental WebGL convolution did not
establish adequate separation. Do not fix this by merely increasing a threshold.

The normal PWA still uses SFace. Android and the Frappe Server Scripts are
unchanged. `PWA_HUMAN_TEST=true` exists only for the standalone Dart test probe;
do not build attendance releases with it. The backend does not accept this
unvalidated model identifier. A replacement export and real-device matching
calibration are required before enabling attendance.

## Local validation results

- Release PWA build and focused Flutter analyzer: passed.
- 88 focused Flutter tests: passed.
- 6 Node geometry/runtime-retry tests, 9 proxy tests, and 2 packaging tests: passed.
- Real Chrome Human/WebGL loading, 12 repeated embeddings with stable tensor
  count, camera lifecycle, cleanup, and reload: passed.
- Different-person identity acceptance: **failed** (report under
  `build/face_browser_test/human-validation.json`).
- The separate Flutter browser suite stalled at its initial loading step and
  was interrupted; it is not counted as passed.
- Physical iPhone operation, total memory consumption, and real employee
  matching remain unverified.

## What is included

- Human 3.3.6, bundled TensorFlow.js, BlazeFace, FaceMesh, and the optional
  Sirius MobileFaceNet export, with pinned URLs and SHA-256 checksums in
  `tool/face_assets.json`. Browser requests use same-origin files.
- Only detection and mesh are enabled in Human. Recognition uses the model
  graph directly, five-point alignment, RGB NHWC `(pixel-127.5)/128`, and L2
  normalization. The export produces 192 values, not SFace's 128.
- WebGL runs in a disposable same-origin iframe so Safari has a real DOM and
  can release the runtime realm on cleanup. No ONNX or MediaPipe Tasks WASM
  is loaded by the new diagnostic path. Detector input is bounded to 640px;
  live samples are bounded to 480px. Requests execute sequentially.
- Eye geometry uses a pilot EAR mapping: <= .12 closed, >= .26 open. It
  requires real-device calibration and is not a certified anti-spoof system.
- `face/human_diagnostics.html` tests model loading, repeated synthetic
  inference, and the camera without ERP calls or saving photos/embeddings.

## Build and test locally

From the Genie1 directory:

```powershell
python tool/build_pwa.py
node tool/test_human_browser.mjs
```

The browser validation writes `build/face_browser_test/human-validation.json`.
Its default exit code is nonzero when different-person matching fails, even
when runtime/camera checks pass. `--runtime-only` explicitly checks runtime
operation without treating the model as identity-validated. Public sample
photos stay under ignored build output, not in the app package.

## iPhone on the same Wi-Fi: local HTTPS

Plain `http://<PC-IP>:<port>` cannot provide normal iPhone camera access.
Use trusted HTTPS. The commands below create a test CA without changing
Windows or iPhone trust settings automatically. Git for Windows supplies
OpenSSL; private keys stay in ignored `build/iphone_https`, outside build/web.

Replace the IP below if the PC's Wi-Fi address changes:

```powershell
python tool/prepare_iphone_https.py --ip 192.168.29.124
python -m http.server 8766 --bind 0.0.0.0 --directory build/iphone_https/public
```

On the iPhone, connected to the same Wi-Fi:

1. Open `http://192.168.29.124:8766/genie-iphone-test-ca.cer` in Safari.
2. Install the downloaded profile in Settings > General > VPN & Device
   Management (or the Profile Downloaded entry).
3. Enable full trust for **Genie iPhone Local Test CA** under Settings >
   General > About > Certificate Trust Settings.

In a second terminal, start the HTTPS PWA/ERP proxy:

```powershell
python tool/serve_pwa_local.py --host 0.0.0.0 --port 8765 --public-origin https://192.168.29.124:8765 --cert build/iphone_https/server.pem --key build/iphone_https/server.key
```

Open on the iPhone:

`https://192.168.29.124:8765/genie/face/human_diagnostics.html`

Run **Test models**, then **Test camera**. Blink several times, Stop, retry,
background/return, and repeat. Download the report. Initialization passing
does not establish attendance identity accuracy or total process memory use.

The normal app is at `https://192.168.29.124:8765/genie/` and uses the existing
SFace runtime. No live ERP scripts have been deployed by this prototype.

If Windows Firewall prompts, allow the test server on your trusted private
network only. Stop both servers after testing and remove the test CA profile
from the iPhone when no longer needed. Never share ca.key or server.key.

## Existing HTTPS port forwarding

An HTTPS forwarding service can terminate TLS while the proxy remains on
loopback. Configure its exact public origin, for example:

```powershell
python tool/serve_pwa_local.py --port 8765 --public-origin https://YOUR-FORWARDED-HOST
```

Forward local HTTP port 8765 and preserve the public Host header. The server
checks that Host and Origin match the configured HTTPS origin, so an arbitrary
forwarded address will intentionally be rejected. No forwarding service is
started or published automatically.

## Attribution

Human: https://github.com/vladmandic/human (MIT, packaged LICENSE).
MobileFaceNet export: https://github.com/vladmandic/human-models at the commit
recorded in the asset manifest. Original implementation:
https://github.com/sirius-ai/MobileFaceNet_TF (packaged Apache-2.0 license).
Input normalization reference:
https://github.com/sirius-ai/MobileFaceNet_TF/blob/master/verification.py.
Check the provenance and terms for the exact replacement weights before rollout.
