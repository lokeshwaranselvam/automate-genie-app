"""Create a local test CA and IP certificate without installing trust on any device.

Only the public CA certificate goes in build/iphone_https/public. Private keys
stay outside build/web and dist. Requires OpenSSL (Git for Windows includes it).
"""
import argparse
import ipaddress
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def prepare(ip):
    address = str(ipaddress.ip_address(ip))
    executable = shutil.which("openssl")
    if not executable:
        candidate = Path("C:/Program Files/Git/usr/bin/openssl.exe")
        if candidate.is_file():
            executable = str(candidate)
    if not executable:
        raise SystemExit("Install OpenSSL or Git for Windows, then run this command again.")
    destination = ROOT / "build/iphone_https"
    public = destination / "public"
    public.mkdir(parents=True, exist_ok=True)

    def run(*args):
        subprocess.run([executable, *args], cwd=destination, check=True, capture_output=True)

    if not (destination / "ca.pem").is_file():
        run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "365",
            "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=Genie iPhone Local Test CA",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr",
        "-subj", "/CN=Genie Local Test")
    (destination / "server.ext").write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=IP:" + address + ",DNS:localhost,IP:127.0.0.1\n")
    run("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
        "-CAcreateserial", "-out", "server.pem", "-days", "90", "-sha256", "-extfile", "server.ext")
    run("x509", "-in", "ca.pem", "-outform", "DER", "-out", "public/genie-iphone-test-ca.cer")
    print("Public iPhone test certificate:", public / "genie-iphone-test-ca.cer")
    print("Private keys remain in:", destination)
    print("No trust settings were changed. Install and explicitly trust the public CA on the test iPhone.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", required=True, help="Your PC Wi-Fi IPv4 address.")
    prepare(parser.parse_args().ip)
