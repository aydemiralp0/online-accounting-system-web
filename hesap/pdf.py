"""PDF drawing for invoices and the monthly summary (ReportLab)."""

import io
import threading

from hesap.currency import fmt_rate
from hesap.config import FONT_DIR
from hesap.dates import date_text, today_local

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    HAVE_REPORTLAB = True
except ImportError:
    HAVE_REPORTLAB = False
    canvas = None


PDF_FONT = "DejaVuSans"
PDF_FONT_BOLD = "DejaVuSans-Bold"
_PDF_FONT_LOCK = threading.Lock()


def load_pdf_fonts():
    """Register the bundled fonts on first use, so a missing font only affects PDFs."""
    with _PDF_FONT_LOCK:
        for name in (PDF_FONT, PDF_FONT_BOLD):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / f"{name}.ttf")))


def pdf_text(value):
    """Single-line text: line breaks and repeated spaces become one space."""
    return " ".join(str(value or "").split())


def fit_text(value, font, size, max_width):
    """Shorten text with an ellipsis when it is wider than its column."""
    text = pdf_text(value)
    if pdfmetrics.stringWidth(text, font, size) <= max_width:
        return text
    while text and pdfmetrics.stringWidth(text + "…", font, size) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap_text(value, font, size, max_width):
    """Split text into lines that fit the column; words longer than a line are broken."""
    lines, line = [], ""
    for word in pdf_text(value).split(" "):
        joined = f"{line} {word}" if line else word
        if pdfmetrics.stringWidth(joined, font, size) <= max_width:
            line = joined
            continue
        if line:
            lines.append(line)
        line = ""
        for char in word:
            if line and pdfmetrics.stringWidth(line + char, font, size) > max_width:
                lines.append(line)
                line = ""
            line += char
    lines.append(line)
    return lines


def fit_size(text, font, size, max_width, smallest):
    """Largest font size (down to `smallest`) at which the text fits."""
    while size > smallest and pdfmetrics.stringWidth(text, font, size) > max_width:
        size -= 1
    return size


def draw_business_name(c, business_name, y, max_width):
    """Draw the heading, using a smaller font for long names."""
    name = pdf_text(business_name)
    size = fit_size(name, PDF_FONT_BOLD, 18, max_width, 9)
    c.setFont(PDF_FONT_BOLD, size)
    c.drawString(50, y, fit_text(name, PDF_FONT_BOLD, size, max_width))


def billing_lines(party, font, size, max_width):
    """Wrapped address, tax and contact lines of the seller or customer; empty fields are left out."""
    tax_number = party["tax_number"]
    values = [
        *party["address"].split("\n"),
        party["tax_office"] and f"Vergi Dairesi: {party['tax_office']}",
        tax_number and f"{'VKN' if len(tax_number) == 10 else 'T.C. Kimlik No'}: {tax_number}",
        party.get("email"),
        party.get("phone") and f"Tel: {party['phone']}",
    ]
    return [line for value in values if pdf_text(value) for line in wrap_text(value, font, size, max_width)]


def generate_invoice_pdf(invoice):
    """Render an invoice, given as the detail object of the API, as an A4 PDF."""
    if not HAVE_REPORTLAB:
        raise RuntimeError("PDF oluşturucu kütüphane (reportlab) yüklü değil.")
    buf = io.BytesIO()
    load_pdf_fonts()
    c = canvas.Canvas(buf, pagesize=A4, initialFontName=PDF_FONT)
    width, height = A4
    page = 1
    seller, customer, currency = invoice["seller"], invoice["customer"], invoice.get("currency", "TRY")
    # Sol sütun 50–320, sağdaki fatura no ve tarihler 340–545 arasındadır.
    left_width, right_width = 270, 205
    # Sayı sütunlarının sağ kenarları; aralıklar en büyük miktar ve tutara göredir. Açıklama 60–240 arasındadır.
    quantity_x, unit_x, vat_x = 322, 408, 437

    def footer():
        c.setFont(PDF_FONT, 8)
        c.setFillColor(colors.HexColor("#777777"))
        c.drawString(50, 40, "Hesap Ön Muhasebe Sistemi tarafından otomatik oluşturulmuştur.")
        c.drawRightString(width - 50, 40, f"Sayfa {page}")

    def new_page():
        nonlocal page
        footer()
        c.showPage()
        page += 1
        c.setFont(PDF_FONT, 8)
        c.setFillColor(colors.HexColor("#777777"))
        number_text = fit_text(f"- Fatura No: {invoice['invoice_number']}", PDF_FONT, 8, 460)
        name_width = width - 105 - pdfmetrics.stringWidth(number_text, PDF_FONT, 8)
        c.drawString(50, height - 40, f"{fit_text(seller['name'], PDF_FONT, 8, name_width)} {number_text}")
        return height - 70

    def left_lines(y, lines, font, size, leading):
        """Draw lines in the left column, on a new page when the footer is reached."""
        for line in lines:
            if y < 60:
                y = new_page()
            c.setFont(font, size)
            c.setFillColor(colors.black)
            c.drawString(50, y, line)
            y -= leading
        return y

    def table_header(y):
        c.setFillColor(colors.HexColor("#f4f7f5"))
        c.rect(50, y - 5, width - 100, 20, fill=True, stroke=False)
        c.setFillColor(colors.HexColor("#1b3b2b"))
        c.setFont(PDF_FONT_BOLD, 8)
        c.drawString(60, y, "AÇIKLAMA")
        c.drawRightString(quantity_x, y, "MİKTAR")
        c.drawRightString(unit_x, y, "BİRİM FİYAT")
        c.drawRightString(vat_x, y, "KDV")
        c.drawRightString(width - 60, y, "TUTAR")
        c.setFont(PDF_FONT, 8)
        c.setFillColor(colors.black)
        return y - 20

    # Header: the seller on the left, the invoice number on the right
    name = pdf_text(seller["name"])
    name_size = fit_size(name, PDF_FONT_BOLD, 18, width - 200, 12)
    if pdfmetrics.stringWidth(name, PDF_FONT_BOLD, name_size) <= width - 200:
        name_lines = [name]
    else:
        name_lines = wrap_text(name, PDF_FONT_BOLD, name_size, left_width)
    details = billing_lines(seller, PDF_FONT, 9, left_width) or ["Hesap — Ön Muhasebe ve Fatura Sistemi"]
    y = left_lines(height - 60, name_lines, PDF_FONT_BOLD, name_size, 15)
    seller_y = left_lines(y, details, PDF_FONT, 9, 12) + 12  # son satırın yeri

    c.setFont(PDF_FONT_BOLD, 16)
    c.drawRightString(width - 50, height - 60, "FATURA")
    number = pdf_text(f"No: {invoice['invoice_number']}")
    number_size = fit_size(number, PDF_FONT, 10, right_width, 8)
    c.setFont(PDF_FONT, number_size)
    number_y = height - 75
    for index, line in enumerate(wrap_text(number, PDF_FONT, number_size, right_width)):
        number_y = height - 75 - 11 * index
        c.drawRightString(width - 50, number_y, line)

    # Line separator
    top = min(seller_y, number_y) - 10
    c.setLineWidth(1)
    c.setStrokeColor(colors.HexColor("#24745b"))
    c.line(50, top, width - 50, top)

    # Info Grid: Customer & Invoice Details
    if top - 55 < 60:
        top = new_page() + 25
    c.setFillColor(colors.black)
    c.setFont(PDF_FONT_BOLD, 10)
    c.drawRightString(width - 160, top - 25, "Düzenleme Tarihi:")
    c.drawRightString(width - 160, top - 40, "Vade Tarihi:")
    c.drawRightString(width - 160, top - 55, "Durum:")

    c.setFont(PDF_FONT, 10)
    c.drawString(width - 150, top - 25, invoice["issue_date"])
    c.drawString(width - 150, top - 40, invoice["due_date"])

    status_tr = {
        "unpaid": "ÖDENMEDİ",
        "partially_paid": "KISMİ ÖDENDİ",
        "paid": "ÖDENDİ",
        "cancelled": "İPTAL EDİLDİ"
    }.get(invoice["status"], invoice["status"].upper())
    c.drawString(width - 150, top - 55, status_tr)

    first_page = page
    y = left_lines(top - 25, ["MÜŞTERİ:"], PDF_FONT_BOLD, 10, 15)
    customer_lines = wrap_text(customer["name"], PDF_FONT, 10, left_width)
    customer_lines += billing_lines(customer, PDF_FONT, 10, left_width)
    y = left_lines(y, customer_lines, PDF_FONT, 10, 15) - 25
    if page == first_page:
        y = min(top - 95, y)

    # Table: long descriptions wrap, the header repeats on every page
    items = [(it, wrap_text(it["description"], PDF_FONT, 8, 180)) for it in invoice["items"]]
    if items and y - 27 - 11 * len(items[0][1]) < 55:  # başlık, ilk satırından ayrı sayfada kalmasın
        y = new_page()
    y = table_header(y)
    for it, lines in items:
        row_height = 7 + 11 * len(lines)
        if y - row_height < 55:
            y = table_header(new_page())
        for index, line in enumerate(lines):
            c.drawString(60, y - 11 * index, line)
        c.drawRightString(quantity_x, y, f"{fmt_quantity(it['quantity_milli'])} {it['unit']}")
        c.drawRightString(unit_x, y, fmt_money(it["unit_amount_cents"], currency))
        c.drawRightString(vat_x, y, f"%{it['vat_rate']}")
        c.drawRightString(width - 60, y, fmt_money(it["total_cents"], currency))
        y -= row_height

    # Totals Section: kept together, moved to a new page when it does not fit
    totals = []
    vat_groups = [group for group in invoice["vat_breakdown"] if group["vat_rate"]]
    if vat_groups:
        totals.append(("ARA TOPLAM:", invoice["subtotal_cents"]))
        totals += [(f"KDV (%{group['vat_rate']}):", group["vat_cents"]) for group in vat_groups]
    totals.append(("GENEL TOPLAM:", invoice["total_cents"]))
    totals.append(("TAHSİL EDİLEN:", invoice["paid_cents"]))
    if invoice.get("refunded_cents"):
        totals.append(("İADE EDİLEN:", invoice["refunded_cents"]))
    totals.append(("KALAN BAKİYE:", invoice["remaining_cents"]))
    totals = [(label, fmt_money(cents, currency)) for label, cents in totals]
    if currency != "TRY":
        place = next(index for index, (label, _) in enumerate(totals) if label == "GENEL TOPLAM:") + 1
        rate = f"1 {currency} = {fmt_rate(invoice['exchange_rate_e4'])} TL"
        totals.insert(place, (f"TL KARŞILIĞI ({rate}):", fmt_tl(invoice["total_try_cents"])))

    if y - 15 * len(totals) < 55:
        y = new_page()
    c.setStrokeColor(colors.HexColor("#dddddd"))
    c.line(50, y + 8, width - 50, y + 8)
    y -= 15

    widest = max(pdfmetrics.stringWidth(amount, PDF_FONT_BOLD, 11) for _, amount in totals)
    label_x = min(440, width - 60 - widest - 12)
    c.setFillColor(colors.black)
    for index, (label, amount) in enumerate(totals):
        is_last = index == len(totals) - 1
        c.setFont(PDF_FONT_BOLD, 11 if is_last else 10)
        if is_last:
            c.setFillColor(colors.HexColor("#b34e42" if invoice["remaining_cents"] > 0 else "#24745b"))
        c.drawRightString(label_x, y, label)
        c.drawRightString(width - 60, y, amount)
        y -= 15

    footer()
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


def fmt_quantity(milli):
    """Format a quantity in thousandths, e.g. 1,5 (without digit groups: 1.500 could be read as 1,5)."""
    return f"{milli // 1000},{milli % 1000:03}".rstrip("0").rstrip(",")


def fmt_money(cents, currency="TRY"):
    """Format an amount as Turkish-style currency text, e.g. 1.234,50 TL or 1.234,50 USD."""
    whole, fractional = divmod(abs(cents), 100)
    value = f"{whole:,}".replace(",", ".") + f",{fractional:02d}"
    return f"{'-' if cents < 0 else ''}{value} {'TL' if currency == 'TRY' else currency}"


def fmt_tl(cents):
    return fmt_money(cents)


def generate_summary_pdf(business_name, report, month=None):
    """Render what ``load_report`` returned (cards, chart, tables, lists) as an A4 PDF.

    ``month`` (YYYY-MM) is given for the report of one whole month: the chart then
    shows that year and the month is printed in bold.
    """
    if not HAVE_REPORTLAB:
        raise RuntimeError("PDF oluşturucu kütüphane (reportlab) yüklü değil.")
    cards, title = report["cards"], report["period"]["title"]
    monthly_series, categories_breakdown = report["charts"]["monthly_series"], report["charts"]["categories_breakdown"]
    recent_transactions, pending_invoices = report["lists"]["recent_transactions"], report["lists"]["pending_invoices"]
    several_years = monthly_series[0]["year"] != monthly_series[-1]["year"]
    series_title = month[:4] if month else title

    buf = io.BytesIO()
    load_pdf_fonts()
    c = canvas.Canvas(buf, pagesize=A4, initialFontName=PDF_FONT)
    width, height = A4
    state = {"page": 1}
    green, dark, soft = colors.HexColor("#24745b"), colors.HexColor("#1b3b2b"), colors.HexColor("#f4f7f5")
    income_color, expense_color = colors.HexColor("#24745b"), colors.HexColor("#c0574b")

    def footer():
        c.setFont(PDF_FONT, 8)
        c.setFillColor(colors.HexColor("#777777"))
        c.drawString(50, 40, "Hesap Ön Muhasebe Sistemi tarafından otomatik oluşturulmuştur.")
        c.drawRightString(width - 50, 40, f"Sayfa {state['page']}")

    def ensure_space(y, needed):
        """Start a new page when fewer than `needed` points remain above the footer."""
        if y - needed >= 65:
            return y
        footer()
        c.showPage()
        state["page"] += 1
        c.setFont(PDF_FONT, 8)
        c.setFillColor(colors.HexColor("#777777"))
        c.drawString(50, height - 40, fit_text(f"{business_name} - Mali Durum Özet Raporu - {title}", PDF_FONT, 8, width - 100))
        return height - 70

    def section_title(y, text):
        c.setFont(PDF_FONT_BOLD, 11)
        c.setFillColor(dark)
        c.drawString(50, y, text)
        return y - 20

    def table_header(y, columns):
        c.setFillColor(soft)
        c.rect(50, y - 5, width - 100, 18, fill=True, stroke=False)
        c.setFillColor(dark)
        c.setFont(PDF_FONT_BOLD, 8.5)
        for x, label, align in columns:
            (c.drawRightString if align == "r" else c.drawString)(x, y, label)
        c.setFillColor(colors.black)
        return y - 18

    # ---- Header ----
    c.setFillColor(colors.black)
    draw_business_name(c, business_name, height - 60, width - 240)
    c.setFont(PDF_FONT, 9)
    c.drawString(50, height - 75, "Mali Durum Özet Raporu")
    c.setFont(PDF_FONT_BOLD, 14)
    c.drawRightString(width - 50, height - 60, title)
    c.setFont(PDF_FONT, 8)
    c.drawRightString(width - 50, height - 75, f"Oluşturulma: {today_local().strftime('%d.%m.%Y')}")
    c.setLineWidth(1)
    c.setStrokeColor(green)
    c.line(50, height - 85, width - 50, height - 85)

    # ---- Key figures ----
    y = section_title(height - 115, "DÖNEM MALİ GÖSTERGELERİ")
    metrics = [
        ("Toplam Tahsil Edilen Gelir", fmt_tl(cards["income_cents"])),
        ("Toplam Ödenen Gider", fmt_tl(cards["expense_cents"])),
        ("Dönem Farkı (Net Kâr/Zarar)", fmt_tl(cards["net_cents"])),
        ("Bekleyen Toplam Alacaklar (Faturalar)", fmt_tl(cards["pending_receivables_cents"])),
    ]
    if cards.get("overdue_receivables_cents"):
        metrics.append(("  Bunun vadesi geçmiş kısmı", fmt_tl(cards["overdue_receivables_cents"])))
    for label, val in metrics:
        c.setFont(PDF_FONT, 9)
        c.setFillColor(colors.black)
        c.drawString(60, y, label)
        c.setFont(PDF_FONT_BOLD, 9)
        c.drawRightString(width - 60, y, val)
        y -= 16

    # ---- 12-month bar chart ----
    y = ensure_space(y - 14, 190)
    y = section_title(y, f"AYLIK GELİR / GİDER ({series_title})")
    if any(m["income_cents"] or m["expense_cents"] for m in monthly_series):
        chart_h, base_y = 105, y - 118
        max_val = max(max(m["income_cents"], m["expense_cents"]) for m in monthly_series) or 1
        max_label = fmt_tl(max_val).replace(" TL", "")
        left = max(75, 55 + pdfmetrics.stringWidth(max_label, PDF_FONT, 7))
        chart_w = width - 45 - left
        c.setStrokeColor(colors.HexColor("#cccccc"))
        c.setLineWidth(0.5)
        c.line(left, base_y, left + chart_w, base_y)
        c.setFont(PDF_FONT, 7)
        c.setFillColor(colors.HexColor("#777777"))
        c.drawRightString(left - 5, base_y + chart_h - 3, max_label)
        c.drawRightString(left - 5, base_y - 3, "0")
        group = chart_w / len(monthly_series)
        bar_w = min(12, group * 0.32)
        for i, m in enumerate(monthly_series):
            cx = left + group * (i + 0.5)
            for offset, key, col in ((-bar_w - 1, "income_cents", income_color), (1, "expense_cents", expense_color)):
                h = m[key] / max_val * chart_h
                if m[key] > 0:
                    c.setFillColor(col)
                    c.rect(cx + offset, base_y, bar_w, max(h, 0.8), fill=True, stroke=False)
            c.setFillColor(colors.HexColor("#555555"))
            c.drawCentredString(cx, base_y - 11, m["month_name"][:3])
            if several_years and (i == 0 or m["month"] == "01"):
                c.drawCentredString(cx, base_y - 20, str(m["year"]))
        c.setFillColor(income_color)
        c.rect(width - 150, y + 2, 8, 8, fill=True, stroke=False)
        c.setFillColor(expense_color)
        c.rect(width - 95, y + 2, 8, 8, fill=True, stroke=False)
        c.setFillColor(colors.black)
        c.setFont(PDF_FONT, 8)
        c.drawString(width - 139, y + 3, "Gelir")
        c.drawString(width - 84, y + 3, "Gider")
        y = base_y - (44 if several_years else 36)
    else:
        c.setFont(PDF_FONT, 9)
        c.setFillColor(colors.black)
        c.drawString(60, y, f"{series_title} döneminde kayıtlı gelir veya gider bulunmamaktadır.")
        y -= 24

    # ---- Monthly table ----
    y = ensure_space(y, 18 + 14 * (len(monthly_series) + 1))
    y = section_title(y, f"AYLIK ÖZET TABLOSU ({series_title})")
    y = table_header(y, [(60, "AY", "l"), (260, "GELİR", "r"), (370, "GİDER", "r"), (width - 60, "NET", "r")])
    c.setFont(PDF_FONT, 8.5)
    for m in monthly_series:
        selected = f"{m['year']}-{m['month']}" == month
        c.setFont(PDF_FONT_BOLD if selected else PDF_FONT, 8.5)
        c.setFillColor(colors.black)
        c.drawString(60, y, m["month_name"] if month else f"{m['month_name']} {m['year']}")
        c.drawRightString(260, y, fmt_tl(m["income_cents"]))
        c.drawRightString(370, y, fmt_tl(m["expense_cents"]))
        c.setFillColor(expense_color if m["net_cents"] < 0 else colors.black)
        c.drawRightString(width - 60, y, fmt_tl(m["net_cents"]))
        y -= 14
    y -= 10

    # ---- Expense breakdown ----
    y = ensure_space(y, 60 + 14 * min(max(len(categories_breakdown), 1), 10))  # uzun liste sayfaya bölünür
    y = section_title(y, f"GİDERLERİN KATEGORİ DAĞILIMI ({title})")
    y = table_header(y, [(60, "KATEGORİ", "l"), (380, "TUTAR", "r"), (width - 60, "ORAN", "r")])
    c.setFont(PDF_FONT, 8.5)
    if not categories_breakdown:
        c.drawString(60, y, "Bu dönemde kayıtlı gider bulunmamaktadır.")
        y -= 14
    else:
        for cat in categories_breakdown:
            y = ensure_space(y, 14)
            c.setFont(PDF_FONT, 8.5)
            c.setFillColor(colors.black)
            c.drawString(60, y, fit_text(cat["category"], PDF_FONT, 8.5, 230))
            c.drawRightString(380, y, fmt_tl(cat["cents"]))
            c.drawRightString(width - 60, y, f"%{cat['percentage']:.1f}")
            y -= 14
    y -= 10

    # ---- Recent transactions ----
    y = ensure_space(y, 60 + 14 * max(len(recent_transactions), 1))
    y = section_title(y, f"SON İŞLEMLER ({title})")
    y = table_header(y, [(60, "TARİH", "l"), (125, "AÇIKLAMA", "l"), (355, "KATEGORİ", "l"), (width - 60, "TUTAR", "r")])
    c.setFont(PDF_FONT, 8.5)
    if not recent_transactions:
        c.drawString(60, y, "Bu dönemde işlem kaydı bulunmamaktadır.")
        y -= 14
    else:
        for tx in recent_transactions:
            c.setFillColor(colors.black)
            c.drawString(60, y, date_text(tx["date"]))
            c.drawString(125, y, fit_text(tx["description"], PDF_FONT, 8.5, 222))
            c.drawString(355, y, fit_text(tx["category"], PDF_FONT, 8.5, 85))
            sign = "+" if tx["type"] == "income" else "-"
            c.setFillColor(income_color if tx["type"] == "income" else expense_color)
            c.drawRightString(width - 60, y, f"{sign}{fmt_tl(tx['cents'])}")
            y -= 14
    y -= 10

    # ---- Pending invoices ----
    y = ensure_space(y, 60 + 14 * max(len(pending_invoices), 1))
    y = section_title(y, "TAHSİLAT BEKLEYEN FATURALAR")
    y = table_header(y, [(60, "MÜŞTERİ", "l"), (230, "FATURA NO", "l"), (330, "VADE", "l"), (width - 60, "KALAN", "r")])
    c.setFont(PDF_FONT, 8.5)
    if not pending_invoices:
        c.setFillColor(colors.black)
        c.drawString(60, y, "Tahsilat bekleyen fatura bulunmamaktadır.")
        y -= 14
    else:
        for inv in pending_invoices:
            c.setFillColor(colors.black)
            c.drawString(60, y, fit_text(inv["customer_name"], PDF_FONT, 8.5, 160))
            c.drawString(230, y, fit_text(inv["invoice_number"], PDF_FONT, 8.5, 95))
            due_text = date_text(inv["due_date"]) + (" (GECİKMİŞ)" if inv["is_overdue"] else "")
            c.setFillColor(expense_color if inv["is_overdue"] else colors.black)
            c.drawString(330, y, due_text)
            c.setFillColor(colors.black)
            c.drawRightString(width - 60, y, fmt_money(inv["remaining_cents"], inv["currency"]))
            y -= 14

    footer()
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()
