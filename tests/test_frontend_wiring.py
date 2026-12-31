"""Arayüz (app.js / index.html) ile backend API'sinin birbirine bağlı olduğunu doğrular."""
import json
import re
import unittest
from pathlib import Path

from hesap.invoices import QUANTITY_UNITS

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "app.js").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "index.html").read_text(encoding="utf-8")
LOGIN_HTML = (ROOT / "login.html").read_text(encoding="utf-8")
LOGIN_JS = (ROOT / "login.js").read_text(encoding="utf-8")
STYLES_CSS = (ROOT / "styles.css").read_text(encoding="utf-8")


class FrontendWiringTests(unittest.TestCase):
    def test_every_element_id_used_by_app_js_exists_in_index_html(self):
        used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', APP_JS))
        defined = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', INDEX_HTML))
        self.assertEqual(sorted(used - defined), [])

    def test_invoice_management_endpoints_are_reachable_from_the_ui(self):
        expected = {
            "fatura düzenleme (PUT)": r'/api/invoices/\$\{editing\}`,\{method:"PUT"',
            "fatura iptali": r"/api/invoices/\$\{invoice\.id\}/cancel",
            "iade": r'/api/invoices/\$\{invoice\.id\}/refunds`,\{method:"POST"',
            "iade silme": r'/api/invoices/\$\{invoice\.id\}/refunds/\$\{refund\.id\}`,\{method:"DELETE"',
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
        self.assertNotIn('addEventListener("click",openInvoiceDialog)', APP_JS)

    def test_dashboard_invoice_button_navigates_to_invoices(self):
        self.assertIn('$("quick-invoice").addEventListener("click",()=>{location.hash="invoices";})', APP_JS)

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


    def test_every_change_refreshes_the_open_view(self):
        self.assertIn('currentRoute==="dashboard"?loadDashboard():lists[currentRoute]?.load()', APP_JS)
        for start, end in (
            ('$("transaction-form").addEventListener("submit"', "\n});"),
            ("function transactionRow(record)", "\n}"),  # silme
            ('$("customer-form").addEventListener("submit"', "\n});"),
            ('$("customer-delete-confirm").addEventListener("click"', "\n});"),
            ('$("invoice-form").addEventListener("submit"', "\n});"),
            ('$("invoice-payment-form").addEventListener("submit"', "\n});"),
            ('$("category-form").addEventListener("submit"', "\n});"),
            ('$("category-delete-form").addEventListener("submit"', "\n});"),
            ("async function cancelInvoice(", "\n}"),
            ("async function deleteInvoice(", "\n}"),
            ("async function deleteInvoicePayment(", "\n}"),
            ("async function deleteInvoiceRefund(", "\n}"),
            ('$("invoice-refund-form").addEventListener("submit"', "\n});"),
            ("async function offerLegacyImport()", "\n}"),
        ):
            with self.subTest(start):
                source = APP_JS[APP_JS.index(start):]
                self.assertIn("refreshView();", source[:source.index(end)])


    def test_transaction_form_is_locked_while_saving(self):
        source = APP_JS[APP_JS.index('$("transaction-form").addEventListener("submit"'):]
        source = source[:source.index("\n});")]
        self.assertLess(source.index("setTransactionSaving(true)"), source.index("await api("))
        self.assertIn("finally { if (visit===transactionVisit) setTransactionSaving(false); }", source)
        self.assertNotIn("editingId", source[source.index("await api("):])  # hedef istekten önce alınır

    def test_late_invoice_detail_is_ignored(self):
        source = APP_JS[APP_JS.index("async function openInvoiceDetail("):]
        source = source[:source.index("\n}")]
        self.assertIn("invoiceDetailRequest?.abort()", source)
        self.assertEqual(source.count("if(request.signal.aborted)return;"), 2)  # yanıt ve hata
        self.assertNotIn('$("invoice-detail-body").append(', source)

    def test_lists_and_csv_share_the_server_side_filters(self):
        expected = {
            "transaction": ["q", "type", "category_id", "month"],
            "customer": ["q"],
            "invoice": ["q", "customer_id", "status", "due_from", "due_to"],
        }
        for name, params in expected.items():
            with self.subTest(name):
                fields = re.search(rf"const {name}Filters = \{{(.+?)\}};", APP_JS).group(1)
                self.assertEqual(re.findall(r"(\w+):", fields), params)
                for element_id in re.findall(r'"([\w-]+)"', fields):
                    self.assertRegex(INDEX_HTML, rf'<(input|select) id="{element_id}"[^>]* autocomplete="off"')
        for element_id in re.findall(r'"([\w-]+)"', re.search(r"const invoiceFilters = \{(.+?)\};", APP_JS).group(1)):
            with self.subTest(element_id):
                self.assertRegex(INDEX_HTML, rf'<label[^>]*>[^<]+<(input|select) id="{element_id}"')
        self.assertIn("filter=query()", APP_JS)
        csv = APP_JS[APP_JS.index("function downloadListCsv("):]
        self.assertIn("downloadReport(`${path}${list.query()}`", csv[:csv.index("\n}")])
        self.assertIn('downloadListCsv(lists.transactions,"/api/reports/transactions/export"', APP_JS)
        self.assertIn('downloadListCsv(lists.invoices,"/api/reports/invoices/export"', APP_JS)

    def test_lists_are_never_requested_without_a_limit(self):
        self.assertIn("const pageSize = 50;", APP_JS)
        self.assertIn("limit=${pageSize}&page=${page}", APP_JS)
        self.assertNotRegex(APP_JS, r"""api\(["'`]/api/(transactions|customers|invoices)["'`]\)""")
        self.assertIn('api("/api/transactions?limit=1&page=1")', APP_JS)  # eski kayıtları aktarma yalnızca toplamı sorar

    def test_every_list_has_the_shared_paging_elements(self):
        prefixes = re.findall(r'createList\(\{ prefix:"([\w-]*)"', APP_JS)
        self.assertEqual(prefixes, ["", "invoice-", "customer-"])
        for prefix in prefixes:
            with self.subTest(prefix):
                for name in ("rows", "count", "record-info", "empty-title", "empty-copy", "empty-add"):
                    self.assertIn(f' id="{prefix}{name}"', INDEX_HTML)
                self.assertRegex(INDEX_HTML, rf'<p id="{prefix}filter-status" class="sr-only" role="status">')
                self.assertRegex(INDEX_HTML, rf'id="{prefix}table-wrap" role="region" aria-label="[^"]+" tabindex="-1" hidden>')
                self.assertRegex(INDEX_HTML, rf'<div id="{prefix}empty" class="empty" tabindex="-1" hidden>')
                self.assertRegex(INDEX_HTML, rf'<nav class="pager" id="{prefix}pager" aria-label="[^"]+" hidden>')
                for name, label in (("previous", "Önceki"), ("next", "Sonraki"), ("retry", "Tekrar dene")):
                    self.assertRegex(INDEX_HTML, rf'<button [^>]*id="{prefix}{name}" type="button"[^>]*>{label}</button>')

    def test_new_list_request_aborts_the_previous_one(self):
        source = APP_JS[APP_JS.index(" async function load({"):]
        source = source[:source.index("\n }")]
        self.assertIn("request?.abort();", source)
        self.assertEqual(source.count("if (current.signal.aborted) return;"), 3)  # yanıt, boşalan sayfa, hata

    def test_customer_selects_use_the_options_endpoint(self):
        # customers yalnızca setCustomers içinde değişir; seçenekler de orada yenilenir.
        self.assertEqual(len(re.findall(r"\bcustomers\s*=(?!=)", APP_JS)), 2)
        source = APP_JS[APP_JS.index("function setCustomers(list)"):]
        self.assertIn("customers=list;", source)
        self.assertIn("new Option(customer.name,String(customer.id))", source[:source.index("\n}")])
        self.assertEqual(APP_JS.count('api("/api/customers/options"'), 1)
        for start in ('$("customer-form").addEventListener("submit"', '$("customer-delete-confirm").addEventListener("click"'):
            with self.subTest(start):
                source = APP_JS[APP_JS.index(start):]
                self.assertIn("loadCustomerOptions();", source[:source.index("\n});")])


    def test_categories_come_only_from_the_api(self):
        self.assertEqual(APP_JS.count('api("/api/categories",'), 1)
        self.assertEqual(len(re.findall(r"\bcategories\s*=(?!=)", APP_JS)), 2)  # tanım ve setCategories
        for name in ("Kira", "Faturalar", "Ulaşım", "Personel", "Ürün satışı"):
            self.assertNotIn(f'"{name}", "', APP_JS)
        self.assertRegex(INDEX_HTML, r'<select id="category" required></select>')
        self.assertIn("syncFilters:syncCategoryFilter", APP_JS)
        for start in ("async function openForm(", "async function openInvoicePayment("):
            with self.subTest(start):
                source = APP_JS[APP_JS.index(start):]
                self.assertRegex(source[:source.index("showModal()")], r"if ?\(!await loadCategories\(\)\) ?return;")

    def test_category_management_matches_the_api_contract(self):
        self.assertIn('api(id?`/api/categories/${id}`:"/api/categories",{method:id?"PUT":"POST"', APP_JS)
        self.assertIn('`/api/categories/${category.id}${target?`?move_to=${target.id}`:""}`,{method:"DELETE"}', APP_JS)
        self.assertIn('category_id:Number($("invoice-payment-category").value)', APP_JS)
        self.assertRegex(INDEX_HTML, r'<input id="category-name" maxlength="40"')
        # Yönetim düğmelerinin tamamı tek pencerededir ve o pencere tek düğmeyle açılır.
        self.assertEqual(APP_JS.count('$("category-dialog").showModal()'), 1)

    def test_new_dashboard_request_aborts_the_previous_one(self):
        source = APP_JS[APP_JS.index("async function loadDashboard()"):]
        source = source[:source.index("\n}")]
        self.assertIn("dashboardRequest?.abort();dashboardRequest=request;", source)
        self.assertIn("{signal:request.signal}", source)
        self.assertIn("if(request.signal.aborted)return;", source)


    def test_add_customer_link_closes_the_invoice_dialog(self):
        self.assertIn('id="invoice-add-customer"', INDEX_HTML)
        source = APP_JS[APP_JS.index('$("invoice-add-customer").addEventListener("click"'):]
        source = source[:source.index("\n});")]
        self.assertLess(source.index('$("invoice-dialog").close()'), source.index("openCustomerDialog()"))


    def test_legacy_records_are_imported_only_after_confirmation(self):
        source = APP_JS[APP_JS.index("async function offerLegacyImport()"):]
        source = source[:source.index("\n}")]
        asked = source.index("if (!confirm(")
        self.assertIn("${legacy.length} kayıt", source[asked:])
        self.assertLess(source.index(".total>0) return;"), asked)
        self.assertLess(asked, source.index("/api/transactions/import"))
        self.assertLess(asked, source.index("localStorage.removeItem(storageKey)"))
        self.assertIn("sessionStorage.setItem(importDeclinedKey", source)
        self.assertEqual(APP_JS.count("/api/transactions/import"), 1)
        self.assertEqual(APP_JS.count("localStorage.removeItem(storageKey)"), 1)


    def test_dates_follow_turkey_time(self):
        self.assertIn('const timeZone = "Europe/Istanbul";', APP_JS)
        self.assertIn("formatTimestamp(customer.created_at)", APP_JS)
        self.assertNotIn("created_at?.slice", APP_JS)
        # "Bugün" yalnızca today() ile alınır; tarayıcının saat dilimine göre gün/ay/yıl okunmaz.
        self.assertNotRegex(APP_JS, r"\.get(FullYear|Month|Date)\(\)")


    def test_toast_moves_into_the_open_dialog_and_is_announced(self):
        self.assertIn('topLayer().append($("toast"))', APP_JS)
        self.assertIn('region.setAttribute("role", "status")', APP_JS)
        self.assertIn('attributeFilter: ["open"]', APP_JS)
        # Görünen kutu taşındığı için duyuruyu ayrı alan yapar; metin iki kez okunmamalı.
        self.assertRegex(INDEX_HTML, r'<div id="toast" aria-hidden="true" hidden>')


    def test_monthly_charts_have_a_text_table(self):
        for key in ("monthly-chart", "net-chart"):
            with self.subTest(key):
                self.assertRegex(INDEX_HTML, rf'<canvas id="{key}"[^>]*aria-describedby="{key}-data-summary"')
                self.assertRegex(INDEX_HTML, rf'<details class="chart-data" id="{key}-data"><summary id="{key}-data-summary">')
                self.assertIn(f'fill("{key}-rows"', APP_JS)
        self.assertIn("renderChartTables(series,period.year);", APP_JS)


    def test_failed_dashboard_request_hides_stale_data_and_offers_retry(self):
        source = APP_JS[APP_JS.index("async function loadDashboard()"):]
        source = source[:source.index("\n}")]
        failure = source[source.index("}catch(error){"):]
        self.assertLess(failure.index("if(request.signal.aborted)return;"), failure.index('$("dashboard-content").hidden=true;'))
        self.assertIn('$("dashboard-retry").hidden=false;', failure)
        # İçerik, grafikler çizilmeden önce görünür olmalı; gizli alanda çizilen grafik sıfır boyutlu kalır.
        self.assertLess(source.index('$("dashboard-content").hidden=false;'), source.index("drawDashboardCharts();"))
        content = INDEX_HTML[INDEX_HTML.index('id="dashboard-content"'):INDEX_HTML.index('id="view-transactions"')]
        for element_id in ("dashboard-income", "monthly-chart", "monthly-chart-data", "net-chart-data", "dashboard-recent-rows"):
            self.assertIn(f'id="{element_id}"', content)


    def test_overdue_label_is_separate_from_the_due_date(self):
        self.assertIn('due.append(dueLabel," ",late);', APP_JS)
        self.assertIn('invoice.is_overdue?", gecikmiş":""', APP_JS)
        self.assertRegex(STYLES_CSS, r"\.overdue-date-cell small \{\s*display: block;")


    def test_chart_grid_has_no_half_empty_row(self):
        grid = INDEX_HTML[INDEX_HTML.index('class="dashboard-chart-grid"'):INDEX_HTML.index('class="dashboard-widget-grid"')]
        panels = re.findall(r'<article class="(chart-panel[^"]*)"', grid)
        self.assertEqual(panels, ["chart-panel chart-panel-wide", "chart-panel", "chart-panel"])


    def test_pages_declare_the_favicon(self):
        for page in ("index.html", "login.html"):
            with self.subTest(page):
                self.assertIn('<link rel="icon" href="/favicon.svg"', (ROOT / page).read_text(encoding="utf-8"))


    def test_invoice_tables_become_cards_without_losing_table_roles(self):
        self.assertIn('prepareCardTable(rows.closest("table"));', APP_JS)
        self.assertIn("table.append(tbody);prepareCardTable(table);", APP_JS)
        helper = APP_JS[APP_JS.index("function prepareCardTable(table)"):]
        helper = helper[:helper.index("\n}")]
        for role in ("table", "rowgroup", "row", "columnheader", "cell"):
            with self.subTest(role):
                self.assertIn(f'"{role}"', helper)
        self.assertIn(".card-table td::before", STYLES_CSS)


    def test_transaction_and_customer_tables_become_cards_on_narrow_screens(self):
        mobile = STYLES_CSS[STYLES_CSS.index("/* Dar ekranda fatura, işlem ve müşteri tabloları"):]
        for table in ("transaction-table", "customer-table"):
            with self.subTest(table):
                self.assertIn(f'<table class="{table}">', INDEX_HTML)
                self.assertIn(f".{table}.card-table tbody tr {{", mobile)
        self.assertEqual(STYLES_CSS.count("min-width: 760px"), 1)
        self.assertRegex(STYLES_CSS, r"\.table-wrap \{\s*position: relative;")

    def test_company_and_customer_forms_have_every_billing_field(self):
        for prefix in ("company", "customer"):
            keys = re.findall(r'"(\w+)"', re.search(rf"\b{prefix}Keys=\[(.+?)\]", APP_JS).group(1))
            self.assertLessEqual({"name", "address", "tax_office", "tax_number"}, set(keys))
            for key in keys:
                element_id = f"{prefix}-{key.replace('_', '-')}"
                with self.subTest(element_id):  # sunucu verilmeyen alanı boşaltır; her alan formda bulunmalı
                    self.assertRegex(INDEX_HTML, rf'<(input|textarea) id="{element_id}"[^>]*aria-describedby="[^"]*{element_id}-error"')
                    self.assertIn(f'<p id="{element_id}-error" class="form-error"></p>', INDEX_HTML)
            self.assertRegex(INDEX_HTML, rf'<textarea id="{prefix}-address"[^>]*maxlength="300"')
            self.assertRegex(INDEX_HTML, rf'<input id="{prefix}-tax-number"[^>]*inputmode="numeric"')
            self.assertRegex(INDEX_HTML, rf'<p id="{prefix}-form-error" class="form-error" role="alert"')

    def test_company_form_appears_only_after_the_saved_details_arrive(self):
        self.assertIn('<form id="company-form" novalidate hidden>', INDEX_HTML)
        source = APP_JS[APP_JS.index("async function loadCompany()"):]
        source = source[:source.index("\n}")]
        self.assertLess(source.index('$("company-form").hidden=true;'), source.index('api("/api/business",'))
        self.assertLess(source.index('api("/api/business",'), source.index('$("company-form").hidden=false;'))
        self.assertNotIn('$("company-form").hidden=false;', source[source.index("} catch (error) {"):])
        self.assertIn('api("/api/business",{method:"PUT",body:JSON.stringify(data)})', APP_JS)

    def test_unsaved_settings_are_not_lost_silently(self):
        route = APP_JS[APP_JS.index("function renderRoute()"):]
        route = route[:route.index("\n}")]
        self.assertLess(route.index("!leaveSettings()"), route.index("[data-view]"))
        logout = APP_JS[APP_JS.index('$("logout-button").addEventListener'):]
        self.assertLess(logout.index("if (!leaveSettings()) return;"), logout.index("/api/auth/logout"))
        self.assertIn('addEventListener("beforeunload",event=>{ if (settingsDirty())', APP_JS)

    def test_invoice_detail_shows_the_parties_stored_with_the_invoice(self):
        self.assertIn('invoiceParty("Satıcı",invoice.seller),invoiceParty("Müşteri",invoice.customer)', APP_JS)
        source = APP_JS[APP_JS.index("function invoiceParty("):]
        self.assertNotIn("innerHTML", source[:source.index("\n}")])
        self.assertRegex(STYLES_CSS, r"\.invoice-parties p \{[^}]*white-space: pre-line;")

    def test_vat_rate_belongs_to_the_invoice_line(self):
        self.assertIn("const vatRates = [0, 1, 10, 20];", APP_JS)
        self.assertRegex(APP_JS, r"result\.push\(\{description,quantity_milli:[^}]*,vat_rate:Number\(")
        payload = re.search(r"const payload=\{customer_id:(.+?)\};", APP_JS).group(1)
        self.assertNotIn("invoice_number", payload)  # numarayı sunucu verir
        self.assertNotIn("vat_rate", payload)  # sunucu fatura düzeyindeki oranı reddeder
        self.assertNotIn("invoice.vat_rate", APP_JS)
        self.assertIn("vatLines(invoice.vat_breakdown,code)", APP_JS)

    def test_quantity_units_match_the_api(self):
        units = re.search(r"const quantityUnits = (\[[^\]]+\]);", APP_JS).group(1)
        self.assertEqual(tuple(json.loads(units)), QUANTITY_UNITS)

    def test_live_vat_uses_whole_cents(self):
        source = APP_JS[APP_JS.index("function invoiceItemAmounts("):APP_JS.index("async function openInvoiceDialog(")]
        self.assertNotRegex(source, r"Math\.|parseFloat|toFixed")
        self.assertIn("scaled=cents*vat_rate+50;return {vat_rate,vat_cents:(scaled-scaled%100)/100}", source)

    def test_payment_date_is_limited_like_the_api(self):
        self.assertIn("paymentDate.min=invoice.issue_date; paymentDate.max=today();", APP_JS)
        self.assertIn("if(paymentDate<activePaymentInvoice.issue_date)", APP_JS)

    def test_password_dialog_uses_password_manager_fields(self):
        dialog = INDEX_HTML[INDEX_HTML.index('<dialog id="password-dialog"'):]
        dialog = dialog[:dialog.index("</dialog>")]
        self.assertRegex(dialog, r'<input id="password-username" type="text" autocomplete="username" readonly hidden>')
        for field, autocomplete in (("current", "current-password"), ("new", "new-password"), ("repeat", "new-password")):
            with self.subTest(field):
                self.assertRegex(dialog, rf'<input id="password-{field}" type="password" autocomplete="{autocomplete}"')
        self.assertRegex(dialog, r'<p id="password-form-error"[^>]*role="alert"')
        # Alanların adı yoktur; form yanlışlıkla gönderilse bile şifre URL'ye yazılamaz.
        self.assertNotIn(" name=", dialog)
        topbar = INDEX_HTML[INDEX_HTML.index('<div class="topbar-actions">'):INDEX_HTML.index("</header>")]
        self.assertRegex(topbar, r'id="password-button" aria-label="Hesap güvenliği"')

    def test_password_change_matches_the_api_contract(self):
        source = APP_JS[APP_JS.index('$("password-form").addEventListener("submit"'):]
        source = source[:source.index("\n});")]
        self.assertIn('api("/api/auth/password",{method:"POST",body:JSON.stringify({current_password:current,new_password:next})})', source)
        self.assertLess(source.index("if(button.disabled)return;"), source.index("/api/auth/password"))
        self.assertLess(source.index("button.disabled=true;"), source.index("/api/auth/password"))
        self.assertIn('failure.status===403?"password-current"', source)
        self.assertIn("{ status: response.status }", APP_JS)

    def test_password_fields_are_cleared_whenever_the_dialog_closes(self):
        source = APP_JS[APP_JS.index('$("password-dialog").addEventListener("close"'):]
        source = source[:source.index("\n});")]
        for step in ('$("password-form").reset();', "setPasswordVisible(toggle,false)", '$("password-button").focus();'):
            with self.subTest(step):
                self.assertIn(step, source)
        section = APP_JS[APP_JS.index("// Şifre değiştirme."):]
        self.assertNotRegex(section, r"localStorage|sessionStorage|console\.")

    def test_every_element_id_used_by_login_js_exists_in_login_html(self):
        used = set(re.findall(r"\$\('([A-Za-z0-9_-]+)'\)", LOGIN_JS))
        defined = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', LOGIN_HTML))
        self.assertTrue(used)
        self.assertEqual(sorted(used - defined), [])

    def test_recovery_screens_match_the_api_contract(self):
        self.assertIn("url:'/api/auth/recover'", LOGIN_JS)
        self.assertIn("body.recovery_code=recoveryCode.value;body.new_password=password.value;", LOGIN_JS)
        self.assertIn("if(data.recovery_code)showCode(", LOGIN_JS)
        self.assertIn('api("/api/auth/recovery-code",{method:"POST",body:JSON.stringify({current_password:current})})', APP_JS)
        self.assertIn("me.has_recovery_code!==false", APP_JS)
        self.assertRegex(LOGIN_HTML, r'<input id="recovery-code" type="text" autocomplete="off"[^>]* disabled>')
        # Hata metinleri sunucudan gelir (ör. demo hesabı için farklı bir 403); istemcide sabitlenmez.
        for source in (LOGIN_JS, APP_JS):
            self.assertNotIn("kurtarma kodu hatalı", source)
            self.assertNotIn("Mevcut şifre hatalı", source)

    def test_recovery_code_is_kept_until_the_user_confirms_and_then_removed(self):
        for html, prefix in ((LOGIN_HTML, "code"), (INDEX_HTML, "recovery-code")):
            with self.subTest(prefix):
                self.assertRegex(html, rf'<input class="code-value" id="{prefix}-value" type="text" readonly autocomplete="off"')
                self.assertRegex(html, rf'<button[^>]* id="{"code-continue" if prefix == "code" else "recovery-code-done"}"[^>]* disabled>')
        for source, start, clear in (
            (LOGIN_JS, "$('code-continue').addEventListener", "codeValue.value='';"),
            (APP_JS, '$("recovery-code-done").addEventListener', '$("recovery-code-value").value="";'),
        ):
            with self.subTest(start):
                self.assertRegex(source, r"addEventListener\(['\"]beforeunload['\"],warnBeforeLeaving\)")
                self.assertIn(clear, source[source.index(start):])
        close = APP_JS[APP_JS.index('$("recovery-dialog").addEventListener("cancel"'):]
        close = close[:close.index("\n});")]
        self.assertIn("event.preventDefault();", close)
        self.assertIn('if(!$("recovery-dialog").open)$("recovery-dialog").showModal();', close)

    def test_recovery_code_is_never_stored_or_logged(self):
        section = APP_JS[APP_JS.index("// Kurtarma kodu."):]
        self.assertNotRegex(section, r"localStorage|sessionStorage|console\.")
        self.assertNotRegex(LOGIN_JS, r"localStorage\.setItem|sessionStorage|console\.")


if __name__ == "__main__":
    unittest.main()
