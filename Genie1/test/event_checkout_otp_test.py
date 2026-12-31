from test.business_policy_stub import install as install_business_policy
"""Attachment-only checkout and report contracts, without a live ERP."""
import ast
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]

class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__

class EventCheckoutAttachmentTest(unittest.TestCase):
    def run_checkout(self, filename, attachment=True, checked_in=True, checked_out=False, otp=None, photo_required=False):
        doc = Row(custom_check_in='2026-10-16 09:00:00' if checked_in else None,
                  custom_check_out='2026-10-16 10:00:00' if checked_out else None,
                  custom_otp='historical', custom_whats_app=None, owner='sales@example.test', starts_on='2026-10-16',
                  event_category='Site Visit' if photo_required else 'Bank')
        doc.save = Mock()
        def exists(doctype, filters):
            if doctype == 'File':
                self.assertEqual(filters, {
                    'attached_to_doctype': 'Event', 'attached_to_name': 'EVENT-1',
                    'is_folder': 0, 'file_url': ['is', 'set'],
                })
                return 'FILE-1' if attachment else None
            self.assertEqual(doctype, 'Visit')
            return False
        frappe = SimpleNamespace(
            session=Row(user='sales@example.test'),
            utils=SimpleNamespace(today=lambda: '2026-10-16'),
            get_doc=Mock(return_value=doc),
            db=SimpleNamespace(exists=Mock(side_effect=exists), get_value=Mock(return_value=None), rollback=Mock()),
            log_error=Mock(), get_traceback=lambda: 'trace',
        )
        source = (ROOT / 'backend_patches' / filename).read_text(encoding='utf-8')
        source = source.replace('        from frappe.utils.safe_exec import call_whitelisted_function', '')
        bridge = install_business_policy(frappe)
        if photo_required: bridge.overrides['"min_count": 0'] = '"min_count": 1'
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'event_checkout')
        node.decorator_list = []
        namespace = dict(frappe=frappe, now_datetime=lambda: datetime(2026, 10, 16, 10), call_whitelisted_function=bridge)
        helpers = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == '_plain_message']
        exec(compile(ast.Module(body=helpers + [node], type_ignores=[]), filename, 'exec'), namespace)
        result = namespace['event_checkout']('sales@example.test', 'EVENT-1',
            custom_otp=otp, address='Site', working_hrs='01:00')
        return result, doc, frappe

    def test_missing_attachment_blocks_before_visit_lookup_or_checkout_writes(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            with self.subTest(filename=filename):
                result, doc, frappe = self.run_checkout(filename, attachment=False, photo_required=True)
                self.assertEqual(result['status'], 'error')
                self.assertIn('Attach a visit photo', result['message'])
                doc.save.assert_not_called()
                self.assertIsNone(doc.custom_check_out)
                self.assertEqual(frappe.db.exists.call_count, 1)

    def test_attachment_allows_checkout_without_any_otp_configuration(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            for otp in [None, '', 'wrong', 123]:
                with self.subTest(filename=filename, legacy_otp=otp):
                    result, doc, _ = self.run_checkout(filename, otp=otp)
                    self.assertEqual(result['status'], 'success')
                    self.assertEqual(doc.status, 'Completed')
                    self.assertEqual(doc.custom_otp, 'historical')
                    self.assertEqual(doc.custom_check_out_location, 'Site')
                    self.assertEqual(doc.custom_duration, '01:00')
                    doc.save.assert_called_once_with(ignore_permissions=True)

    def test_photo_requirement_disabled_allows_missing_attachment_without_file_query(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            result, doc, frappe = self.run_checkout(filename, attachment=False)
            self.assertEqual(result['status'], 'success')
            self.assertEqual(doc.status, 'Completed')
            self.assertEqual(doc.custom_otp, 'historical')
            self.assertEqual(frappe.db.exists.call_args_list[0].args[0], 'Visit')
            self.assertEqual(frappe.db.exists.call_count, 1)

    def test_existing_checkin_and_completed_guards_are_preserved(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            for kwargs, message in [({'checked_in': False}, 'Cannot check out before check-in'),
                                    ({'checked_out': True}, 'Already Checked Out')]:
                result, doc, frappe = self.run_checkout(filename, **kwargs)
                self.assertEqual(result['message'], message)
                frappe.db.exists.assert_not_called()
                doc.save.assert_not_called()

class EventCheckoutDistanceTest(unittest.TestCase):
    """Google distance is best effort and never blocks closing a visit."""
    def run_checkout(self, filename, last_lat_lng=None, previous=(), google=None, timeout=False, latitude='11.0', longitude='76.0'):
        doc = Row(custom_check_in='2026-10-16 09:00:00', custom_check_out=None, owner='sales@example.test',
                  starts_on='2026-10-16', event_category='Bank')
        doc.save = Mock()
        visit = Row(latitude=latitude, longitude=longitude, custom_check_in_time=datetime(2026, 10, 16, 9))
        visit.save = Mock()
        class Timeout(Exception): pass
        requests = SimpleNamespace(exceptions=SimpleNamespace(RequestException=Exception, Timeout=Timeout))
        def request(*args, **kwargs):
            if timeout: raise Timeout()
            return SimpleNamespace(text=__import__('json').dumps(google))
        requests.request = Mock(side_effect=request)
        frappe = SimpleNamespace(
            session=Row(user='sales@example.test'), utils=SimpleNamespace(today=lambda: '2026-10-16'),
            get_doc=Mock(side_effect=lambda doctype, name: visit if doctype == 'Visit' else doc),
            conf={'google_maps_api_key': 'key'}, local=SimpleNamespace(response={}),
            db=SimpleNamespace(exists=Mock(return_value='VISIT-1'), get_value=Mock(return_value='EMP-1'),
                               sql=Mock(return_value=list(previous)), rollback=Mock()),
            log_error=Mock(), get_traceback=lambda: 'trace', throw=Mock(side_effect=ValueError),
        )
        source = (ROOT / 'backend_patches' / filename).read_text(encoding='utf-8')
        source = source.replace('        from frappe.utils.safe_exec import call_whitelisted_function', '')
        bridge = install_business_policy(frappe)
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'event_checkout')
        node.decorator_list = []
        namespace = dict(frappe=frappe, json=__import__('json'), requests=requests,
                         now_datetime=lambda: datetime(2026, 10, 16, 10), call_whitelisted_function=bridge)
        helpers = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == '_plain_message']
        exec(compile(ast.Module(body=helpers + [node], type_ignores=[]), filename, 'exec'), namespace)
        result = namespace['event_checkout']('sales@example.test', 'EVENT-1', lat='11.1', lng='76.1',
            address='Site', last_lat_lng=last_lat_lng)
        frappe.db.sql.assert_not_called()
        return result, doc, visit, requests

    def test_visit_coordinates_override_cached_and_previous_locations(self):
        google = {'status': 'OK', 'rows': [{'elements': [{'status': 'OK', 'distance': {'text': '140 km'}}]}]}
        for filename in ['api_utils.py']:
            for last in [None, '', 'no-comma', '11.0,', '10.79,78.68']:
                with self.subTest(filename=filename, last_lat_lng=last):
                    result, doc, visit, requests = self.run_checkout(
                        filename, last_lat_lng=last, google=google,
                        previous=[Row(event_id='OTHER', destination_lat='10.79', destination_lng='78.68')])
                    self.assertEqual(result['status'], 'success')
                    url = requests.request.call_args.args[1]
                    self.assertIn('origins=11.0,76.0&destinations=11.1,76.1&', url)
                    self.assertIn('mode=driving', url)
                    self.assertEqual(visit.custom_distance, '140 km')
                    self.assertEqual(doc.custom_distance, '140 km')
                    self.assertEqual(visit.destination_lat, '11.1')
                    self.assertEqual(visit.destination_lng, '76.1')

    def test_missing_visit_origin_skips_google_without_using_cached_location(self):
        for filename in ['api_utils.py']:
            for latitude, longitude in [(None, '76.0'), ('11.0', None), ('', '')]:
                with self.subTest(filename=filename, latitude=latitude, longitude=longitude):
                    result, doc, visit, requests = self.run_checkout(
                        filename, latitude=latitude, longitude=longitude, last_lat_lng='10.79,78.68')
                    self.assertEqual(result['status'], 'success')
                    requests.request.assert_not_called()
                    self.assertEqual(doc.status, 'Completed')
                    self.assertEqual(visit.custom_check_out_time, '2026-10-16 10:00:00')

    def test_google_failures_are_logged_without_blocking_checkout(self):
        for filename in ['api_utils.py']:
            for google, timeout in [({'status': 'REQUEST_DENIED'}, False),
                                    ({'status': 'OK', 'rows': [{'elements': [{'status': 'ZERO_RESULTS'}]}]}, False),
                                    (None, True)]:
                with self.subTest(filename=filename, google=google, timeout=timeout):
                    result, doc, visit, requests = self.run_checkout(
                        filename, last_lat_lng='11.0,76.0', google=google, timeout=timeout)
                    self.assertEqual(result['status'], 'success')
                    self.assertIsNone(visit.custom_distance)
                    self.assertEqual(requests.request.call_args.kwargs['timeout'], (3.05, 10))

    def test_ok_google_response_still_records_distance(self):
        google = {'status': 'OK', 'rows': [{'elements': [{'status': 'OK', 'distance': {'text': '4 km'}}]}]}
        for filename in ['api_utils.py']:
            result, doc, visit, _ = self.run_checkout(
                filename, previous=[Row(event_id='Employee Checked In', latitude='11.0', longitude='76.0')], google=google)
            self.assertEqual(result['status'], 'success')
            self.assertEqual(visit.custom_distance, '4 km')
            self.assertEqual(doc.custom_distance, '4 km')


class EventVisitReportWithoutOtpTest(unittest.TestCase):
    def report(self, params=None, owner='sales@example.test', description='', otp='0123', clear_on_save=False, expected_otp='0123', outcomes=None, allow_edit=False, category='Site Visit'):
        event = Row(name='EVENT-1', owner=owner, description=description, custom_otp=otp, custom_whats_app=expected_otp, event_category=category)
        self.last_event = event
        event.save = Mock()
        if clear_on_save:
            event.save.side_effect = lambda **kwargs: event.update(custom_otp='')
        response = {}
        frappe = SimpleNamespace(
            session=SimpleNamespace(user='sales@example.test'),
            form_dict=dict(event_id='EVENT-1', **(params or {})),
            get_doc=Mock(return_value=event), response=response,
            get_all=Mock(return_value=[dict(name='FILE-1', file_name='visit.jpg', file_url='/private/files/visit.jpg', is_private=1)]),
            db=SimpleNamespace(get_value=Mock(side_effect=lambda *args: event.get('custom_otp'))),
            throw=Mock(side_effect=lambda message: (_ for _ in ()).throw(ValueError(message))),
        )
        self.last_frappe = frappe
        script = (ROOT / 'frappe_server_scripts/event_visit_report_api.py').read_text()
        if outcomes is not None:
            script = script.replace('allowed_outcomes = ["Interested", "Not Interested", "Follow-up Required"]',
                                    'allowed_outcomes = ' + repr(outcomes))
        if allow_edit:
            script = script.replace('allow_report_edit_after_submit = False', 'allow_report_edit_after_submit = True')
        policy_call = install_business_policy(frappe)
        if outcomes is not None: policy_call.overrides['["Interested", "Not Interested", "Follow-up Required"]'] = repr(outcomes)
        if allow_edit: policy_call.overrides['"allow_edit_after_submit": False'] = '"allow_edit_after_submit": True'
        exec(compile(script, 'event_visit_report_api.py', 'exec'), {'frappe': frappe})
        if (params or {}).get('action', 'get') == 'get':
            frappe.get_all.assert_called_once_with(
                'File', filters={'attached_to_doctype': 'Event', 'attached_to_name': 'EVENT-1',
                                 'is_folder': 0, 'file_url': ['is', 'set']},
                fields=['name', 'file_name', 'file_url', 'is_private', 'creation'],
                order_by='creation asc, name asc', limit_page_length=100,
            )
        else:
            frappe.get_all.assert_not_called()
        return response['message'], event


    def test_api_outcomes_and_editability_control_report_without_changing_otp(self):
        result, event = self.report(outcomes=['Needs Quote'])
        self.assertEqual(result['outcomes'], ['Needs Quote'])
        self.assertTrue(result['can_edit_report'])
        result, event = self.report(dict(action='save', observation='Visited', outcome='Needs Quote'), outcomes=['Needs Quote'])
        self.assertEqual(result['outcome'], 'Needs Quote')
        self.assertFalse(result['can_edit_report'])
        self.assertEqual(event.custom_otp, '0123')

    def test_retired_outcomes_do_not_unlock_historical_submitted_reports(self):
        result, _ = self.report(description='observation : Visited\nOutcome: Interested', outcomes=['Needs Quote'])
        self.assertTrue(result['is_submitted'])
        self.assertFalse(result['can_edit_report'])
        self.assertEqual(result['outcome'], 'Interested')

    def test_explicit_api_edit_permission_allows_resubmission(self):
        result, event = self.report(dict(action='save', observation='Updated', outcome='Interested'),
                                   description='observation : Visited\nOutcome: Interested', allow_edit=True)
        self.assertTrue(result['can_edit_report'])
        self.assertEqual(event.description, 'observation : Updated\nOutcome: Interested')

    def test_report_flag_matches_each_event_category(self):
        for category in ['Other', 'Others', 'Bank', 'Head Office CH',
                         'Timbe / Bioman Office CH', 'Measurement', 'Installation']:
            with self.subTest(category=category):
                result, _ = self.report(category=category)
                self.assertIs(result['requires_checkout_photo'], False)
                self.assertEqual(result['visit_policy']['uploads']['min_count'], 0)
        result, _ = self.report(category='Collection')
        self.assertIs(result['requires_checkout_photo'], True)

    def test_get_preserves_report_options_and_historical_data(self):
        result, event = self.report(description='observation : Visited\nOutcome: Interested')
        self.assertIs(result['requires_saved_location'], False)
        self.assertIs(result['visit_geofencing_enabled'], False)
        self.assertIs(result['requires_checkout_photo'], True)
        self.assertEqual(result['visit_checkin_radius_meters'], 100)
        self.assertEqual(result['visit_monitoring_radius_meters'], 200)
        self.assertIs(result['visit_monitoring_enabled'], True)
        self.assertEqual(result['checkout_location_categories'], ['Site Visit', 'Installation', 'Complaint Visit'])
        self.assertEqual(result['checkout_location_visit_types'], ['New'])
        self.assertTrue(result['is_submitted'])
        self.assertEqual(result['observation'], 'Visited')
        self.assertEqual(result['outcome'], 'Interested')
        self.assertNotIn('custom_otp', result)
        self.assertEqual(result['event_category'], 'Site Visit')
        self.assertEqual(result['attachments'][0]['file_name'], 'visit.jpg')
        event.save.assert_not_called()

    def test_report_saves_without_otp_and_ignores_legacy_otp_parameter(self):
        for params in ({}, {'custom_otp': 'wrong'}, {'custom_otp': ''}):
            result, event = self.report(dict(action='save', observation='Visited',
                                            outcome='Interested', **params), expected_otp=None)
            self.assertTrue(result['is_submitted'])
            self.assertIs(result['requires_saved_location'], False)
            self.assertIs(result['visit_geofencing_enabled'], False)
            self.assertIs(result['requires_checkout_photo'], True)
            self.assertEqual(result['visit_checkin_radius_meters'], 100)
            self.assertEqual(result['visit_monitoring_radius_meters'], 200)
            self.assertIs(result['visit_monitoring_enabled'], True)
            self.assertEqual(result['checkout_location_categories'], ['Site Visit', 'Installation', 'Complaint Visit'])
            self.assertEqual(result['checkout_location_visit_types'], ['New'])
            self.assertEqual(event.description, 'observation : Visited\nOutcome: Interested')
            self.assertEqual(event.custom_otp, '0123')
            event.save.assert_called_once_with(ignore_permissions=True)

    def test_assignment_and_submitted_report_locks_are_preserved(self):
        with self.assertRaisesRegex(ValueError, 'not assigned'):
            self.report(owner='other@example.test')
        self.last_frappe.get_all.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'already been submitted'):
            self.report(dict(action='save', observation='Changed', outcome='Interested'),
                        description='observation : Visited\nOutcome: Interested')

    def test_observation_and_outcome_validations_remain(self):
        for observation, outcome in [('', 'Interested'), ('Visited', 'invalid')]:
            with self.assertRaises(ValueError):
                self.report(dict(action='save', observation=observation, outcome=outcome))

    def test_retired_otp_action_does_not_modify_event(self):
        with self.assertRaisesRegex(ValueError, 'Invalid action'):
            self.report(dict(action='save_otp', custom_otp='0123'))
        self.last_event.save.assert_not_called()

class EventOtpVerificationTest(unittest.TestCase):
    def load(self, filename, owner='sales@example.test'):
        event = Row(name='EVENT-1', owner=owner, custom_otp='0123')
        event.save = Mock()
        class DoesNotExistError(Exception): pass
        class PermissionError(Exception): pass
        def throw(message, exc=ValueError): raise exc(message)
        frappe = SimpleNamespace(get_doc=Mock(return_value=event),
                                 session=SimpleNamespace(user='sales@example.test'),
                                 get_roles=Mock(return_value=[]), throw=throw,
                                 DoesNotExistError=DoesNotExistError, PermissionError=PermissionError,
                                 db=SimpleNamespace(commit=Mock(), exists=Mock(return_value=None)),
                                 msgprint=Mock(), log_error=Mock(), get_traceback=lambda: 'trace')
        random = SimpleNamespace(randint=Mock(return_value=1234))
        tree = ast.parse((ROOT / 'backend_patches' / filename).read_text())
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ['send_otp', 'verify_otp', '_ensure_event_access']]
        for function in functions:
            function.decorator_list = []
        namespace = dict(frappe=frappe, random=random, OTHER_USER_READ_ROLES=("System Manager", "HR Manager"))
        exec(compile(ast.Module(body=functions, type_ignores=[]), filename, 'exec'), namespace)
        return namespace, frappe, random

    def test_generation_uses_four_digits_and_existing_verification_still_matches(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            with self.subTest(filename=filename):
                api, frappe, random = self.load(filename)
                self.assertEqual(api['verify_otp']('0123', 'EVENT-1')['status'], 'success')
                self.assertEqual(api['verify_otp']('9999', 'EVENT-1')['status'], 'error')
                self.assertEqual(api['send_otp']('EVENT-1')['status'], 'success')
                random.randint.assert_called_once_with(1000, 9999)
                self.assertEqual(frappe.get_doc.return_value.custom_otp, 1234)
                frappe.msgprint.assert_not_called()
                self.assertNotIn('1234', str(api['send_otp']('EVENT-1')))

    def test_unassigned_user_cannot_regenerate_event_otp(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            with self.subTest(filename=filename):
                api, frappe, random = self.load(filename, owner='other@example.test')
                self.assertEqual(api['send_otp']('EVENT-1')['status'], 'error')
                random.randint.assert_not_called()
                frappe.get_doc.return_value.save.assert_not_called()
                self.assertEqual(frappe.get_doc.return_value.custom_otp, '0123')

    def test_invalid_verification_codes_are_rejected_before_database_lookup(self):
        for filename in ['api_utils.py', 'api_single_device_updated.py']:
            api, frappe, _ = self.load(filename)
            for otp in ['123', '12345', '123456', '12a4']:
                self.assertEqual(api['verify_otp'](otp, 'EVENT-1')['status'], 'error')
            frappe.get_doc.assert_not_called()


if __name__ == '__main__':
    unittest.main()
