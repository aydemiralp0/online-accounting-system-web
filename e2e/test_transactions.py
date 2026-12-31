"""Gelir-gider kaydı ekleme, düzenleme ve silme akışları."""

import unittest

from browser_case import OTHER_INCOME_CATEGORY, TODAY, TODAY_TEXT, BrowserTestCase, expect


class TransactionTests(BrowserTestCase):
    def test_add_transaction(self):
        self.register()
        self.open_page("transactions")
        self.page.get_by_role("button", name="Yeni işlem").click()
        expect(self.page.get_by_label("İşlem tarihi")).to_have_value(TODAY)
        self.fill_transaction("Web tasarım", "1250.50")
        self.expect_toast("İşlem kaydedildi.")

        self.page.reload()  # kayıt yalnızca ekranda değil, sunucuda da olmalı
        row = self.row("transactions", "Web tasarım")
        expect(row).to_contain_text(TODAY_TEXT)
        expect(row).to_contain_text("+₺1.250,50")

    def test_edit_transaction(self):
        self.register()
        self.add_transaction("Web tasarım")
        self.open_page("transactions")
        self.row_button(self.row("transactions", "Web tasarım"), "Düzenle").click()
        self.fill_transaction("Logo tasarımı", "900", OTHER_INCOME_CATEGORY)
        self.expect_toast("İşlem güncellendi.")

        self.page.reload()
        row = self.row("transactions", "Logo tasarımı")
        expect(row).to_contain_text(OTHER_INCOME_CATEGORY)
        expect(row).to_contain_text("+₺900,00")
        expect(self.row("transactions", "Web tasarım")).to_have_count(0)

    def test_delete_transaction(self):
        self.register()
        self.add_transaction("Silinecek")
        self.add_transaction("Kalacak")
        self.open_page("transactions")
        delete = self.row_button(self.row("transactions", "Silinecek"), "Sil")
        self.click_and_confirm(delete, "“Silinecek” kaydı silinsin mi?")
        self.expect_toast("İşlem silindi.")

        self.page.reload()
        expect(self.row("transactions", "Kalacak")).to_have_count(1)
        expect(self.row("transactions", "Silinecek")).to_have_count(0)


class TransactionSaveTests(BrowserTestCase):
    """Kayıt sürerken form ikinci kez gönderilemez; sonuç yalnızca kaydı başlatan pencereyi etkiler."""

    def setUp(self):
        super().setUp()
        self.register()
        self.held = []
        self.form = self.page.locator("#transaction-form")
        self.save = self.form.locator("button[type=submit]")

    def hold_saves(self):
        """Kaydetme istekleri ``held`` listesinde bekler; okuma istekleri sürer."""
        self.page.route("**/api/transactions**", lambda route: route.continue_()
                        if route.request.method == "GET" else self.held.append(route))

    def open_new(self):
        self.open_page("transactions")
        self.page.get_by_role("button", name="Yeni işlem").click()

    def open_edit(self, description):
        self.row_button(self.row("transactions", description), "Düzenle").click()
        expect(self.form.get_by_label("Açıklama")).to_have_value(description)

    def fill(self, description, amount="900"):
        self.form.get_by_label("Tutar (TL)").fill(amount)
        self.form.get_by_label("Açıklama").fill(description)

    def submit_twice(self, how):
        if how == "click":
            self.save.dblclick()
        else:
            field = self.form.get_by_label("Açıklama")
            field.press("Enter")
            field.press("Enter")

    def expect_one_request(self, method):
        self.page.wait_for_timeout(200)  # ikinci istek gidecekse gitmiş olsun
        self.assertEqual([route.request.method for route in self.held], [method])
        expect(self.save).to_be_disabled()
        expect(self.save).to_have_text("Kaydediliyor…")
        self.held.pop().continue_()

    def expect_ready(self):
        expect(self.save).to_be_enabled()
        expect(self.save).to_have_text("İşlemi kaydet")

    def test_submitting_twice_adds_one_record(self):
        self.hold_saves()
        for how in ("click", "enter"):
            with self.subTest(how):
                self.held.clear()
                self.open_new()
                self.expect_ready()
                self.fill(f"Yeni {how}")
                self.submit_twice(how)
                self.expect_one_request("POST")
                self.expect_toast("İşlem kaydedildi.")
                self.page.reload()
                expect(self.row("transactions", f"Yeni {how}")).to_have_count(1)

    def test_submitting_twice_sends_one_update(self):
        self.add_transaction("Web tasarım")
        self.hold_saves()
        name = "Web tasarım"
        for how in ("click", "enter"):
            with self.subTest(how):
                self.held.clear()
                self.open_page("transactions")
                self.open_edit(name)
                name = f"Düzeltilen {how}"
                self.fill(name)
                self.submit_twice(how)
                self.expect_one_request("PUT")
                self.expect_toast("İşlem güncellendi.")
                self.page.reload()
                expect(self.page.locator("#rows tr")).to_have_count(1)
                expect(self.row("transactions", name)).to_have_count(1)

    def test_failed_save_can_be_sent_again(self):
        self.add_transaction("Web tasarım")
        self.hold_saves()
        for action, name in (("add", "Yeni"), ("edit", "Düzeltilen")):
            with self.subTest(action):
                self.held.clear()
                if action == "add":
                    self.open_new()
                else:
                    self.open_edit("Web tasarım")
                self.fill(name)
                self.save.click()
                expect(self.save).to_have_text("Kaydediliyor…")
                self.expect_console_error("400")
                self.held.pop().fulfill(status=400, json={"error": "Kayıt reddedildi."})
                expect(self.form.get_by_role("alert")).to_have_text("Kayıt reddedildi.")
                self.expect_ready()
                expect(self.form.get_by_label("Açıklama")).to_have_value(name)
                self.save.click()
                expect(self.form.get_by_role("alert")).to_have_text("")
                self.expect_one_request("POST" if action == "add" else "PUT")
                expect(self.form).to_be_hidden()
                expect(self.row("transactions", name)).to_have_count(1)

    def test_late_result_does_not_touch_the_next_form(self):
        self.add_transaction("Ali")
        self.add_transaction("Veli")
        self.hold_saves()
        self.open_page("transactions")
        for outcome in ("success", "error"):
            with self.subTest(outcome):
                self.held.clear()
                self.open_edit("Ali")
                self.fill("Ali", "700")
                self.save.click()
                expect(self.save).to_be_disabled()
                self.page.keyboard.press("Escape")
                self.open_edit("Veli")
                self.expect_ready()
                self.fill("Veli yeni")
                self.save.click()
                expect(self.save).to_be_disabled()
                self.page.wait_for_timeout(200)
                first, second = self.held
                if outcome == "success":
                    first.continue_()
                    self.expect_toast("İşlem güncellendi.")
                else:
                    self.expect_console_error("400")
                    first.fulfill(status=400, json={"error": "Kayıt reddedildi."})
                    self.expect_toast("İşlem kaydedilemedi: Kayıt reddedildi.")
                expect(self.form).to_be_visible()
                expect(self.form.get_by_label("Açıklama")).to_have_value("Veli yeni")
                expect(self.form.locator("#form-error")).to_have_text("")
                expect(self.save).to_be_disabled()  # ikinci kayıt hâlâ sürüyor
                second.fulfill(json={})
                expect(self.form).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
