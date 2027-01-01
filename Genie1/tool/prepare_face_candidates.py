"""Prepare isolated public recognition candidates under ignored build output.

Does not change APK assets, PWA selection, or Frappe Server Scripts.
"""
import hashlib
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def prepare():
    destination = ROOT / "build/face_model_candidates"
    destination.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "tool/face_candidate_assets.json").read_text())
    for entry in manifest["assets"]:
        target = destination / entry["name"]
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == entry["sha256"]:
            continue
        with urllib.request.urlopen(entry["url"], timeout=90) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("Candidate model checksum mismatch: " + entry["name"])
        target.write_bytes(data)
    print("Isolated candidate assets:", destination)


if __name__ == "__main__":
    prepare()
