"""CSV files with transactions or customers: a preview, then an all-or-nothing import."""

import csv
from datetime import date
import io
import re

from flask import Blueprint, jsonify, request, session

from hesap.currency import BASE_CURRENCY, validate_currency
from hesap.customers import insert_customer, validate_customer
from hesap.db import db, lock_for_write, search_key
from hesap.reports import csv_text
from hesap.security import login_required
from hesap.transactions import insert_transaction, validate


bp = Blueprint("imports", __name__)

MAX_ROWS = 5000
MAX_CSV_LENGTH = 5_000_000

# alan: kabul edilen başlıklar; ilki iletilerde ve dışa aktarılan dosyada kullanılan addır.
TRANSACTION_HEADERS = {
    "date": ("Tarih", "İşlem Tarihi"),
    "type": ("İşlem Türü", "Tür"),
    "category": ("Kategori",),
    "description": ("Açıklama",),
    "amount": ("Tutar (TL)", "Tutar"),
    "currency": ("Para Birimi", "Döviz Cinsi"),
    "rate": ("Kur", "Döviz Kuru"),
    "foreign": ("Tutar (Döviz)", "Döviz Tutarı"),
}
REQUIRED_TRANSACTION_FIELDS = ("date", "type", "category", "description", "amount")
CUSTOMER_HEADERS = {
    "name": ("Ad Soyad / Ünvan", "Ad Soyad", "Ad", "Ünvan", "Unvan", "Müşteri", "Müşteri Adı"),
    "email": ("E-posta", "Eposta", "E-mail", "Email"),
    "phone": ("Telefon", "Tel"),
    "address": ("Adres",),
    "tax_office": ("Vergi Dairesi",),
    "tax_number": ("Vergi No", "Vergi Numarası", "Vergi / T.C. Kimlik No", "VKN", "TCKN", "VKN/TCKN"),
}
TYPES = {"gelir": "income", "gider": "expense"}


def header_key(text):
    return re.sub(r"[\W_]+", " ", search_key(text)).strip()


def cell_text(text):
    """Undo the quote that the CSV export puts before text Excel would run as a formula."""
    text = text.strip()
    return text[1:] if text.startswith("'") and csv_text(text[1:]) == text else text


def read_header(cells, headers, required):
    """Return {field: column index}; unknown columns are ignored."""
    fields = {header_key(name): field for field, names in headers.items() for name in names}
    columns = {}
    for index, cell in enumerate(cells):
        field = fields.get(header_key(cell))
        if field in columns:
            raise ValueError(f"“{headers[field][0]}” sütunu dosyada iki kez var.")
        if field:
            columns[field] = index
    missing = [headers[field][0] for field in required if field not in columns]
    if missing:
        raise ValueError(f"İlk satırda şu sütun başlıkları bulunamadı: {', '.join(missing)}.")
    return columns


def read_rows(text, headers, required):
    """Return [(line number, {field: text}, has extra cells)]; raise ValueError when the file is unusable."""
    if not isinstance(text, str):
        raise ValueError("CSV metni eksik.")
    if len(text) > MAX_CSV_LENGTH:
        raise ValueError("Dosya çok büyük; daha küçük dosyalara bölün.")
    text = text.removeprefix("\ufeff")
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(";\t,", key=first_line.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    columns, width, rows, next_line = None, 0, [], 1
    try:
        for cells in reader:
            line, next_line = next_line, reader.line_num + 1
            if not any(cell.strip() for cell in cells):
                continue
            if columns is None:
                columns, width = read_header(cells, headers, required), len(cells)
                continue
            if len(rows) == MAX_ROWS:
                raise ValueError("Bir dosyada en fazla 5.000 kayıt olabilir.")
            values = {field: cell_text(cells[index]) if index < len(cells) else "" for field, index in columns.items()}
            rows.append((line, values, any(cell.strip() for cell in cells[width:])))
    except csv.Error:
        raise ValueError(f"CSV dosyası okunamadı (satır {reader.line_num}). Tırnak işaretlerini denetleyin.") from None
    if columns is None:
        raise ValueError("Dosya boş.")
    if not rows:
        raise ValueError("Dosyada başlık satırından başka kayıt yok.")
    return rows


def preview_rows(text, headers, required, as_record, duplicate_keys, known):
    """Check every row; ``known`` holds the duplicate keys of the stored records.

    A row that shares a key with a stored record or an earlier row is only
    marked: two equal payments on one day can both be real.
    """
    result, seen = [], set(known)
    for line, values, has_extra in read_rows(text, headers, required):
        record, error = None, None
        try:
            if has_extra:
                raise ValueError("Satırda başlıktan fazla sütun var; ayırıcı içeren metni tırnak içine alın.")
            record = as_record(values)
        except ValueError as problem:
            error = str(problem)
        keys = duplicate_keys(record) if record else set()
        result.append({"line": line, "record": record, "error": error, "duplicate": not seen.isdisjoint(keys)})
        seen |= keys
    return result


def parse_date(text):
    """YYYY-AA-GG or GG.AA.YYYY (also with / or -) as YYYY-MM-DD; Excel saves the second one in Turkish."""
    match = re.fullmatch(r"([0-9]{1,2})[./-]([0-9]{1,2})[./-]([0-9]{4})", text)
    try:
        if match:
            day, month, year = map(int, match.groups())
            return date(year, month, day).isoformat()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    raise ValueError("Tarih okunamadı; 2026-01-31 veya 31.01.2026 biçiminde olmalıdır.")


def parse_amount(text):
    """Kuruş of 1.234,56 or 1234.56; None when it is not clear which amount is meant."""
    # Para birimi düzenli ifadeyle ayrılmaz: uzun bir boşluk dizisinde geri izleme sunucuyu dondururdu.
    text = text.removeprefix("₺").lstrip()
    mark = next((mark for mark in ("₺", "TL", "TRY") if text.endswith(mark)), "")
    text = text.removesuffix(mark).rstrip()
    if len(text) > 20:
        return None
    match = (re.fullmatch(r"([0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,([0-9]{1,2}))?", text)
             or re.fullmatch(r"([0-9]+)\.([0-9]{1,2})", text))
    if not match:
        return None
    return int(match[1].replace(".", "")) * 100 + int((match[2] or "").ljust(2, "0"))


def parse_rate(text):
    """Ten-thousandths of 32,5 or 32.5000; None when it is not a rate."""
    match = re.fullmatch(r"([0-9]{1,5})(?:[.,]([0-9]{1,4}))?", text)
    return int(match[1]) * 10_000 + int((match[2] or "").ljust(4, "0")) if match else None


def money_fields(values):
    """The amount fields of a row: only ``cents`` for lira, else currency, rate and foreign amount."""
    currency = values.get("currency", "").upper()
    if currency in ("", "TL", "₺", BASE_CURRENCY):
        if values.get("foreign"):
            raise ValueError("TL satırında döviz tutarı olamaz; para birimini yazın.")
        cents = parse_amount(values["amount"])
        if cents is None:
            raise ValueError("Tutar okunamadı; 1.234,56 biçiminde ve artı olmalıdır.")
        return {"cents": cents}
    foreign_cents, rate = parse_amount(values.get("foreign", "")), parse_rate(values.get("rate", ""))
    validate_currency({"currency": currency, "exchange_rate_e4": rate or 1})
    if foreign_cents is None:
        raise ValueError("Döviz tutarı okunamadı; 1.234,56 biçiminde ve artı olmalıdır.")
    if rate is None:
        raise ValueError("Kur okunamadı; 32,5 veya 32,1234 biçiminde olmalıdır.")
    return {"currency": currency, "foreign_cents": foreign_cents, "exchange_rate_e4": rate}


def transaction_reader(connection, business_id):
    """Return the function that turns the cells of a row into a transaction."""
    categories = {(row["type"], search_key(row["name"])): row["name"] for row in connection.execute(
        "SELECT type, name FROM categories WHERE business_id = ?", (business_id,))}

    def as_record(values):
        kind = TYPES.get(search_key(values["type"]))
        if kind is None:
            raise ValueError("İşlem türü Gelir veya Gider olmalıdır.")
        category = categories.get((kind, search_key(values["category"])))
        if category is None:
            label = "gelir" if kind == "income" else "gider"
            raise ValueError(f"“{values['category'][:60]}” adlı {label} kategorisi yok.")
        record = {"type": kind, "date": parse_date(values["date"]), "category": category,
                  "description": values["description"], "cents": 1}
        validate(record)  # tutar hatası en son bildirilir
        record.update(money_fields(values))
        record["cents"] = validate(record)[1]
        return record

    return as_record


def transaction_keys(record):
    return {(record["date"], record["type"], record["cents"], search_key(record["description"]))}


def as_customer_record(values):
    fields = ("name", "email", "phone", "address", "tax_office", "tax_number")
    return {field: value or "" for field, value in zip(fields, validate_customer(values))}


def customer_keys(record):
    """Same name, e-mail address or tax number."""
    return {(field, search_key(record[field])) for field in ("name", "email", "tax_number") if record[field]}


def save_records(records, business_id, validate_record, insert):
    """Insert every record in one write; an invalid record raises ValueError and nothing is stored."""
    if not isinstance(records, list) or not records:
        raise ValueError("Aktarılacak kayıt yok.")
    if len(records) > MAX_ROWS:
        raise ValueError("Bir seferde en fazla 5.000 kayıt aktarılabilir.")
    with db() as connection:
        lock_for_write(connection)
        for number, record in enumerate(records, start=1):
            try:
                insert(connection, business_id, validate_record(record))
            except ValueError as error:
                raise ValueError(f"{number}. kayıt: {error}") from None
    return len(records)


@bp.post("/api/imports/transactions/preview")
@login_required
def preview_transactions():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    business_id = session["business_id"]
    try:
        with db() as connection:
            known = [key for row in connection.execute("""
                SELECT transaction_date AS date, type, amount_cents AS cents, description
                FROM transactions WHERE business_id = ?
            """, (business_id,)) for key in transaction_keys(row)]
            rows = preview_rows(payload.get("csv"), TRANSACTION_HEADERS, REQUIRED_TRANSACTION_FIELDS,
                                transaction_reader(connection, business_id), transaction_keys, known)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(rows=rows)


@bp.post("/api/imports/customers/preview")
@login_required
def preview_customers():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    try:
        with db() as connection:
            known = [key for row in connection.execute(
                "SELECT name, email, tax_number FROM customers WHERE business_id = ?", (session["business_id"],)
            ) for key in customer_keys(row)]
        rows = preview_rows(payload.get("csv"), CUSTOMER_HEADERS, ("name",), as_customer_record, customer_keys, known)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(rows=rows)


@bp.post("/api/imports/transactions")
@login_required
def import_transactions():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    try:
        count = save_records(payload.get("records"), session["business_id"], validate, insert_transaction)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(imported=count), 201


@bp.post("/api/imports/customers")
@login_required
def import_customers():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    try:
        count = save_records(payload.get("records"), session["business_id"], validate_customer, insert_customer)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(imported=count), 201
