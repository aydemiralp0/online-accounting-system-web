"""Müşteri, fatura ve tahsilat akışları."""

import csv
from datetime import timedelta
import unittest
from urllib.parse import parse_qs, urlsplit

from browser_case import NOW, TODAY, TODAY_TEXT, BrowserTestCase, expect

NO_INVOICES = {"items": [], "total": 0, "page": 1, "limit": 50}


class CustomerTests(BrowserTestCase):
    def test_add_customer(self):
        self.register()
        self.open_page("customers")
        self.page.get_by_role("button", name="Yeni müşteri").click()
        form = self.page.locator("#customer-form")
        form.get_by_label("Ad soyad / Ünvan").fill("Işık Ltd.")
        form.get_by_label("E-posta").fill("bilgi@ornek.com")
        form.get_by_role("button", name="Müşteriyi kaydet").click()
        self.expect_toast("Müşteri eklendi.")

        self.page.reload()
        expect(self.row("customers", "Işık Ltd.")).to_contain_text("bilgi@ornek.com")


class InvoiceTests(BrowserTestCase):
    def test_dashboard_button_leads_to_a_new_invoice(self):
        self.register()
        self.add_customer("Işık Ltd.")
        self.open_page("dashboard")
        self.page.get_by_role("button", name="Fatura Oluştur").click()
        self.expect_page("invoices")
        self.page.get_by_role("button", name="Yeni fatura").click()

        form = self.page.locator("#invoice-form")
        expect(form.get_by_label("Düzenleme tarihi")).to_have_value(TODAY)
        form.get_by_label("Müşteri *").select_option(label="Işık Ltd.")
        form.get_by_label("Açıklama").fill("Danışmanlık")
        form.get_by_label("Miktar").fill("2")
        form.get_by_label("Birim fiyat (TL)").fill("500")
        form.get_by_label("KDV oranı").select_option("20")
        expect(form.locator(".invoice-grand-total strong")).to_have_text("₺1.200,00")
        form.get_by_role("button", name="Faturayı kaydet").click()
        self.expect_toast("FTR-2026-001 numaralı fatura oluşturuldu.")
        expect(self.page.locator("#invoice-detail-title")).to_have_text("FTR-2026-001")

        self.page.reload()
        row = self.row("invoices", "FTR-2026-001")
        expect(row).to_contain_text("Işık Ltd.")
        expect(row).to_contain_text("₺1.200,00")
        expect(row).to_contain_text("Ödenmedi")


class LineVatTests(BrowserTestCase):
    """KDV oranı kaleme aittir; formdaki toplam sunucunun hesabıyla kuruşu kuruşuna aynı olmalıdır."""

    def setUp(self):
        super().setUp()
        self.register()
        self.customer = self.add_customer("Işık Ltd.")
        self.form, self.detail = self.page.locator("#invoice-form"), self.page.locator("#invoice-detail-dialog")

    def open_new_invoice(self):
        self.open_page("invoices")
        self.page.get_by_role("button", name="Yeni fatura").click()
        self.form.get_by_label("Müşteri *").select_option(label="Işık Ltd.")

    def item(self, number):
        return self.form.get_by_role("group", name=f"{number}. kalem", exact=True)

    def fill_item(self, number, price, vat_rate=None):
        """``vat_rate`` verilmezse satırın kendi oranı kalır."""
        if number > 1:
            self.form.get_by_role("button", name="Kalem ekle").click()
        item = self.item(number)
        item.get_by_label("Açıklama").fill(f"Kalem {number}")
        item.get_by_label("Birim fiyat (TL)").fill(price)
        if vat_rate is not None:
            item.get_by_label("KDV oranı").select_option(str(vat_rate))

    def expect_rates(self, *rates):
        fields = self.form.get_by_label("KDV oranı")
        expect(fields).to_have_count(len(rates))
        for index, rate in enumerate(rates):
            expect(fields.nth(index)).to_have_value(str(rate))

    def expect_totals(self, *lines, box=None):
        """Toplam kutusundaki satırlar: (etiket, tutar), sırasıyla ve eksiksiz."""
        box = box or self.form.locator("#invoice-totals")
        expect(box.locator("div > span")).to_have_text([label for label, _ in lines])
        expect(box.locator("div > strong")).to_have_text([amount for _, amount in lines])

    def expect_detail(self, rates, *lines):
        expect(self.detail.locator("#invoice-detail-title")).to_have_text("FTR-2026-001")
        table = self.detail.locator(".invoice-detail-table-wrap")
        expect(table.get_by_role("columnheader", name="KDV", exact=True)).to_have_count(1)
        expect(table.locator("tbody td:nth-child(4)")).to_have_text([f"%{rate}" for rate in rates])
        total = lines[-1][1]
        self.expect_totals(*lines, ("Toplam tahsilat", "₺0,00"), ("Kalan bakiye", total),
                           box=self.detail.locator(".invoice-detail-totals"))

    def saved_invoice(self):
        summary = self.context.request.get("/api/invoices").json()[0]
        return self.context.request.get(f"/api/invoices/{summary['id']}").json()

    def test_form_total_equals_the_server_total_when_rounding_matters(self):
        # KDV oran grubu başına yuvarlanır: %10 için 15 kuruş -> 2, %1 için 50 kuruş -> 1; toplam 3 kuruş.
        # Satır satır yuvarlansaydı 4, yalnızca en sonda yuvarlansaydı 2 kuruş olurdu.
        self.open_new_invoice()
        for number, (price, rate) in enumerate((("0.05", 10), ("0.05", 10), ("0.50", 1), ("0.05", 10)), start=1):
            self.fill_item(number, price, rate)
        lines = (("Ara toplam", "₺0,65"), ("KDV (%1)", "₺0,01"), ("KDV (%10)", "₺0,02"), ("Genel toplam", "₺0,68"))
        self.expect_totals(*lines)
        self.form.get_by_role("button", name="Faturayı kaydet").click()
        self.expect_toast("FTR-2026-001 numaralı fatura oluşturuldu.")
        self.expect_detail((10, 10, 1, 10), *lines)
        saved = self.saved_invoice()
        self.assertEqual((saved["subtotal_cents"], saved["vat_cents"], saved["total_cents"]), (65, 3, 68))

    def test_mixed_rates_and_the_rate_of_a_new_line(self):
        self.open_new_invoice()
        self.expect_rates(0)
        self.fill_item(1, "100")
        self.expect_totals(("Ara toplam", "₺100,00"), ("Genel toplam", "₺100,00"))  # %0 için satır yok
        self.fill_item(2, "200", 20)
        self.fill_item(3, "300")
        self.expect_rates(0, 20, 20)
        self.expect_totals(("Ara toplam", "₺600,00"), ("KDV (%20)", "₺100,00"), ("Genel toplam", "₺700,00"))
        self.item(3).get_by_label("KDV oranı").select_option("10")
        self.fill_item(4, "0.01")
        self.expect_rates(0, 20, 10, 10)
        self.item(4).get_by_role("button").click()
        expect(self.item(3).get_by_label("Açıklama")).to_be_focused()
        lines = (("Ara toplam", "₺600,00"), ("KDV (%10)", "₺30,00"), ("KDV (%20)", "₺40,00"), ("Genel toplam", "₺670,00"))
        self.expect_totals(*lines)
        self.form.get_by_role("button", name="Faturayı kaydet").click()
        self.expect_detail((0, 20, 10), *lines)
        self.detail.get_by_role("button", name="Kapat").click()
        expect(self.row("invoices", "FTR-2026-001")).to_contain_text("₺670,00")

    def test_editing_keeps_the_saved_rates(self):
        self.add_invoice(self.customer, items=[
            {"description": f"Kalem {rate}", "quantity_milli": 1000, "unit_amount_cents": 10_000, "vat_rate": rate}
            for rate in (20, 0, 1, 10)])
        self.open_page("invoices")
        self.row_button(self.row("invoices", "FTR-2026-001"), "Detay").click()
        self.detail.get_by_role("button", name="Düzenle").click()
        self.expect_rates(20, 0, 1, 10)
        self.expect_totals(("Ara toplam", "₺400,00"), ("KDV (%1)", "₺1,00"), ("KDV (%10)", "₺10,00"),
                           ("KDV (%20)", "₺20,00"), ("Genel toplam", "₺431,00"))
        self.item(1).get_by_role("button").click()
        expect(self.item(1).get_by_label("Açıklama")).to_have_value("Kalem 0")
        lines = (("Ara toplam", "₺300,00"), ("KDV (%1)", "₺1,00"), ("KDV (%10)", "₺10,00"), ("Genel toplam", "₺311,00"))
        self.expect_totals(*lines)
        self.form.get_by_role("button", name="Değişiklikleri kaydet").click()
        self.expect_toast("Fatura güncellendi.")
        self.expect_detail((0, 1, 10), *lines)

    def test_decimal_quantity_and_unit(self):
        self.open_new_invoice()
        self.fill_item(1, "100")
        item = self.item(1)
        expect(item.get_by_role("combobox", name="Birim", exact=True)).to_have_value("adet")
        item.get_by_role("combobox", name="Birim", exact=True).select_option("saat")
        for text, amount in (("1,5", "₺150,00"), ("1.5", "₺150,00"), ("0,001", "₺0,10"), ("1,2345", "₺0,00"), ("x", "₺0,00")):
            with self.subTest(text):
                item.get_by_label("Miktar").fill(text)
                expect(item.locator(".invoice-item-sum strong")).to_have_text(amount)
        self.form.get_by_role("button", name="Faturayı kaydet").click()
        expect(self.form).to_be_visible()  # geçersiz miktar kaydedilmez
        item.get_by_label("Miktar").fill("1,5")
        self.fill_item(2, "3.33")  # 3,33 × 1,5 = 4,995 → 5,00
        self.item(2).get_by_label("Miktar").fill("1.500")
        lines = (("Ara toplam", "₺155,00"), ("Genel toplam", "₺155,00"))
        self.expect_totals(*lines)
        self.form.get_by_role("button", name="Faturayı kaydet").click()
        self.expect_toast("FTR-2026-001 numaralı fatura oluşturuldu.")
        self.expect_detail((0, 0), *lines)
        quantities = self.detail.locator(".invoice-detail-table-wrap tbody td:nth-child(2)")
        expect(quantities).to_have_text(["1,5 saat", "1,5 adet"])
        self.detail.get_by_role("button", name="Düzenle").click()
        expect(self.item(1).get_by_label("Miktar")).to_have_value("1,5")
        expect(self.item(1).get_by_role("combobox", name="Birim", exact=True)).to_have_value("saat")

    def test_largest_amounts_fit_every_width(self):
        self.add_invoice(self.customer, items=[
            {"description": "K" * 200, "quantity_milli": 99_000, "unit_amount_cents": 99_999_999_999, "vat_rate": 20},
            {"description": "Danışmanlık", "quantity_milli": 99_999_999, "unit": "paket", "unit_amount_cents": 900, "vat_rate": 10},
            {"description": "Eğitim", "quantity_milli": 1000, "unit_amount_cents": 1_000_000, "vat_rate": 1}])
        self.open_page("invoices")
        self.row_button(self.row("invoices", "FTR-2026-001"), "Detay").click()
        self.expect_fits("#invoice-detail-dialog")
        self.detail.get_by_role("button", name="Düzenle").click()
        self.expect_fits("#invoice-dialog")

    def expect_fits(self, dialog):
        """Pencere, içindeki tablo, satırlar ve toplamlar hiçbir genişlikte yana taşmamalı."""
        boxes = f"{dialog}, {dialog} :is(.table-wrap, .invoice-item-row, .invoice-item-row > *, .invoice-item-row select, " \
                ".invoice-totals, .invoice-totals > div, .invoice-detail-totals, .invoice-detail-totals > div)"
        for width in (1280, 768, 375, 320):
            self.page.set_viewport_size({"width": width, "height": 900})
            with self.subTest(dialog=dialog, width=width):
                overflowing = self.page.locator(boxes).evaluate_all(
                    "boxes => boxes.filter(box => box.scrollWidth > box.clientWidth).map(box => box.className || box.tagName)")
                self.assertEqual(overflowing, [])


class InvoiceFilterTests(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.isik, self.demir = self.add_customer("Işık Ltd."), self.add_customer("Demir A.Ş.")
        self.add_invoice(self.isik, "FTR-101")
        self.add_invoice(self.demir, "FTR-102", due_date="2026-04-10")
        self.add_invoice(self.isik, "FTR-203", due_date="2026-04-20")
        self.open_page("invoices")
        self.expect_invoices("FTR-203", "FTR-102", "FTR-101")
        self.search = self.invoice_filter("Fatura ara")
        self.empty = self.page.locator("#invoice-empty")

    def download_csv(self):
        """CSV'deki fatura numaraları, dosyadaki sırayla."""
        with self.page.expect_download() as download:
            self.page.locator("#invoices-csv-button").click()
        with open(download.value.path(), encoding="utf-8-sig", newline="") as file:
            return [row["Fatura No"] for row in csv.DictReader(file, delimiter=";")]

    def test_search_by_number_or_customer_name(self):
        self.search.press_sequentially("ftr-10")
        self.expect_invoices("FTR-102", "FTR-101")
        expect(self.search).to_be_focused()
        expect(self.page.locator("#invoice-filter-status")).to_have_text("2 fatura bulundu.")

        self.search.fill("IŞIK")
        self.expect_invoices("FTR-203", "FTR-101")

        self.search.fill("yok böyle bir fatura")
        self.expect_invoices()
        expect(self.empty).to_contain_text("Filtreye uygun fatura bulunamadı")
        expect(self.empty.get_by_role("button")).to_be_hidden()
        expect(self.page.locator("#invoice-filter-status")).to_have_text("Filtreye uygun fatura bulunamadı")

    def test_customer_filter_follows_customer_changes(self):
        customer = self.page.locator("#invoice-customer-filter")  # başka sayfadayken de okunur
        self.add_customer("Boş Ltd.")
        self.page.reload()
        customer.select_option(label="Işık Ltd.")
        self.expect_invoices("FTR-203", "FTR-101")
        self.search.fill("101")
        self.expect_invoices("FTR-101")
        self.search.fill("")
        customer.select_option(label="Boş Ltd.")
        self.expect_invoices()

        self.page.get_by_role("link", name="Müşteriler").click()
        self.row_button(self.row("customers", "Boş Ltd."), "Düzenle").click()
        self.page.locator("#customer-form").get_by_label("Ad soyad / Ünvan").fill("Yeni Ad Ltd.")
        self.page.get_by_role("button", name="Değişiklikleri kaydet").click()
        self.expect_toast("Müşteri güncellendi.")
        expect(customer.locator("option:checked")).to_have_text("Yeni Ad Ltd.")

        self.row_button(self.row("customers", "Yeni Ad Ltd."), "Sil").click()
        self.page.get_by_role("button", name="Evet, sil").click()
        self.expect_toast("Müşteri silindi.")
        self.page.get_by_role("link", name="Faturalar", exact=True).click()
        self.expect_invoices("FTR-203", "FTR-102", "FTR-101")
        expect(customer.locator("option")).to_have_text(["Tüm müşteriler", "Demir A.Ş.", "Işık Ltd."])
        expect(customer).to_have_value("")

    def test_clear_button_resets_every_filter(self):
        fields = {"Fatura ara": "FTR", "Vade başlangıcı": "2026-04-01", "Vade bitişi": "2026-04-30"}
        for label, value in fields.items():
            self.invoice_filter(label).fill(value)
        self.invoice_filter("Müşteri").select_option(label="Demir A.Ş.")
        self.invoice_filter("Durum").select_option("paid")
        self.expect_invoices()
        self.page.get_by_role("button", name="Filtreleri temizle").click()
        self.expect_invoices("FTR-203", "FTR-102", "FTR-101")
        for label in (*fields, "Müşteri", "Durum"):
            expect(self.invoice_filter(label)).to_have_value("")

    def test_new_invoice_outside_the_filter_is_not_listed(self):
        self.invoice_filter("Müşteri").select_option(label="Işık Ltd.")
        self.expect_invoices("FTR-203", "FTR-101")
        for number, customer in (("FTR-2026-004", "Demir A.Ş."), ("FTR-2026-005", "Işık Ltd.")):
            self.page.get_by_role("button", name="Yeni fatura").click()
            form = self.page.locator("#invoice-form")
            form.get_by_label("Müşteri *").select_option(label=customer)
            form.get_by_label("Açıklama").fill("Danışmanlık")
            form.get_by_label("Birim fiyat (TL)").fill("500")
            form.get_by_role("button", name="Faturayı kaydet").click()
            expect(self.page.locator("#invoice-detail-title")).to_have_text(number)
            self.page.locator("#invoice-detail-close").click()
        self.expect_invoices("FTR-2026-005", "FTR-203", "FTR-101")

    def test_due_date_range_includes_both_ends(self):
        self.invoice_filter("Vade başlangıcı").fill("2026-04-10")
        self.expect_invoices("FTR-203", "FTR-102")
        self.invoice_filter("Vade bitişi").fill("2026-04-10")
        self.expect_invoices("FTR-102")

    def test_csv_contains_the_listed_invoices(self):
        self.assertEqual(self.download_csv(), ["FTR-203", "FTR-102", "FTR-101"])
        self.invoice_filter("Müşteri").select_option(label="Işık Ltd.")
        self.expect_invoices("FTR-203", "FTR-101")
        self.assertEqual(self.download_csv(), ["FTR-203", "FTR-101"])
        self.search.fill("101")  # aramanın gecikmesi beklenmeden indirilir
        self.assertEqual(self.download_csv(), ["FTR-101"])
        self.expect_invoices("FTR-101")

    def test_list_and_csv_send_the_same_parameters(self):
        requests = []

        def answer(route):
            requests.append(urlsplit(route.request.url))
            route.fulfill(json=NO_INVOICES)

        self.page.route("**/api/invoices?*", answer)
        self.page.route("**/api/reports/invoices/export*", answer)
        self.invoice_filter("Müşteri").select_option(label="Işık Ltd.")
        self.invoice_filter("Durum").select_option("overdue")
        self.expect_invoices()
        self.search.fill(" A&B %1 ")
        self.invoice_filter("Vade başlangıcı").fill("2026-04-01")
        self.invoice_filter("Vade bitişi").fill("2026-04-30")
        self.page.locator("#invoices-csv-button").click()
        self.expect_toast("Faturalar CSV olarak indirildi.")
        latest = {request.path: parse_qs(request.query) for request in requests}
        expected = {"q": ["A&B %1"], "customer_id": [str(self.isik["id"])], "status": ["overdue"],
                    "due_from": ["2026-04-01"], "due_to": ["2026-04-30"]}
        self.assertEqual(latest, {"/api/invoices": {**expected, "limit": ["50"], "page": ["1"]},
                                  "/api/reports/invoices/export": expected})

    def test_typing_sends_one_request_and_a_late_answer_is_ignored(self):
        queries, held = [], []

        def handle(route):
            query = parse_qs(urlsplit(route.request.url).query)["q"][0]
            queries.append(query)
            if query == "101":
                held.append(route)
            else:
                route.continue_()

        self.page.route("**/api/invoices?*", handle)
        self.page.clock.pause_at(NOW + timedelta(hours=1))  # tuşlar arası süre bilgisayarın hızına bağlı olmasın
        self.search.press_sequentially("101")
        with self.page.expect_request("**/api/invoices?*"):
            self.page.clock.run_for(250)
        self.page.clock.resume()
        self.expect_invoices("FTR-203", "FTR-102", "FTR-101")  # yanıt beklenirken liste ekranda kalır
        self.search.fill("203")
        self.expect_invoices("FTR-203")
        held[0].fulfill(json=NO_INVOICES)
        self.page.wait_for_timeout(200)
        self.expect_invoices("FTR-203")
        self.assertEqual(queries, ["101", "203"])

    def test_empty_account_and_failed_request_messages(self):
        self.page.route("**/api/invoices*", lambda route: route.fulfill(json=NO_INVOICES))
        self.page.reload()
        expect(self.empty).to_contain_text("Henüz fatura yok")
        expect(self.empty.get_by_role("button", name="İlk faturayı oluştur")).to_be_visible()

        self.page.unroute("**/api/invoices*")
        self.page.route("**/api/invoices?*", lambda route: route.fulfill(status=400, json={"error": "Geçersiz tarih."}))
        self.expect_console_error("400")
        self.search.fill("101")
        expect(self.empty).to_contain_text("Geçersiz tarih.")
        expect(self.page.locator("#invoice-filter-status")).to_have_text("Faturalar yüklenemedi: Geçersiz tarih.")
        self.page.unroute("**/api/invoices?*")
        self.page.get_by_role("button", name="Filtreleri temizle").click()
        self.expect_invoices("FTR-203", "FTR-102", "FTR-101")


class PaymentTests(BrowserTestCase):
    def setUp(self):
        super().setUp()
        self.register()
        self.add_invoice(self.add_customer())  # 1.000 TL + %20 KDV
        self.detail = self.page.locator("#invoice-detail-dialog")

    def add_payment(self, amount):
        self.open_page("invoices")
        self.row_button(self.row("invoices", "FTR-2026-001"), "Tahsilat Ekle").click()
        form = self.page.locator("#invoice-payment-form")
        expect(form.get_by_label("Tahsilat tarihi")).to_have_value(TODAY)
        form.get_by_label("Tahsilat tutarı").fill(amount)
        form.get_by_role("button", name="Tahsilatı kaydet").click()
        self.expect_toast("Tahsilat kaydedildi ve mali hareketlere gelir olarak işlendi.")

    def test_payment_updates_the_status_and_adds_an_income_record(self):
        self.add_payment("450")
        expect(self.detail).to_contain_text("Kısmi ödendi")
        self.detail.get_by_role("button", name="Kapat").click()
        expect(self.row("invoices", "FTR-2026-001")).to_contain_text("₺750,00")

        self.open_page("transactions")
        income = self.row("transactions", "FTR-2026-001")
        expect(income).to_contain_text("+₺450,00")
        expect(self.row_button(income, "Sil")).to_have_count(0)  # yalnızca faturadan yönetilir

        self.add_payment("750")
        expect(self.detail.locator(".invoice-detail-meta")).to_contain_text("Ödendi")
        self.detail.get_by_role("button", name="Kapat").click()
        expect(self.row_button(self.row("invoices", "FTR-2026-001"), "Tahsilat Ekle")).to_have_count(0)

    def test_deleting_a_payment_removes_its_income_record(self):
        self.add_transaction("Kalacak")
        self.add_payment("1200")
        delete = self.detail.get_by_role("button", name="tahsilatı sil")
        self.click_and_confirm(delete, "tutarındaki tahsilat silinsin mi?")
        self.expect_toast("Tahsilat silindi; ilgili gelir kaydı da kaldırıldı.")
        expect(self.detail).to_contain_text("Bu faturaya henüz tahsilat girilmedi.")
        expect(self.detail.locator(".invoice-detail-meta")).to_contain_text("Ödenmedi")
        self.detail.get_by_role("button", name="Kapat").click()
        expect(self.row("invoices", "FTR-2026-001")).to_contain_text("Ödenmedi")

        self.open_page("transactions")
        self.page.reload()
        expect(self.row("transactions", "Kalacak")).to_have_count(1)  # liste sunucudan geldi
        expect(self.row("transactions", "FTR-2026-001")).to_have_count(0)

    def history(self):
        """Geçmiş tablosu: (tarih, işlem, tutar) satırları."""
        rows = self.detail.locator(".payment-history-wrap tbody tr")
        return [tuple(row.locator("td").all_inner_texts()[:3]) for row in rows.all()]

    def test_refund_is_an_expense_and_can_be_deleted(self):
        self.add_payment("1200")
        self.detail.get_by_role("button", name="İade et").click()
        form = self.page.locator("#invoice-refund-form")
        expect(form).to_contain_text("₺1.200,00")
        expect(form.get_by_label("İade tutarı")).to_have_value("1200.00")
        expect(form.get_by_label("İade tarihi")).to_have_value(TODAY)
        form.get_by_label("İade tutarı").fill("200.50")
        form.get_by_role("button", name="İadeyi kaydet").click()
        self.expect_toast("İade kaydedildi ve mali hareketlere gider olarak işlendi.")
        expect(self.detail.locator(".invoice-detail-meta")).to_contain_text("Ödendi · kısmi iade")
        expect(self.detail.locator(".invoice-detail-totals")).to_contain_text("Toplam iade")
        self.assertEqual(self.history(), [(TODAY_TEXT, "Tahsilat", "₺1.200,00"), (TODAY_TEXT, "İade", "-₺200,50")])
        self.detail.get_by_role("button", name="Kapat").click()

        self.open_page("transactions")
        expense = self.page.locator("#rows tr").filter(has_text="İadeler")
        expect(expense).to_contain_text("₺200,50")
        expect(self.row_button(expense, "Sil")).to_have_count(0)  # yalnızca faturadan yönetilir
        self.row_button(expense, "Faturayı aç").click()
        self.click_and_confirm(self.detail.get_by_role("button", name="iadeyi sil"), "tutarındaki iade silinsin mi?")
        self.expect_toast("İade silindi; ilgili gider kaydı da kaldırıldı.")
        expect(self.detail.locator(".invoice-detail-totals")).not_to_contain_text("Toplam iade")
        expect(expense).to_have_count(0)

    def test_paid_invoice_is_cancelled_after_the_amount_is_confirmed(self):
        self.add_payment("450")
        self.click_and_confirm(self.detail.get_by_role("button", name="İptal et"), "Tahsil edilen ₺450,00 müşteriye bugün iade")
        self.expect_toast("Fatura iptal edildi; 450,00 TL iade gider olarak işlendi.")
        expect(self.detail.locator(".invoice-detail-meta")).to_contain_text("İptal · iade edildi")
        history = self.history()
        self.assertEqual([row[1] for row in history], ["Tahsilat", "İade", "Fatura iptal edildi"])
        for name in ("İptal et", "İade et", "Tahsilat Ekle", "Düzenle"):
            expect(self.detail.get_by_role("button", name=name)).to_have_count(0)


class LateDetailTests(BrowserTestCase):
    """Ayrıntı penceresi yalnızca son açılan faturayı gösterir; geç gelen yanıt veya hata yazılmaz."""

    def setUp(self):
        super().setUp()
        self.register()
        customer = self.add_customer()
        self.first = self.add_invoice(customer, "FTR-A", cents=100_000)
        self.add_invoice(customer, "FTR-B", cents=200_000)
        self.detail = self.page.locator("#invoice-detail-dialog")
        self.held = []
        self.open_page("invoices")

    def hold_first(self):
        """FTR-A'nın ilk ayrıntı isteği bekler; sonrakiler sunucuya gider."""
        self.page.route(f"**/api/invoices/{self.first['id']}", self.held.append, times=1)

    def open_detail(self, number):
        self.row_button(self.row("invoices", number), "Detay").click()

    def close_detail(self):
        self.detail.get_by_role("button", name="Kapat").click()

    def expect_only(self, number, total):
        expect(self.detail.locator("#invoice-detail-title")).to_have_text(number)
        expect(self.detail.locator(".invoice-detail-totals")).to_have_count(1)
        expect(self.detail.locator(".invoice-detail-actions")).to_have_count(1)
        expect(self.detail.locator(".invoice-grand-total strong")).to_have_text(total)
        expect(self.detail.locator("#invoice-detail-body > .form-error")).to_have_count(0)

    def test_late_answer_is_not_added_to_another_invoice(self):
        self.hold_first()
        self.open_detail("FTR-A")
        expect(self.detail.locator("#invoice-detail-title")).to_have_text("Fatura yükleniyor…")
        self.close_detail()
        self.open_detail("FTR-B")
        self.expect_only("FTR-B", "₺2.400,00")
        self.held[0].continue_()
        self.page.wait_for_timeout(300)
        self.expect_only("FTR-B", "₺2.400,00")
        self.click_and_confirm(self.detail.get_by_role("button", name="Sil", exact=True), "FTR-B numaralı fatura")
        self.expect_invoices("FTR-A")

    def test_late_error_is_not_written_to_another_invoice(self):
        self.hold_first()
        self.open_detail("FTR-A")
        self.close_detail()
        self.open_detail("FTR-B")
        self.expect_only("FTR-B", "₺2.400,00")
        self.held[0].fulfill(status=500, json={"error": "Geç hata"})
        self.page.wait_for_timeout(300)
        self.expect_only("FTR-B", "₺2.400,00")

    def test_closing_the_window_cancels_the_request(self):
        for how in ("button", "escape"):
            with self.subTest(how):
                self.held.clear()
                self.hold_first()
                self.open_detail("FTR-A")
                expect(self.detail.locator("#invoice-detail-title")).to_have_text("Fatura yükleniyor…")
                with self.page.expect_event("requestfailed", timeout=3000) as failed:
                    if how == "button":
                        self.close_detail()
                    else:
                        self.page.keyboard.press("Escape")
                self.assertTrue(failed.value.url.endswith(f"/api/invoices/{self.first['id']}"))
                expect(self.detail).to_be_hidden()

    def test_closing_and_opening_at_once_keeps_the_new_request(self):
        """Tarayıcı ``close`` olayını sonradan yollar; olay yeni açılan faturanın isteğini iptal etmemeli."""
        self.open_detail("FTR-A")
        self.expect_only("FTR-A", "₺1.200,00")
        detail_button = self.row_button(self.row("invoices", "FTR-B"), "Detay").element_handle()
        self.page.evaluate("button => { document.getElementById('invoice-detail-close').click(); button.click(); }",
                           detail_button)
        self.expect_only("FTR-B", "₺2.400,00")

    def test_failed_detail_shows_only_the_error(self):
        self.page.route(f"**/api/invoices/{self.first['id']}", lambda route: route.fulfill(
            status=500, json={"error": "Sunucu hatası"}), times=1)
        self.expect_console_error("500")
        self.open_detail("FTR-A")
        expect(self.detail.locator("#invoice-detail-title")).to_have_text("Fatura ayrıntısı açılamadı")
        expect(self.detail.locator("#invoice-detail-body")).to_have_text("Sunucu hatası")
        self.close_detail()
        self.open_detail("FTR-A")
        self.expect_only("FTR-A", "₺1.200,00")

    def test_stale_answer_of_the_same_invoice_is_ignored_after_payment_and_refund(self):
        self.hold_first()
        self.open_detail("FTR-A")
        self.page.wait_for_timeout(200)
        stale = self.held[0].fetch()  # tahsilattan önceki hali
        self.close_detail()
        self.row_button(self.row("invoices", "FTR-A"), "Tahsilat Ekle").click()
        form = self.page.locator("#invoice-payment-form")
        form.get_by_label("Tahsilat tutarı").fill("450")
        form.get_by_role("button", name="Tahsilatı kaydet").click()
        self.expect_only("FTR-A", "₺1.200,00")
        self.held[0].fulfill(response=stale)
        self.page.wait_for_timeout(300)
        self.expect_only("FTR-A", "₺1.200,00")
        expect(self.detail.locator(".invoice-detail-meta")).to_contain_text("Kısmi ödendi")

        self.detail.get_by_role("button", name="İade et").click()
        form = self.page.locator("#invoice-refund-form")
        form.get_by_label("İade tutarı").fill("50")
        form.get_by_role("button", name="İadeyi kaydet").click()
        expect(self.detail.locator(".invoice-detail-totals")).to_contain_text("Toplam iade")
        self.expect_only("FTR-A", "₺1.200,00")
        expect(self.detail.locator(".payment-history-wrap tbody tr")).to_have_count(2)


if __name__ == "__main__":
    unittest.main()
