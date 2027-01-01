"""Run mocked compatibility checks against explicitly supplied Server Scripts.

No ERP network calls, script deployment, database writes, or APK modifications.
This is not a live Frappe Safe Exec validation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "test"))
import mobile_face_auth_test as fixtures

API_SOURCE = ""
GUARD_SOURCE = ""


class SuppliedApiTests(fixtures.MobileFaceAuthTest):
    @classmethod
    def setUpClass(cls):
        cls.script = API_SOURCE


class SuppliedGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = API_SOURCE

    def setUp(self):
        fixtures.MobileFaceAuthTest.setUp(self)
        self.user = "person.trainee@example.test"
        self.frappe.session.user = self.user
        self.department = "IT And Digital - HBPPL"

    log_error = fixtures.MobileFaceAuthTest.log_error
    get_doc = fixtures.MobileFaceAuthTest.get_doc
    exists = fixtures.MobileFaceAuthTest.exists
    set_value = fixtures.MobileFaceAuthTest.set_value
    run_api = fixtures.MobileFaceAuthTest.run_api
    enroll = fixtures.MobileFaceAuthTest.enroll
    verify = fixtures.MobileFaceAuthTest.verify

    def get_value(self, doctype, name, fields, as_dict=False):
        if doctype == "User":
            return self.user
        if doctype == "Employee":
            user = self.user if name == "EMP-1" else "another@example.test"
            return fixtures.Row(user_id=user, department=self.department) if as_dict else user
        return fixtures.MobileFaceAuthTest.get_value(self, doctype, name, fields, as_dict)

    def guard(self, receipt=None, **values):
        values = {"cmd": "company.api.checkin", **values}
        if receipt:
            values["face_verification"] = receipt["record_id"]
        self.frappe.form_dict = fixtures.Row(values)
        document = fixtures.Document(employee="EMP-1", log_type="IN")
        exec(compile(GUARD_SOURCE, "supplied_guard.py", "exec"),
             {"frappe": self.frappe, "json": json, "doc": document})

    def test_apk_sface_versions_keep_threshold_and_single_use_receipts(self):
        self.enroll()
        for version in ("opencv-sface-2021dec-v1", "opencv-sface-2021dec-int8bq-v1"):
            status = self.run_api(model_version=version)
            self.assertEqual(status["minimum_similarity"], .5)
            receipt = self.verify(model_version=version)
            self.guard(receipt)
            self.assertTrue(json.loads(self.store[receipt["record_id"]].content)["used"])
            with self.assertRaisesRegex(ValueError, "used or expired"):
                self.guard(receipt)

    def test_unapproved_browser_models_remain_rejected(self):
        for version in ("human-faceres-1024-test", "becauseofai-mobileface-256-test", "human-mobilefacenet-192-rgb-v1"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "model has changed"):
                self.run_api(model_version=version)
        self.assertFalse(self.created)

    def test_guard_preserves_it_department_and_email_rules(self):
        for user in ("person.trainee@example.test", "person.itdigital@example.test"):
            self.user = user
            self.frappe.session.user = user
            with self.assertRaisesRegex(ValueError, "Complete face verification"):
                self.guard()
            self.department = "Other Department"
            self.guard()
            self.department = "IT And Digital - HBPPL"

    def test_guard_preserves_explicit_finance_user_rule(self):
        self.user = "murugan.finance@homegeniegroup.com"
        self.frappe.session.user = self.user
        self.department = "Other Department"
        with self.assertRaisesRegex(ValueError, "Complete face verification"):
            self.guard()

    def test_other_users_skip_receipt_but_cannot_use_another_employee(self):
        self.user = "employee@example.test"
        self.frappe.session.user = self.user
        self.guard()
        self.frappe.form_dict = fixtures.Row(cmd="company.api.checkin")
        with self.assertRaisesRegex(ValueError, "employee or action"):
            exec(compile(GUARD_SOURCE, "supplied_guard.py", "exec"), {
                "frappe": self.frappe, "json": json,
                "doc": fixtures.Document(employee="EMP-OTHER", log_type="IN"),
            })

    def test_wrong_model_or_owner_in_receipt_is_rejected(self):
        self.enroll()
        receipt = self.verify()
        record = self.store[receipt["record_id"]]
        original = json.loads(record.content)
        record.content = json.dumps({**original, "model_version": "unapproved-model"})
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.guard(receipt)
        record.content = json.dumps(original)
        record.owner = self.user
        with self.assertRaisesRegex(ValueError, "does not belong"):
            self.guard(receipt)

    def test_expired_receipt_rejected(self):
        self.enroll()
        receipt = self.verify()
        self.store[receipt["record_id"]].creation = "2026-10-12 09:57:59"
        with self.assertRaisesRegex(ValueError, "used or expired"):
            self.guard(receipt)

    def test_guests_rejected(self):
        self.frappe.session.user = "Guest"
        with self.assertRaisesRegex(ValueError, "Sign in"):
            self.guard()

    def test_faceres_policy_reuses_reference_and_keeps_sface_threshold(self):
        version = "human-faceres-fivepoint-rgb-1024-v1"
        if version not in self.script:
            self.skipTest("Supplied script has no FaceRes pilot policy.")
        reference = self.enroll()["reference_file"]
        status = self.run_api(model_version=version)
        self.assertEqual(status["minimum_similarity"], .65)
        self.assertEqual(status["reference_file"], reference)
        self.assertEqual(self.run_api()["minimum_similarity"], .5)
        with self.assertRaisesRegex(ValueError, "did not match"):
            self.verify(model_version=version, similarity=.64)
        receipt = self.verify(model_version=version, similarity=.65)
        self.guard(receipt)
        with self.assertRaisesRegex(ValueError, "used or expired"):
            self.guard(receipt)

    def test_faceres_guard_cannot_accept_sface_threshold(self):
        version = "human-faceres-fivepoint-rgb-1024-v1"
        if version not in self.script:
            self.skipTest("Supplied script has no FaceRes pilot policy.")
        self.enroll()
        receipt = self.verify(model_version=version)
        record = self.store[receipt["record_id"]]
        metadata = json.loads(record.content)
        metadata["similarity"] = .6
        record.content = json.dumps(metadata)
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.guard(receipt)

    def test_sface_boundary_stays_compatible(self):
        self.enroll()
        for version in ("opencv-sface-2021dec-v1", "opencv-sface-2021dec-int8bq-v1"):
            receipt = self.verify(model_version=version, similarity=.5)
            self.guard(receipt)

    def test_faceres_retains_csrf_gps_and_blink_requirements(self):
        version = "human-faceres-fivepoint-rgb-1024-v1"
        if version not in self.script:
            self.skipTest("Supplied script has no FaceRes pilot policy.")
        self.enroll()
        for change in ({"csrf_token": "wrong"}, {"blink_completed": False}, {"latitude": None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(model_version=version, **change)

    def test_faceres_checkout_receipt(self):
        version = "human-faceres-fivepoint-rgb-1024-v1"
        if version not in self.script:
            self.skipTest("Supplied script has no FaceRes pilot policy.")
        self.enroll()
        receipt = self.verify(model_version=version, verification_action="attendance_out")
        self.frappe.form_dict = fixtures.Row(cmd="company.api.checkout", face_verification=receipt["record_id"])
        exec(compile(GUARD_SOURCE, "supplied_guard.py", "exec"), {
            "frappe": self.frappe, "json": json,
            "doc": fixtures.Document(employee="EMP-1", log_type="OUT"),
        })
        self.assertTrue(json.loads(self.store[receipt["record_id"]].content)["used"])

    def test_shutter_first_enrollment_and_daily_in_out(self):
        if 'shutter_allowed' not in self.script:
            self.skipTest('Script does not enable shutter capture.')
        version = 'human-faceres-fivepoint-rgb-1024-v1'
        status = self.run_api(model_version=version)
        self.assertIn('shutter', status['capture_modes'])
        enrolled = self.enroll(model_version=version, capture_mode='shutter', blink_completed=False)
        reference = enrolled['reference_file']
        self.assertTrue(enrolled['enrolled'])
        with self.assertRaisesRegex(ValueError, 'already registered'):
            self.enroll(model_version=version, capture_mode='shutter', blink_completed=False)
        for action in ['attendance_in', 'attendance_out']:
            receipt = self.verify(model_version=version, capture_mode='shutter',
                                  blink_completed=False, verification_action=action)
            metadata = json.loads(self.store[receipt['record_id']].content)
            self.assertIs(metadata['blink_completed'], False)
            self.assertEqual(metadata['capture_mode'], 'shutter')
            self.assertEqual(metadata['reference_file'], reference['name'])
            self.frappe.form_dict = fixtures.Row(
                cmd='company.api.checkin' if action == 'attendance_in' else 'company.api.checkout',
                face_verification=receipt['record_id'])
            document = fixtures.Document(employee='EMP-1', log_type='IN' if action == 'attendance_in' else 'OUT')
            exec(compile(GUARD_SOURCE, 'supplied_guard.py', 'exec'),
                 {'frappe': self.frappe, 'json': json, 'doc': document})
            with self.assertRaisesRegex(ValueError, 'used or expired'):
                exec(compile(GUARD_SOURCE, 'supplied_guard.py', 'exec'),
                     {'frappe': self.frappe, 'json': json, 'doc': document})

    def test_shutter_cannot_weaken_apk_policy_or_fake_blink(self):
        if 'shutter_allowed' not in self.script:
            self.skipTest('Script does not enable shutter capture.')
        self.enroll()
        for version in ['opencv-sface-2021dec-v1', 'opencv-sface-2021dec-int8bq-v1']:
            self.assertNotIn('shutter', self.run_api(model_version=version)['capture_modes'])
            with self.assertRaisesRegex(ValueError, 'only enabled'):
                self.verify(model_version=version, capture_mode='shutter', blink_completed=False)
            with self.assertRaisesRegex(ValueError, 'blink scan'):
                self.verify(model_version=version, blink_completed=False)
        version = 'human-faceres-fivepoint-rgb-1024-v1'
        for change in [{'similarity': .64}, {'latitude': None}, {'csrf_token': 'wrong'},
                       {'blink_completed': True}, {'capture_mode': 'unknown'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(**{'model_version': version, 'capture_mode': 'shutter',
                               'blink_completed': False, **change})

    def test_shutter_guard_rejects_invalid_capture_metadata(self):
        if 'shutter_allowed' not in self.script:
            self.skipTest('Script does not enable shutter capture.')
        self.enroll()
        receipt = self.verify(model_version='human-faceres-fivepoint-rgb-1024-v1',
                              capture_mode='shutter', blink_completed=False)
        record = self.store[receipt['record_id']]
        metadata = json.loads(record.content)
        for change in [{'model_version': 'opencv-sface-2021dec-int8bq-v1'},
                       {'capture_mode': 'unknown'}, {'blink_completed': True},
                       {'capture_mode': 'blink'}, {'similarity': .6}]:
            record.content = json.dumps({**metadata, **change})
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'does not match'):
                self.guard(receipt)


def main():
    global API_SOURCE, GUARD_SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True, type=Path)
    parser.add_argument("--guard", required=True, type=Path)
    args = parser.parse_args()
    sources = {"api": args.api.read_bytes(), "guard": args.guard.read_bytes()}
    API_SOURCE, GUARD_SOURCE = sources["api"].decode("utf-8-sig"), sources["guard"].decode("utf-8-sig")
    suite = unittest.TestSuite([
        unittest.defaultTestLoader.loadTestsFromTestCase(SuppliedApiTests),
        unittest.defaultTestLoader.loadTestsFromTestCase(SuppliedGuardTests),
    ])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    report = {"tests": result.testsRun, "passed": result.wasSuccessful(),
              "failures": len(result.failures), "errors": len(result.errors),
              "suppliedScriptSha256": {key: hashlib.sha256(value).hexdigest() for key, value in sources.items()},
              "scope": "Mocked Python execution only; no live Frappe validation or deployment."}
    destination = ROOT / "build/face_model_candidates"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "supplied-script-results.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
