# FaceRes local iPhone PWA pilot

ERP WebView data routing: the local HTTPS proxy rewrites exact configured ERP
origins in HTML and JavaScript before page scripts execute. Absolute API URLs
therefore use the same authenticated local origin during Wi-Fi testing, including
GET, form/JSON POST and upload requests. JSON API payloads and binary downloads
are unchanged, and cookie/CSRF forwarding and frame restrictions stay enabled.
Restart the proxy after updating `tool/serve_pwa_local.py`; do not run duplicate
instances on port 8765. On live, host `/AGpwa/` on the same ERP origin
`https://erp.homegeniegroup.in`; ERP pages and their absolute API URLs then use
that origin directly. The local proxy is not deployed in the static ZIP.
Frappe RPC calls using `GET /?cmd=...` or `POST /` are forwarded to ERP with
the original query/body, cookie and CSRF headers. Only a bare GET/HEAD `/`
redirects to the PWA. Cross-site root RPC requests remain blocked. This fixes
Canteen's employee verification receiving HTML instead of its JSON result;
the employee lookup and Canteen API are unchanged.

Latest update: the FaceRes PWA uses a **Take photo** button for enrollment and
attendance. Install the paired scripts from `frappe_server_scripts/faceres_shutter/`
before testing the main app. They record that no blink was performed. The
separate diagnostics page retains its blink test. Earlier results below refer
to the preceding pilot. APK capture behavior remains unchanged.

The current local release was built with:

```powershell
python tool/build_pwa.py --face-runtime faceres
```

The build defines `PWA_FACERES_PILOT=true` for web only. Native Android still
uses its original SFace model. A normal build without this option continues
to default to SFace. Do not use the proxy's bare `--build` option to rebuild
this pilot; run the explicit build command above first.

The FaceRes contract is RGB, five-point 112px alignment resized to NHWC 224px,
raw 0..255, descriptor `global_pooling/Mean`, L2-normalized 1024-D output and
cosine comparison. Model ID: `human-faceres-fivepoint-rgb-1024-v1`.

Both saved-script attachments supplied in this conversation match the updated
pilot scripts' executable code. They accept that ID at pilot threshold 0.65
and retain both existing SFace IDs at 0.5. Thirty-one mocked checks passed;
this does not independently prove the saved live ERP state. No ERP scripts
were deployed by the local build.

The real browser bridge/Dart pipeline smoke test passed: initialization,
12 repeated finite normalized 1024-D embeddings with stable tensor count,
camera lifecycle, same-photo recompression matching, different public-photo
rejection, cleanup and reload. Run `node tool/test_faceres_browser.mjs` to
repeat it. Full PWA release build and focused analyzer also passed.

## Same-Wi-Fi access

PC Wi-Fi address during setup: `192.168.29.124`.

- App: https://192.168.29.124:8765/genie/
- Model/camera diagnostics: https://192.168.29.124:8765/genie/face/faceres_diagnostics.html
- Public test CA: http://192.168.29.124:8766/genie-iphone-test-ca.cer

On the iPhone, install the downloaded CA profile, then enable full trust for
**Genie iPhone Local Test CA** in Settings > General > About > Certificate
Trust Settings. Use Safari on the same Wi-Fi, allow camera/location access,
and open a new tab to avoid an older loaded app instance.

The HTTPS proxy and certificate server were started locally. To restart the
proxy from Genie1:

```powershell
python tool/serve_pwa_local.py --host 192.168.29.124 --port 8765 --public-origin https://192.168.29.124:8765 --cert build/iphone_https/server.pem --key build/iphone_https/server.key
```

The certificate server must serve only the public certificate directory:

```powershell
python -m http.server 8766 --bind 192.168.29.124 --directory build/iphone_https/public
```

If the PC IP changes, regenerate the server certificate with
`python tool/prepare_iphone_https.py --ip NEW_IP` and update the URLs/origin.
Keep private keys outside build/web. Remove the test CA from the iPhone
after testing is finished.

Physical iPhone initialization, memory use, blink reliability and real ERP
attendance remain to be verified on the phone. This is a controlled pilot;
threshold 0.65 still requires independent employee/device calibration.
