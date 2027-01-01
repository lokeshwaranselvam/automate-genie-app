# FaceRes and BecauseofAI MobileFace evaluation — 2026-11-14

**FaceRes with five-point alignment is the stronger candidate for a physical
iPhone PWA pilot.** This evaluation did not enable either model for attendance,
change the APK/native implementation, modify Server Scripts, or deploy anything.

## Recognition results

The same pinned public set was used: 25 photos, nine labeled identities,
38 same-person pairs and 262 different-person pairs. No employee photos or ERP
data were used. Each configuration ran three complete passes with identical
embeddings and stable TFJS tensor counts/bytes.

All rows below use **cosine similarity >= 0.65** as a common diagnostic
comparison, not an approved production threshold.

| Model | Crop / channels | Correct same-person matches | Wrong different-person matches | Genuine pairs rejected |
|---|---|---:|---:|---:|
| FaceRes, 1024-D | Human rotation-corrected crop / RGB | 35 / 38 | 0 / 262 | 3 |
| FaceRes, 1024-D | Five-point alignment / RGB | **37 / 38** | **0 / 262** | **1** |
| MobileFace, 256-D | Human crop / RGB | 21 / 38 | 24 / 262 | 17 |
| MobileFace, 256-D | Five-point alignment / RGB | 6 / 38 | 0 / 262 | 32 |
| MobileFace, 256-D | Five-point alignment / BGR | 6 / 38 | 0 / 262 | 32 |
| MobileFace, 256-D | Human crop / BGR | 23 / 38 | 30 / 262 | 15 |

FaceRes's five-point same-person similarities ranged from 0.648251 to
0.880559; different-person scores ranged from 0.236472 to 0.628389.
The one same-person rejection scored 0.648251. This sample has a small gap
between the groups, but selecting a threshold from this same dataset would
overfit the evaluation. Calibrate on separate consenting employee samples and
validate against held-out people/devices before deployment.

As an exploratory check only, choosing a separate threshold just above each
model's highest different-person score on this same set retained 38/38 genuine
pairs for FaceRes/five-point RGB, versus 29/38 for MobileFace/five-point RGB.
This favors FaceRes even when the models are allowed separate thresholds,
but these thresholds were selected using the evaluation data and are not
independently validated production settings.

MobileFace is smaller and inference-only timings were lower on this desktop,
but the crop/threshold tradeoff was much worse. Raising or lowering its
threshold did not provide a satisfactory result across the recorded sweep.
These results apply to these exact exports and pipelines, not every model
using the MobileFace name.

Human's default distance-derived similarity was also recorded separately.
For FaceRes/Human cropping, its suggested diagnostic threshold of 0.5 matched
28/38 genuine pairs and produced 0/262 wrong matches. That score is **not**
cosine similarity; do not copy its threshold into the existing cosine API.
The generic Human FaceRes score mapping is not validated for raw MobileFace
descriptors and is not an approved MobileFace matching policy.

## Model and input contracts

Assets are pinned in `tool/face_candidate_assets.json` and downloaded only to
ignored `build/face_model_candidates/`. They are not added to production
`web/face/vendor`, the PWA release ZIP, or Android assets.

- FaceRes weights: 6,978,814 bytes; input RGB NHWC 224x224, raw 0..255.
  Execute only `global_pooling/Mean`, yielding 1024 features. Age/gender output
  branches are not executed or saved in this test.
- MobileFace weights: 2,183,192 bytes; input NHWC 112x112, raw 0..255.
  The exported graph already subtracts 127.5 and multiplies by 1/128. External
  normalization would duplicate it. Output `batchnorm0/add_1` has 256 features.
  RGB and BGR were both evaluated because the original MXNet examples use
  OpenCV input while Human's image pipeline is RGB.
- Human crops are rotated and resized according to the library pipeline.
  The five-point control uses the previously checked public-fixture alignment
  shared with the SFace positive control. Five-point 112px crops are resized
  to 224px for FaceRes in this comparison.
- Cosine calculations L2-normalize the appropriate model's descriptors.
  Templates from SFace, FaceRes, and MobileFace must never be mixed.

Asset/source references:

- https://github.com/vladmandic/human/wiki/Models
- https://github.com/vladmandic/human/blob/main/src/face/faceres.ts
- https://github.com/becauseofAI/MobileFace/blob/master/example/get_face_feature_v3_mxnet.py
- Exact export URLs and SHA-256 checksums are in the candidate asset manifest.

## Supplied Server Scripts and APK isolation

The user's supplied API and Before Insert guard were read directly from the
attachments and executed against mocked Frappe fixtures. **26 checks passed**,
including both existing SFace IDs, threshold 0.5, guest rejection, reference
ownership, CSRF, receipt expiry/replay, and the supplied guard's employee,
department, email-marker and explicit-account rules.

The supplied guard differs from the local repository's rollout-user list.
Neither copy was overwritten. The supplied scripts currently reject both
unapproved browser model IDs, as expected. No allowlist or threshold changes
are needed for these standalone recognition experiments.

A before/after SHA-256 comparison confirmed that all 44 snapshotted native,
Android and backend files were unchanged. No APK was built and no server
scripts were deployed. Script hashes and detailed mocked results are in
`build/face_model_candidates/supplied-script-results.json`.

If FaceRes is later approved for attendance, extend the **supplied** shared API
and guard with a distinct browser model ID and server-selected calibrated
policy, while retaining both SFace IDs and their 0.5 policy. Preserve the
supplied attendance rules and existing authentication, CSRF, GPS, expiry and
single-use checks. A new model must not inherit SFace's threshold or template.

## Reproduce

```powershell
python tool/prepare_face_candidates.py
node tool/test_face_candidates.mjs
```

The public-fixture five-point cache is generated by
`node tool/test_face_retest_controls.mjs` if it is not already present.
The candidate tool verifies pinned model and fixture bytes before testing.

To test supplied scripts without deploying them:

```powershell
python tool/test_supplied_face_scripts.py --api "FULL_PATH_TO_API_SCRIPT" --guard "FULL_PATH_TO_BEFORE_INSERT_SCRIPT"
```

Detailed per-pair scores, thresholds, repeats, tensor counts and desktop
timings: `build/face_model_candidates/candidate-results.json`.

## Limits

These are desktop Chrome/WebGL recognition tests and mocked Python backend
checks. Physical iPhone startup, repeated camera scans, blink reliability,
total/peak process memory, and live Frappe Safe Exec remain unverified. TFJS
tensor bytes do not measure total browser/GPU memory. The 300 pairs share
photos and identities and are not a production accuracy estimate. Verify
exact weight provenance/licensing before a production rollout.
