import http.client
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tool"))
from serve_pwa_local import LocalPwaServer, local_page_urls


class ProxyTests(unittest.TestCase):
    def test_frappe_root_rpc_get_and_post_reach_erp_without_redirect(self):
        for method, path, body in (
            ('GET', '/?action=verify&employee=TEST&cmd=canteen_employee_access', None),
            ('POST', '/', b'cmd=canteen_employee_access&action=verify&employee=TEST'),
        ):
            with self.subTest(method=method), patch('serve_pwa_local.http.client.HTTPSConnection') as upstream:
                response = upstream.return_value.getresponse.return_value
                response.status = 200
                response.getheader.return_value = None
                response.getheaders.return_value = [('Content-Type', 'application/json')]
                response.read.side_effect = [b'{"message":{"success":true}}', b'']
                status, headers, result = self.request(path, method, body, {
                    'Cookie': 'sid=test', 'X-Frappe-CSRF-Token': 'csrf-test',
                    'Origin': self.server.local_origin,
                    'Content-Type': 'application/x-www-form-urlencoded',
                })
                self.assertEqual(status, 200)
                self.assertEqual(result, b'{"message":{"success":true}}')
                self.assertFalse(any(key.lower() == 'location' for key, value in headers))
                args = upstream.return_value.request.call_args.args
                self.assertEqual(args[:3], (method, path, body))
                self.assertEqual(args[3]['Cookie'], 'sid=test')
                self.assertEqual(args[3]['X-Frappe-CSRF-Token'], 'csrf-test')
                self.assertEqual(args[3]['Origin'], 'https://erp.example.test')
        self.assertEqual(self.request('/')[0], 302)

    def test_page_url_mapping_keeps_paths_queries_and_unrelated_origins(self):
        source = b'''const API="https://erp.example.test/api/method/Tsg";
fetch(`${API}?action=get&all_data=1`);
const other="https://erp.example.test.attacker.test/api/method/Tsg";
const external="https://other.example.test/api";
const relative="/api/resource/Task";'''
        result = local_page_urls(source, "https://erp.example.test", "https://192.168.29.124:8765")
        self.assertIn(b'const API="https://192.168.29.124:8765/api/method/Tsg"', result)
        self.assertIn(b'fetch(`${API}?action=get&all_data=1`)', result)
        for unchanged in (b'https://erp.example.test.attacker.test/api/method/Tsg',
                          b'https://other.example.test/api', b'/api/resource/Task'):
            self.assertIn(unchanged, result)

    def test_html_and_script_api_urls_are_same_origin_before_execution(self):
        for content_type in ("text/html; charset=utf-8", "application/javascript"):
            with self.subTest(content_type=content_type), patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
                response = upstream.return_value.getresponse.return_value
                response.status = 200
                response.getheader.return_value = None
                response.getheaders.return_value = [("Content-Type", content_type),
                    ("X-Frame-Options", "SAMEORIGIN"), ("ETag", "upstream-body")]
                response.read.return_value = b'const API="https://erp.example.test/api/method/Tsg";'
                status, headers, body = self.request("/TG", headers={"Cookie": "sid=test"})
                self.assertEqual(status, 200)
                self.assertIn((self.server.local_origin + '/api/method/Tsg').encode(), body)
                self.assertIn(("X-Frame-Options", "SAMEORIGIN"), headers)
                self.assertFalse(any(key.lower() == 'etag' for key, value in headers))
                self.assertEqual(upstream.return_value.request.call_args.args[3]['Cookie'], 'sid=test')

    def test_api_json_and_binary_downloads_are_not_rewritten(self):
        for content_type in ("application/json", "application/octet-stream"):
            with self.subTest(content_type=content_type), patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
                response = upstream.return_value.getresponse.return_value
                response.status = 200
                response.getheader.return_value = None
                response.getheaders.return_value = [("Content-Type", content_type)]
                expected = b'{"reference":"https://erp.example.test/private/files/image.jpg"}'
                response.read.side_effect = [expected, b'']
                status, _, body = self.request('/api/method/example')
                self.assertEqual(status, 200)
                self.assertEqual(body, expected)

    def test_dev_tunnel_rewritten_host_serves_the_public_https_environment(self):
        values = {"SITE_URL": "https://erp.example.test/", "URL": "https://erp.example.test/api/method/company.api"}
        with tempfile.TemporaryDirectory() as root:
            with LocalPwaServer(0, root, values, public_origin="https://pilot.devtunnels.ms", dev_tunnel=True) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    for origin, expected in ((f"http://localhost:{server.server_port}", 200),
                                             ("https://pilot.devtunnels.ms", 200),
                                             ("https://attacker.test", 403)):
                        connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
                        connection.request("GET", "/genie/assets/.env", headers={
                            "Host": f"localhost:{server.server_port}", "Origin": origin,
                        })
                        response = connection.getresponse()
                        body = response.read()
                        self.assertEqual(response.status, expected)
                        if expected == 200:
                            self.assertIn(b"SITE_URL=https://pilot.devtunnels.ms/", body)
                        connection.close()
                finally:
                    server.shutdown()
                    thread.join()

    def test_dev_tunnel_cannot_be_enabled_without_an_https_public_origin(self):
        values = {"SITE_URL": "https://erp.example.test/", "URL": "https://erp.example.test/api/method/company.api"}
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                LocalPwaServer(0, root, values, dev_tunnel=True)

    def test_lan_http_and_invalid_forwarding_origins_are_rejected(self):
        values = {"SITE_URL": "https://erp.example.test/", "URL": "https://erp.example.test/api/method/company.api"}
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, "LAN hosting requires HTTPS"):
                LocalPwaServer(0, root, values, host="0.0.0.0")
            for origin in ("http://phone.test", "https://phone.test/path", "https://user:pass@phone.test"):
                with self.subTest(origin=origin), self.assertRaises(ValueError):
                    LocalPwaServer(0, root, values, public_origin=origin)

    def test_https_forwarding_origin_is_used_without_weakening_host_checks(self):
        values = {"SITE_URL": "https://erp.example.test/", "URL": "https://erp.example.test/api/method/company.api"}
        with tempfile.TemporaryDirectory() as root:
            with LocalPwaServer(0, root, values, public_origin="https://phone.example.test") as server:
                self.assertEqual(server.local_origin, "https://phone.example.test")
                self.assertIn(b"SITE_URL=https://phone.example.test/", server.environment)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "index.html").write_text("local app")
        self.server = LocalPwaServer(0, self.root, {
            "SITE_URL": "https://erp.example.test/",
            "URL": "https://erp.example.test/api/method/itgenie.api_utils",
        })
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.directory.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        connection.request(method, path, body, {"Host": self.server.local_origin.removeprefix("http://"), **(headers or {})})
        response = connection.getresponse()
        result = response.status, response.getheaders(), response.read()
        connection.close()
        return result

    def test_environment_is_local_without_changing_the_build(self):
        (self.root / "assets").mkdir()
        original = b"SITE_URL=https://erp.example.test/"
        (self.root / "assets/.env").write_bytes(original)
        status, _, body = self.request("/genie/assets/.env")
        self.assertEqual(status, 200)
        self.assertIn(f"URL={self.server.local_origin}/api/method/itgenie.api_utils".encode(), body)
        self.assertIn(b"WEB_PROXY_ERP_ORIGIN=https://erp.example.test", body)
        self.assertEqual((self.root / "assets/.env").read_bytes(), original)

    def test_foreign_origin_and_dns_rebinding_cannot_reach_erp(self):
        with patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
            for headers in ({"Host": "attacker.test"}, {"Origin": "https://attacker.test"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
                self.assertEqual(self.request("/api/method/logout", "POST", headers=headers)[0], 403)
            upstream.assert_not_called()

    def test_cross_site_navigation_can_load_only_the_public_shell(self):
        headers = {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
        }
        with patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
            for path in ("/genie/", "/genie/index.html"):
                status, _, body = self.request(path, headers=headers)
                self.assertEqual(status, 200)
                self.assertEqual(body, b"local app")
            self.assertEqual(self.request("/", headers=headers)[0], 302)
            for path in ("/api/method/logout", "/genie/assets/.env", "/genie/../api/method/logout", "/?cmd=logout"):
                self.assertEqual(self.request(path, headers=headers)[0], 403)
            self.assertEqual(self.request("/genie/", "POST", headers=headers)[0], 403)
            self.assertEqual(self.request("/genie/", headers={
                **headers, "Sec-Fetch-Dest": "iframe",
            })[0], 403)
            self.assertEqual(self.request("/genie/", headers={
                **headers, "Origin": "https://attacker.test",
            })[0], 403)
            self.assertEqual(self.request("/genie/", headers={
                **headers, "Host": "attacker.test",
            })[0], 403)
            upstream.assert_not_called()

    def test_cross_site_diagnostic_navigation_keeps_api_and_resource_guards(self):
        (self.root / "face").mkdir()
        (self.root / "face/diagnostics.html").write_text("diagnostic page")
        path = "/genie/face/diagnostics.html"
        headers = {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
        }
        with patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
            self.assertEqual(self.request(path, headers=headers)[::2], (200, b"diagnostic page"))
            self.assertEqual(self.request(path, "POST", headers=headers)[0], 403)
            for extra in (
                {"Sec-Fetch-Dest": "iframe"},
                {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"},
                {"Origin": "https://attacker.test"},
                {"Host": "attacker.test"},
            ):
                self.assertEqual(self.request(path, headers={**headers, **extra})[0], 403)
            for blocked in ("/api/method/logout", "/genie/assets/.env", "/genie/face/face_worker.js"):
                self.assertEqual(self.request(blocked, headers=headers)[0], 403)
            upstream.assert_not_called()

    def test_login_cookie_and_csrf_are_forwarded_without_a_shared_cookie_jar(self):
        with patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
            response = upstream.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = None
            response.getheaders.return_value = [
                ("Set-Cookie", "sid=test; Domain=erp.example.test; Path=/; Secure; HttpOnly; SameSite=Lax"),
                ("Set-Cookie", "user_id=test; Path=/; Secure"),
                ("Content-Type", "application/json"),
            ]
            response.read.side_effect = [b'{"message":"test"}', b""]
            status, headers, _ = self.request("/api/method/itgenie.api_utils.login", "POST", b"{}", {
                "Cookie": "sid=previous", "X-Frappe-CSRF-Token": "csrf-test",
                "Origin": self.server.local_origin, "Referer": self.server.local_origin + "/genie/",
                "Content-Type": "application/json",
            })
            self.assertEqual(status, 200)
            cookies = [value for key, value in headers if key.lower() == "set-cookie"]
            self.assertEqual(len(cookies), 2)
            self.assertEqual(cookies[0], "sid=test; Path=/; Secure; HttpOnly; SameSite=Lax")
            forwarded = upstream.return_value.request.call_args.args
            self.assertEqual(forwarded[:3], ("POST", "/api/method/itgenie.api_utils.login", b"{}"))
            self.assertEqual(forwarded[3]["Cookie"], "sid=previous")
            self.assertEqual(forwarded[3]["X-Frappe-CSRF-Token"], "csrf-test")
            self.assertEqual(forwarded[3]["Origin"], "https://erp.example.test")
            self.assertEqual(forwarded[3]["Referer"], "https://erp.example.test/genie/")

    def test_static_traversal_is_rejected_and_local_worker_does_not_cache(self):
        self.assertEqual(self.request("/genie/%2e%2e/index.html")[0], 404)
        status, _, body = self.request("/genie/pwa-sw.js")
        self.assertEqual(status, 200)
        self.assertNotIn(b"caches.open", body)
        self.assertNotIn(b"'fetch'", body)

    def test_upstream_failure_returns_a_safe_gateway_error(self):
        with patch("serve_pwa_local.http.client.HTTPSConnection") as upstream:
            upstream.return_value.request.side_effect = OSError("sensitive internal detail")
            status, _, body = self.request("/api/method/ping")
            self.assertEqual(status, 502)
            self.assertNotIn(b"sensitive", body)


if __name__ == "__main__":
    unittest.main()
