"""CRM Deal details in the mobile event_details API, without a live ERP."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "backend_patches/api_utils.py"


class Doc(dict):
    __getattr__ = dict.get

    def as_dict(self):
        return dict(self)


def event_details(event, reference):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "event_details")
    node.decorator_list = []
    frappe = SimpleNamespace(utils=SimpleNamespace(flt=lambda value: float(value or 0)), get_doc=lambda doctype, name: event if doctype == "Event" else reference)
    scope = {"frappe": frappe, "_ensure_event_access": lambda doc: None}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "api_utils.py", "exec"), scope)
    return scope["event_details"]("EV-1")["reference_details"]


class DealEventDetailsTest(unittest.TestCase):
    def event(self, doctype, **values):
        return Doc(name="EV-1", event_category="Site Visit", custom_product_enquired="Bioman",
                   event_participants=[Doc(reference_doctype=doctype, reference_docname="REF-1")], **values)

    def test_deal_supplies_customer_and_map_link(self):
        deal = Doc(lead_name="Customer", mobile_no="9000000000", custom_customer_location=[
            Doc(doctype="Customer Location", name="ROW-1", location_type="Site", location=" https://maps.app.goo.gl/abc ")])
        self.assertEqual(event_details(self.event("CRM Deal", custom_deal_location="ROW-1"), deal), [{
            "doctype": "CRM Deal", "name": "REF-1", "party_name": "Customer",
            "custom_product_enquired": "Bioman", "contact_mobile": "9000000000",
            "map_link": "https://maps.app.goo.gl/abc"}])

    def test_picked_row_wins_when_a_deal_has_two_sites(self):
        deal = Doc(products=[Doc(doctype="CRM Products", name="P-1")], custom_customer_location=[
            Doc(doctype="Customer Location", name="ROW-1", location_type="Site", location="https://maps.app.goo.gl/one"),
            Doc(doctype="Customer Location", name="ROW-2", location_type="Site", location="https://maps.app.goo.gl/two", latitude="13.05", longitude="80.2"),
            Doc(doctype="Customer Location", name="ROW-3", location_type="Home", location="https://maps.app.goo.gl/home"),
            Doc(doctype="Customer Location", name="ROW-4", location_type="Others", location="https://maps.app.goo.gl/four", event_id="EV-1")])

        def link(**values):
            return event_details(self.event("CRM Deal", **values), deal)[0]["map_link"]
        self.assertEqual(link(custom_deal_location="ROW-1", location="Site"), "https://maps.app.goo.gl/one")
        self.assertEqual(link(custom_deal_location="ROW-2", location="Site"), "13.05,80.2")
        self.assertEqual(link(custom_deal_location="DELETED", location="Home"), "")
        self.assertEqual(link(), "https://maps.app.goo.gl/four")
        deal["custom_customer_location"].pop()
        self.assertEqual(link(location="Home"), "https://maps.app.goo.gl/home")
        self.assertEqual(link(location="Site"), "", "two Sites must never be guessed")

    def test_deal_without_location_still_loads(self):
        result = event_details(self.event("CRM Deal"), Doc(organization="Company"))[0]
        self.assertEqual((result["party_name"], result["map_link"]), ("Company", ""))

    def test_opportunity_response_is_unchanged(self):
        opportunity = Doc(opportunity_from="Customer", party_name="Customer",
                          custom_product_enquired="Timbe", contact_mobile="9000000000")
        self.assertEqual(event_details(self.event("Opportunity"), opportunity), [{
            "doctype": "Opportunity", "name": "REF-1", "opportunity_from": "Customer",
            "party_name": "Customer", "custom_product_enquired": "Timbe", "contact_mobile": "9000000000"}])


if __name__ == "__main__":
    unittest.main()
