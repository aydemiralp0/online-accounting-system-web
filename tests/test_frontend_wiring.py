"""Arayüz (app.js / index.html) ile backend API'sinin birbirine bağlı olduğunu doğrular."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "app.js").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "index.html").read_text(encoding="utf-8")


class FrontendWiringTests(unittest.TestCase):
    def test_every_element_id_used_by_app_js_exists_in_index_html(self):
        used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', APP_JS))
        defined = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', INDEX_HTML))
        self.assertEqual(sorted(used - defined), [])

    def test_invoice_management_endpoints_are_reachable_from_the_ui(self):
        expected = {
            "fatura düzenleme (PUT)": r'/api/invoices/\$\{editing\}`,\{method:"PUT"',
            "fatura iptali": r"/api/invoices/\$\{invoice\.id\}/cancel",
            "fatura silme": r'/api/invoices/\$\{invoice\.id\}`,\{method:"DELETE"',
            "fatura PDF": r"/api/reports/invoices/\$\{invoice\.id\}/pdf",
            "fatura CSV": r"/api/reports/invoices/export",
            "işlem CSV": r"/api/reports/transactions/export",
            "özet PDF": r"/api/reports/summary/pdf",
        }
        for label, pattern in expected.items():
            with self.subTest(label):
                self.assertRegex(APP_JS, pattern)

    def test_new_invoice_buttons_do_not_pass_click_event_as_invoice(self):
        self.assertIn('addEventListener("click",()=>openInvoiceDialog())', APP_JS)

    def test_dashboard_charts_use_chartjs(self):
        for canvas_id in ("monthly-chart", "net-chart", "category-chart"):
            with self.subTest(canvas_id):
                self.assertRegex(INDEX_HTML, rf'<canvas id="{canvas_id}"')
                self.assertIn(f'"{canvas_id}"', APP_JS)
        self.assertNotIn("<svg id=", INDEX_HTML)
        self.assertEqual(len(re.findall(r"new Chart\(", APP_JS)), 1)
        for chart_type in ("bar", "line", "doughnut"):
            self.assertIn(f'type:"{chart_type}"', APP_JS)

    def test_chartjs_is_loaded_before_app_js(self):
        library = INDEX_HTML.index('src="/vendor/chart.umd.js"')
        script = INDEX_HTML.index('src="app.js"')
        self.assertLess(library, script)
        self.assertTrue((ROOT / "vendor" / "chart.umd.js").is_file())
        self.assertTrue((ROOT / "vendor" / "LICENSE-chartjs.md").is_file())


if __name__ == "__main__":
    unittest.main()
