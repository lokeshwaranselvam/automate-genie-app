"""Exercise readable warnings through the API's existing response contracts."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class ApiWarningMessageTest(unittest.TestCase):
    def setUp(self):
        source = (Path(__file__).resolve().parents[1] /
                  'backend_patches/api_utils.py').read_text(encoding='utf-8')
        source = source.replace('        from frappe.utils.safe_exec import call_whitelisted_function', '')
        nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]
        for node in nodes:
            node.decorator_list = []
        self.frappe = SimpleNamespace(
            session=SimpleNamespace(user='user@example.test'), form_dict={},
            ValidationError=type('ValidationError', (Exception,), {}),
            local=SimpleNamespace(response={}),
            db=SimpleNamespace(get_value=Mock(), rollback=Mock()),
            log_error=Mock(), get_traceback=lambda: 'original diagnostic',
        )
        self.bridge = Mock()
        self.api = dict(frappe=self.frappe, call_whitelisted_function=self.bridge)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'api_utils.py', 'exec'), self.api)

    def test_arbitrary_markup_entities_and_line_breaks(self):
        clean = self.api['_plain_message']
        cases = [
            ('<p>Check <strong>your visit</strong>&nbsp;first.</p><div>Try again.<br>Later</div>',
             'Check your visit first.\nTry again.\nLater'),
            ('&lt;em&gt;Visit required&lt;/em&gt; &amp; check-in required',
             'Visit required & check-in required'),
            ('<custom-tag>Keep this</custom-tag><!-- hidden --><script>bad()</script><style>x{}</style>',
             'Keep this'),
            ('Distance < 5 km & time > 2 minutes', 'Distance < 5 km & time > 2 minutes'),
            ('Check-Out Created Successfully', 'Check-Out Created Successfully'),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(clean(raw), expected)

    def test_checkout_validation_remains_error_and_rolls_back(self):
        self.frappe.db.get_value.side_effect = self.frappe.ValidationError(
            '<p>Cannot check out.</p><p>Complete <b>your visit</b> &amp; retry.</p>')
        self.api['checkout']('user@example.test')
        self.assertEqual(self.frappe.local.response, {
            'message': 'Cannot check out.\nComplete your visit & retry.',
            'http_status_code': 500,
        })
        self.frappe.db.rollback.assert_called_once()
        self.frappe.log_error.assert_called_once()

    def test_event_policy_denials_keep_status_and_clean_reason(self):
        for endpoint, action in [('event_checkin', 'check_in'), ('event_checkout', 'check_out')]:
            with self.subTest(endpoint=endpoint):
                self.bridge.return_value = {'policy': {'actions': {
                    action: {'allowed': False, 'reason': '<p>Attach a <b>photo</b>&nbsp;first.</p>'},
                }}}
                result = self.api[endpoint]('user@example.test', 'EVENT-1')
                self.assertEqual(result, {'status': 'error', 'message': 'Attach a photo first.'})

    def test_event_validation_errors_are_cleaned_without_exposing_unexpected_errors(self):
        for endpoint, action in [('event_checkin', 'check_in'), ('event_checkout', 'check_out')]:
            self.bridge.return_value = {'policy': {'actions': {action: {'allowed': True}}}}
            for error, expected in [
                (self.frappe.ValidationError('<div>Visit <b>required</b>.</div>'), 'Visit required.'),
                (RuntimeError('private database details'), 'Unable to complete the request. Please try again.'),
            ]:
                with self.subTest(endpoint=endpoint, error=type(error).__name__):
                    self.frappe.get_doc = Mock(side_effect=error)
                    result = self.api[endpoint]('user@example.test', 'EVENT-1')
                    self.assertEqual(result, {'status': 'error', 'message': expected})


if __name__ == '__main__':
    unittest.main()
