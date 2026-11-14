"""Local Flask API for the Hesap income and expense screen."""

from collections import defaultdict
import csv
from datetime import date
from functools import wraps
import hashlib
import io
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from flask import Flask, Response, jsonify, redirect, request, send_from_directory, session

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    HAVE_REPORTLAB = True
except ImportError:
    HAVE_REPORTLAB = False


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "database" / "hesap.db"
app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get("HESAP_SECRET_KEY", "local-development-key-change-before-deployment")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("HESAP_HTTPS", "0") == "1",
)

AUTH_RATE_LIMIT_MAX_ATTEMPTS = 10
AUTH_RATE_LIMIT_WINDOW_SECONDS = 60
_AUTH_ATTEMPTS = defaultdict(list)


def clear_rate_limits():
    """Clear in-memory rate-limit counters (used by tests)."""
    _AUTH_ATTEMPTS.clear()


def rate_limit_auth(function):
    """Sliding-window brute-force protection for authentication endpoints."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        client_ip = request.remote_addr or "127.0.0.1"
        key = f"{client_ip}:{request.endpoint}"
        now = time.monotonic()
        cutoff = now - AUTH_RATE_LIMIT_WINDOW_SECONDS
        history = [ts for ts in _AUTH_ATTEMPTS[key] if ts > cutoff]
        if len(history) >= AUTH_RATE_LIMIT_MAX_ATTEMPTS:
            _AUTH_ATTEMPTS[key] = history
            resp = jsonify(error="Çok fazla deneme yapıldı. Lütfen 1 dakika bekleyip tekrar deneyin.")
            resp.status_code = 429
            resp.headers["Retry-After"] = str(AUTH_RATE_LIMIT_WINDOW_SECONDS)
            return resp
        history.append(now)
        _AUTH_ATTEMPTS[key] = history
        return function(*args, **kwargs)
    return wrapped


@app.after_request
def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def login_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if "business_id" not in session:
            return jsonify(error="Oturum açmanız gerekiyor."), 401
        return function(*args, **kwargs)
    return wrapped


def starter_categories(connection, business_id):
    names = [("Hizmet geliri", "income"), ("Ürün satışı", "income"),
             ("Diğer gelirler", "income"), ("Kira", "expense"),
             ("Faturalar", "expense"), ("Ulaşım", "expense"),
             ("Ekipman", "expense"), ("Personel", "expense"),
             ("Diğer giderler", "expense")]
    connection.executemany(
        "INSERT OR IGNORE INTO categories (business_id, name, type) VALUES (?, ?, ?)",
        [(business_id, name, kind) for name, kind in names],
    )


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000).hex()
    return f"pbkdf2_sha256$260000${salt}${digest}"


def check_password(password_hash, password):
    try:
        algorithm, rounds, salt, expected = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def db():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def as_record(row):
    return {
        "id": row["id"], "type": row["type"], "cents": row["amount_cents"],
        "date": row["transaction_date"], "category": row["category"],
        "description": row["description"],
    }


def as_customer(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"] or "",
        "phone": row["phone"] or "",
        "created_at": row["created_at"],
    }


def validate_customer(payload):
    if not isinstance(payload, dict):
        raise ValueError("İstek gövdesi geçersiz.")
    name = payload.get("name")
    email = payload.get("email")
    phone = payload.get("phone")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError("Müşteri adı 1–100 karakter arasında olmalıdır.")
    cleaned_email = None
    if email is not None and email != "":
        if not isinstance(email, str):
            raise ValueError("E-posta adresi metin olmalıdır.")
        cleaned_email = email.strip() or None
        if cleaned_email and (len(cleaned_email) > 100 or "@" not in cleaned_email or "." not in cleaned_email):
            raise ValueError("Geçerli bir e-posta adresi girin.")
    cleaned_phone = None
    if phone is not None and phone != "":
        if not isinstance(phone, str):
            raise ValueError("Telefon numarası metin olmalıdır.")
        cleaned_phone = phone.strip() or None
        if cleaned_phone and len(cleaned_phone) > 30:
            raise ValueError("Telefon numarası en fazla 30 karakter olmalıdır.")
    return name.strip(), cleaned_email, cleaned_phone


def as_invoice_summary(row):
    total_cents = row["total_cents"] or 0
    paid_cents = row["paid_cents"] or 0
    remaining_cents = max(0, total_cents - paid_cents)
    today_str = date.today().isoformat()
    is_overdue = (row["due_date"] < today_str) and (row["status"] in ("unpaid", "partially_paid"))
    return {
        "id": row["id"],
        "customer_id": row["customer_id"],
        "customer_name": row["customer_name"],
        "customer_email": row["customer_email"] or "",
        "invoice_number": row["invoice_number"],
        "issue_date": row["issue_date"],
        "due_date": row["due_date"],
        "status": row["status"],
        "total_cents": total_cents,
        "paid_cents": paid_cents,
        "remaining_cents": remaining_cents,
        "is_overdue": is_overdue,
        "created_at": row["created_at"],
    }


def as_invoice_detail(row, items, payments):
    summary = as_invoice_summary(row)
    summary["items"] = [
        {
            "id": it["id"],
            "description": it["description"],
            "quantity": it["quantity"],
            "unit_amount_cents": it["unit_amount_cents"],
            "total_cents": it["quantity"] * it["unit_amount_cents"],
        }
        for it in items
    ]
    summary["payments"] = [
        {
            "id": p["id"],
            "amount_cents": p["amount_cents"],
            "payment_date": p["payment_date"],
            "transaction_id": p["transaction_id"],
            "created_at": p["created_at"],
        }
        for p in payments
    ]
    return summary


def validate_invoice(payload):
    if not isinstance(payload, dict):
        raise ValueError("İstek gövdesi geçersiz.")
    customer_id = payload.get("customer_id")
    invoice_number = payload.get("invoice_number")
    issue_date = payload.get("issue_date")
    due_date = payload.get("due_date")
    items = payload.get("items")

    if type(customer_id) is not int or customer_id <= 0:
        raise ValueError("Geçerli bir müşteri seçilmelidir.")
    if not isinstance(invoice_number, str) or not invoice_number.strip() or len(invoice_number.strip()) > 50:
        raise ValueError("Fatura numarası 1–50 karakter arasında olmalıdır.")

    try:
        if not isinstance(issue_date, str) or date.fromisoformat(issue_date).isoformat() != issue_date:
            raise ValueError
    except ValueError:
        raise ValueError("Düzenleme tarihi YYYY-AA-GG biçiminde olmalıdır.") from None

    try:
        if not isinstance(due_date, str) or date.fromisoformat(due_date).isoformat() != due_date:
            raise ValueError
    except ValueError:
        raise ValueError("Vade tarihi YYYY-AA-GG biçiminde olmalıdır.") from None

    if issue_date > due_date:
        raise ValueError("Vade tarihi düzenleme tarihinden önce olamaz.")

    if not isinstance(items, list) or len(items) == 0:
        raise ValueError("Faturada en az 1 kalem bulunmalıdır.")

    cleaned_items = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"{idx}. kalem verisi geçersiz.")
        desc = item.get("description")
        qty = item.get("quantity", 1)
        unit_cents = item.get("unit_amount_cents")

        if not isinstance(desc, str) or not desc.strip() or len(desc.strip()) > 200:
            raise ValueError(f"{idx}. kalemin açıklaması 1–200 karakter olmalıdır.")
        if type(qty) is not int or qty <= 0 or qty > 100_000:
            raise ValueError(f"{idx}. kalemin miktarı 1 veya daha büyük bir tam sayı olmalıdır.")
        if type(unit_cents) is not int or unit_cents <= 0 or unit_cents > 99_999_999_999:
            raise ValueError(f"{idx}. kalemin birim fiyatı pozitif kuruş tutarı olmalıdır.")

        cleaned_items.append({
            "description": desc.strip(),
            "quantity": qty,
            "unit_amount_cents": unit_cents,
        })

    return customer_id, invoice_number.strip(), issue_date, due_date, cleaned_items


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("İstek gövdesi geçersiz.")
    kind = payload.get("type")
    description = payload.get("description")
    category = payload.get("category")
    cents = payload.get("cents")
    tx_date = payload.get("date")
    if kind not in ("income", "expense"):
        raise ValueError("İşlem türü geçersiz.")
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 150:
        raise ValueError("Açıklama 1–150 karakter olmalıdır.")
    if not isinstance(category, str) or not category.strip():
        raise ValueError("Kategori geçersiz.")
    if type(cents) is not int or not 0 < cents <= 99_999_999_999:
        raise ValueError("Tutar pozitif ve geçerli olmalıdır.")
    try:
        if not isinstance(tx_date, str) or date.fromisoformat(tx_date).isoformat() != tx_date:
            raise ValueError
    except ValueError:
        raise ValueError("Tarih YYYY-AA-GG biçiminde olmalıdır.") from None
    return kind, cents, tx_date, category.strip(), description.strip()


def category_id(connection, business_id, kind, category):
    row = connection.execute(
        "SELECT id FROM categories WHERE business_id=? AND type=? AND name=?",
        (business_id, kind, category),
    ).fetchone()
    if row is None:
        raise ValueError("Bu işlem türü için kategori bulunamadı.")
    return row["id"]


@app.get("/")
def index():
    if "business_id" not in session:
        return redirect("/giris")
    return send_from_directory(ROOT, "index.html")


@app.get("/giris")
def login_page():
    if "business_id" in session:
        return redirect("/")
    return send_from_directory(ROOT, "login.html")


@app.post("/api/auth/login")
@rate_limit_auth
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str):
        return jsonify(error="Kullanıcı adı veya şifre hatalı."), 401
    with db() as connection:
        user = connection.execute(
            "SELECT id, username, password_hash, business_id FROM users WHERE username=?",
            (username.strip(),),
        ).fetchone()
    if not user or not check_password(user["password_hash"], password):
        return jsonify(error="Kullanıcı adı veya şifre hatalı."), 401
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["business_id"] = user["business_id"]
    return jsonify(username=user["username"])


@app.post("/api/auth/register")
@rate_limit_auth
def register():
    data = request.get_json(silent=True) or {}
    username, password = data.get("username", ""), data.get("password", "")
    if not isinstance(username, str) or not isinstance(password, str):
        return jsonify(error="Kullanıcı adı ve şifre gerekli."), 400
    username, password = username.strip(), password
    if not re.fullmatch(r"[A-Za-z0-9_]{3,40}", username):
        return jsonify(error="Kullanıcı adı 3–40 karakter olmalı; İngilizce harf, sayı veya _ kullanın."), 400
    if len(password) < 8 or len(password) > 128:
        return jsonify(error="Şifre en az 8 karakter olmalıdır."), 400
    try:
        with db() as connection:
            cursor = connection.execute("INSERT INTO businesses (name) VALUES (?)", (f"{username} işletmesi",))
            business_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO users (username, password_hash, business_id) VALUES (?, ?, ?)",
                (username, hash_password(password), business_id),
            )
            starter_categories(connection, business_id)
            user_id = connection.execute("SELECT id FROM users WHERE business_id=?", (business_id,)).fetchone()["id"]
    except sqlite3.IntegrityError:
        return jsonify(error="Bu kullanıcı adı zaten kullanılıyor."), 409
    session.clear()
    session["user_id"], session["username"], session["business_id"] = user_id, username, business_id
    return jsonify(username=username, message="Kayıt başarılı. Hesabınız açılıyor…"), 201


@app.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/styles.css")
def styles():
    return send_from_directory(ROOT, "styles.css")


@app.get("/app.js")
def script():
    return send_from_directory(ROOT, "app.js")


@app.get("/api/transactions")
@login_required
def list_transactions():
    with db() as connection:
        rows = connection.execute("""
            SELECT t.id, t.type, t.amount_cents, t.transaction_date,
                   t.description, c.name AS category
            FROM transactions t JOIN categories c ON c.id=t.category_id
            WHERE t.business_id=? ORDER BY t.transaction_date DESC, t.id DESC
        """, (session["business_id"],)).fetchall()
    return jsonify([as_record(row) for row in rows])


@app.post("/api/transactions")
@login_required
def create_transaction():
    try:
        kind, cents, tx_date, category, description = validate(request.get_json(silent=True))
        with db() as connection:
            business_id = session["business_id"]
            cat_id = category_id(connection, business_id, kind, category)
            cursor = connection.execute("""
                INSERT INTO transactions
                    (business_id, category_id, type, amount_cents, transaction_date, description)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (business_id, cat_id, kind, cents, tx_date, description))
            row = connection.execute("""
                SELECT t.id, t.type, t.amount_cents, t.transaction_date,
                       t.description, c.name AS category
                FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.id=?
            """, (cursor.lastrowid,)).fetchone()
        return jsonify(as_record(row)), 201
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.put("/api/transactions/<int:transaction_id>")
@login_required
def update_transaction(transaction_id):
    try:
        kind, cents, tx_date, category, description = validate(request.get_json(silent=True))
        with db() as connection:
            business_id = session["business_id"]
            cat_id = category_id(connection, business_id, kind, category)
            cursor = connection.execute("""
                UPDATE transactions SET category_id=?, type=?, amount_cents=?, transaction_date=?,
                    description=?, updated_at=CURRENT_TIMESTAMP
                WHERE id=? AND business_id=?
            """, (cat_id, kind, cents, tx_date, description, transaction_id, business_id))
            if cursor.rowcount == 0:
                return jsonify(error="İşlem bulunamadı."), 404
            row = connection.execute("""
                SELECT t.id, t.type, t.amount_cents, t.transaction_date,
                       t.description, c.name AS category
                FROM transactions t JOIN categories c ON c.id=t.category_id WHERE t.id=?
            """, (transaction_id,)).fetchone()
        return jsonify(as_record(row))
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.delete("/api/transactions/<int:transaction_id>")
@login_required
def delete_transaction(transaction_id):
    with db() as connection:
        cursor = connection.execute(
            "DELETE FROM transactions WHERE id=? AND business_id=?", (transaction_id, session["business_id"])
        )
    if cursor.rowcount == 0:
        return jsonify(error="İşlem bulunamadı."), 404
    return "", 204


@app.post("/api/transactions/import")
@login_required
def import_local_records():
    """One-time import for records already present in this browser's localStorage."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, list):
        return jsonify(error="Kayıt listesi geçersiz."), 400
    try:
        with db() as connection:
            exists = connection.execute(
                "SELECT 1 FROM transactions WHERE business_id=? LIMIT 1", (session["business_id"],)
            ).fetchone()
            if exists:
                return jsonify(error="Veritabanında kayıt bulunduğu için içe aktarma yapılmadı."), 409
            for item in payload:
                kind, cents, tx_date, category, description = validate(item)
                business_id = session["business_id"]
                cat_id = category_id(connection, business_id, kind, category)
                connection.execute("""
                    INSERT INTO transactions
                        (business_id, category_id, type, amount_cents, transaction_date, description)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (business_id, cat_id, kind, cents, tx_date, description))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(imported=len(payload)), 201


# --- Müşteri (Customer) API Uçları ---

@app.get("/api/customers")
@login_required
def list_customers():
    query = request.args.get("q", "").strip()
    business_id = session["business_id"]
    with db() as connection:
        if query:
            like_query = f"%{query}%"
            rows = connection.execute("""
                SELECT id, name, email, phone, created_at
                FROM customers
                WHERE business_id=? AND (name LIKE ? OR email LIKE ? OR phone LIKE ?)
                ORDER BY name COLLATE NOCASE ASC
            """, (business_id, like_query, like_query, like_query)).fetchall()
        else:
            rows = connection.execute("""
                SELECT id, name, email, phone, created_at
                FROM customers
                WHERE business_id=?
                ORDER BY name COLLATE NOCASE ASC
            """, (business_id,)).fetchall()
    return jsonify([as_customer(row) for row in rows])


@app.get("/api/customers/<int:customer_id>")
@login_required
def get_customer(customer_id):
    with db() as connection:
        row = connection.execute("""
            SELECT id, name, email, phone, created_at
            FROM customers WHERE id=? AND business_id=?
        """, (customer_id, session["business_id"])).fetchone()
    if row is None:
        return jsonify(error="Müşteri bulunamadı."), 404
    return jsonify(as_customer(row))


@app.post("/api/customers")
@login_required
def create_customer():
    try:
        name, email, phone = validate_customer(request.get_json(silent=True))
        business_id = session["business_id"]
        with db() as connection:
            cursor = connection.execute("""
                INSERT INTO customers (business_id, name, email, phone)
                VALUES (?, ?, ?, ?)
            """, (business_id, name, email, phone))
            row = connection.execute("""
                SELECT id, name, email, phone, created_at
                FROM customers WHERE id=?
            """, (cursor.lastrowid,)).fetchone()
        return jsonify(as_customer(row)), 201
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.put("/api/customers/<int:customer_id>")
@login_required
def update_customer(customer_id):
    try:
        name, email, phone = validate_customer(request.get_json(silent=True))
        business_id = session["business_id"]
        with db() as connection:
            cursor = connection.execute("""
                UPDATE customers
                SET name=?, email=?, phone=?
                WHERE id=? AND business_id=?
            """, (name, email, phone, customer_id, business_id))
            if cursor.rowcount == 0:
                return jsonify(error="Müşteri bulunamadı."), 404
            row = connection.execute("""
                SELECT id, name, email, phone, created_at
                FROM customers WHERE id=?
            """, (customer_id,)).fetchone()
        return jsonify(as_customer(row))
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.delete("/api/customers/<int:customer_id>")
@login_required
def delete_customer(customer_id):
    business_id = session["business_id"]
    with db() as connection:
        has_invoices = connection.execute("""
            SELECT 1 FROM invoices WHERE customer_id=? AND business_id=? LIMIT 1
        """, (customer_id, business_id)).fetchone()
        if has_invoices:
            return jsonify(error="Bu müşteriye ait kayıtlı faturalar bulunduğu için silinemez."), 409

        cursor = connection.execute("""
            DELETE FROM customers WHERE id=? AND business_id=?
        """, (customer_id, business_id))
    if cursor.rowcount == 0:
        return jsonify(error="Müşteri bulunamadı."), 404
    return "", 204


# --- Fatura (Invoice) ve Tahsilat (Payment) API Uçları ---

@app.get("/api/invoices")
@login_required
def list_invoices():
    status = request.args.get("status", "").strip()
    customer_id = request.args.get("customer_id", type=int)
    month = request.args.get("month", "").strip()
    query = request.args.get("q", "").strip()
    business_id = session["business_id"]

    sql = """
        SELECT 
            i.id, i.customer_id, c.name AS customer_name, c.email AS customer_email,
            i.invoice_number, i.issue_date, i.due_date, i.status, i.created_at,
            COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
            COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
        FROM invoices i
        JOIN customers c ON c.id = i.customer_id
        WHERE i.business_id = ?
    """
    params = [business_id]
    if status:
        sql += " AND i.status = ?"
        params.append(status)
    if customer_id:
        sql += " AND i.customer_id = ?"
        params.append(customer_id)
    if month:
        sql += " AND i.issue_date LIKE ?"
        params.append(f"{month}%")
    if query:
        sql += " AND (i.invoice_number LIKE ? OR c.name LIKE ?)"
        params.extend([f"%{query}%", f"%{query}%"])

    sql += " ORDER BY i.issue_date DESC, i.id DESC"

    with db() as connection:
        rows = connection.execute(sql, params).fetchall()
    return jsonify([as_invoice_summary(r) for r in rows])


@app.get("/api/invoices/<int:invoice_id>")
@login_required
def get_invoice(invoice_id):
    business_id = session["business_id"]
    with db() as connection:
        row = connection.execute("""
            SELECT 
                i.id, i.customer_id, c.name AS customer_name, c.email AS customer_email,
                i.invoice_number, i.issue_date, i.due_date, i.status, i.created_at,
                COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            JOIN customers c ON c.id = i.customer_id
            WHERE i.id = ? AND i.business_id = ?
        """, (invoice_id, business_id)).fetchone()

        if row is None:
            return jsonify(error="Fatura bulunamadı."), 404

        items = connection.execute("""
            SELECT id, description, quantity, unit_amount_cents
            FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC
        """, (invoice_id,)).fetchall()

        payments = connection.execute("""
            SELECT id, amount_cents, payment_date, transaction_id, created_at
            FROM invoice_payments WHERE invoice_id = ? ORDER BY payment_date ASC, id ASC
        """, (invoice_id,)).fetchall()

    return jsonify(as_invoice_detail(row, items, payments))


@app.post("/api/invoices")
@login_required
def create_invoice():
    try:
        customer_id, inv_num, issue_date, due_date, items = validate_invoice(request.get_json(silent=True))
        business_id = session["business_id"]
        with db() as connection:
            # 1. Müşteri bu işletmeye mi ait?
            customer = connection.execute("""
                SELECT id, name, email FROM customers WHERE id = ? AND business_id = ?
            """, (customer_id, business_id)).fetchone()
            if customer is None:
                return jsonify(error="Seçilen müşteri bulunamadı."), 404

            # 2. Fatura numarası benzersiz mi?
            existing = connection.execute("""
                SELECT 1 FROM invoices WHERE business_id = ? AND invoice_number = ? LIMIT 1
            """, (business_id, inv_num)).fetchone()
            if existing:
                return jsonify(error=f"'{inv_num}' numaralı fatura zaten mevcut."), 409

            # 3. Fatura ve kalemlerini transaction içinde kaydet
            cursor = connection.execute("""
                INSERT INTO invoices (business_id, customer_id, invoice_number, issue_date, due_date, status)
                VALUES (?, ?, ?, ?, ?, 'unpaid')
            """, (business_id, customer_id, inv_num, issue_date, due_date))
            invoice_id = cursor.lastrowid

            connection.executemany("""
                INSERT INTO invoice_items (invoice_id, description, quantity, unit_amount_cents)
                VALUES (?, ?, ?, ?)
            """, [(invoice_id, it["description"], it["quantity"], it["unit_amount_cents"]) for it in items])

            row = connection.execute("""
                SELECT 
                    i.id, i.customer_id, c.name AS customer_name, c.email AS customer_email,
                    i.invoice_number, i.issue_date, i.due_date, i.status, i.created_at,
                    COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                    0 AS paid_cents
                FROM invoices i
                JOIN customers c ON c.id = i.customer_id
                WHERE i.id = ?
            """, (invoice_id,)).fetchone()

            saved_items = connection.execute("""
                SELECT id, description, quantity, unit_amount_cents
                FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC
            """, (invoice_id,)).fetchall()

        return jsonify(as_invoice_detail(row, saved_items, [])), 201
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.put("/api/invoices/<int:invoice_id>")
@login_required
def update_invoice(invoice_id):
    try:
        customer_id, inv_num, issue_date, due_date, items = validate_invoice(request.get_json(silent=True))
        business_id = session["business_id"]
        with db() as connection:
            invoice = connection.execute("""
                SELECT status FROM invoices WHERE id = ? AND business_id = ?
            """, (invoice_id, business_id)).fetchone()
            if invoice is None:
                return jsonify(error="Fatura bulunamadı."), 404
            if invoice["status"] == "cancelled":
                return jsonify(error="İptal edilmiş faturalar güncellenemez."), 400

            # Tahsilat yapılmış faturanın kalemleri değiştirilemez (muhasebe tutarlılığı)
            payment_count = connection.execute("""
                SELECT COUNT(*) AS cnt FROM invoice_payments WHERE invoice_id = ?
            """, (invoice_id,)).fetchone()["cnt"]
            if payment_count > 0:
                return jsonify(error="Tahsilat yapılmış faturanın kalemleri değiştirilemez."), 400

            # Müşteri kontrolü
            cust = connection.execute("""
                SELECT 1 FROM customers WHERE id = ? AND business_id = ?
            """, (customer_id, business_id)).fetchone()
            if not cust:
                return jsonify(error="Seçilen müşteri bulunamadı."), 404

            # Fatura no çakışması
            dup = connection.execute("""
                SELECT 1 FROM invoices WHERE business_id = ? AND invoice_number = ? AND id != ? LIMIT 1
            """, (business_id, inv_num, invoice_id)).fetchone()
            if dup:
                return jsonify(error=f"'{inv_num}' numaralı başka bir fatura mevcut."), 409

            # Güncelle
            connection.execute("""
                UPDATE invoices 
                SET customer_id = ?, invoice_number = ?, issue_date = ?, due_date = ?
                WHERE id = ? AND business_id = ?
            """, (customer_id, inv_num, issue_date, due_date, invoice_id, business_id))

            # Kalemleri güncelle
            connection.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
            connection.executemany("""
                INSERT INTO invoice_items (invoice_id, description, quantity, unit_amount_cents)
                VALUES (?, ?, ?, ?)
            """, [(invoice_id, it["description"], it["quantity"], it["unit_amount_cents"]) for it in items])

            row = connection.execute("""
                SELECT 
                    i.id, i.customer_id, c.name AS customer_name, c.email AS customer_email,
                    i.invoice_number, i.issue_date, i.due_date, i.status, i.created_at,
                    COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                    0 AS paid_cents
                FROM invoices i
                JOIN customers c ON c.id = i.customer_id
                WHERE i.id = ?
            """, (invoice_id,)).fetchone()

            saved_items = connection.execute("""
                SELECT id, description, quantity, unit_amount_cents
                FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC
            """, (invoice_id,)).fetchall()

        return jsonify(as_invoice_detail(row, saved_items, []))
    except ValueError as error:
        return jsonify(error=str(error)), 400


@app.post("/api/invoices/<int:invoice_id>/cancel")
@login_required
def cancel_invoice(invoice_id):
    business_id = session["business_id"]
    with db() as connection:
        invoice = connection.execute("""
            SELECT status FROM invoices WHERE id = ? AND business_id = ?
        """, (invoice_id, business_id)).fetchone()
        if invoice is None:
            return jsonify(error="Fatura bulunamadı."), 404
        if invoice["status"] == "cancelled":
            return jsonify(error="Fatura zaten iptal edilmiş."), 400

        has_payments = connection.execute("""
            SELECT 1 FROM invoice_payments WHERE invoice_id = ? LIMIT 1
        """, (invoice_id,)).fetchone()
        if has_payments:
            return jsonify(error="Üzerinde tahsilat bulunan fatura iptal edilemez."), 409

        connection.execute("""
            UPDATE invoices SET status = 'cancelled' WHERE id = ? AND business_id = ?
        """, (invoice_id, business_id))
    return jsonify(id=invoice_id, status="cancelled", message="Fatura iptal edildi.")


@app.delete("/api/invoices/<int:invoice_id>")
@login_required
def delete_invoice(invoice_id):
    business_id = session["business_id"]
    with db() as connection:
        has_payments = connection.execute("""
            SELECT 1 FROM invoice_payments WHERE invoice_id = ? LIMIT 1
        """, (invoice_id,)).fetchone()
        if has_payments:
            return jsonify(error="Üzerinde tahsilat bulunan fatura silinemez."), 409

        cursor = connection.execute("""
            DELETE FROM invoices WHERE id = ? AND business_id = ?
        """, (invoice_id, business_id))
        if cursor.rowcount == 0:
            return jsonify(error="Fatura bulunamadı."), 404
    return "", 204


@app.post("/api/invoices/<int:invoice_id>/payments")
@login_required
def create_invoice_payment(invoice_id):
    payload = request.get_json(silent=True) or {}
    amount_cents = payload.get("amount_cents")
    payment_date = payload.get("payment_date")

    if type(amount_cents) is not int or amount_cents <= 0:
        return jsonify(error="Tahsilat tutarı pozitif tam sayı (kuruş) olmalıdır."), 400

    try:
        if not isinstance(payment_date, str) or date.fromisoformat(payment_date).isoformat() != payment_date:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify(error="Tahsilat tarihi YYYY-AA-GG biçiminde olmalıdır."), 400

    business_id = session["business_id"]
    with db() as connection:
        inv = connection.execute("""
            SELECT i.id, i.customer_id, i.invoice_number, i.status, c.name AS customer_name,
                   COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                   COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            JOIN customers c ON c.id = i.customer_id
            WHERE i.id = ? AND i.business_id = ?
        """, (invoice_id, business_id)).fetchone()

        if inv is None:
            return jsonify(error="Fatura bulunamadı."), 404
        if inv["status"] == "cancelled":
            return jsonify(error="İptal edilmiş faturaya tahsilat eklenemez."), 400
        if inv["status"] == "paid":
            return jsonify(error="Bu fatura zaten tamamen ödenmiş."), 400

        remaining = inv["total_cents"] - inv["paid_cents"]
        if amount_cents > remaining:
            return jsonify(error=f"Tahsilat tutarı kalan bakiyeden (₺{remaining/100:.2f}) fazla olamaz."), 400

        # Varsayılan gelir kategorisini bul
        cat = connection.execute("""
            SELECT id FROM categories WHERE business_id = ? AND type = 'income' AND name = 'Hizmet geliri'
        """, (business_id,)).fetchone()
        if not cat:
            cat = connection.execute("""
                SELECT id FROM categories WHERE business_id = ? AND type = 'income' LIMIT 1
            """, (business_id,)).fetchone()

        tx_desc = f"Tahsilat: #{inv['invoice_number']} - {inv['customer_name']}"
        tx_cursor = connection.execute("""
            INSERT INTO transactions (business_id, category_id, type, amount_cents, transaction_date, description)
            VALUES (?, ?, 'income', ?, ?, ?)
        """, (business_id, cat["id"], amount_cents, payment_date, tx_desc))
        transaction_id = tx_cursor.lastrowid

        p_cursor = connection.execute("""
            INSERT INTO invoice_payments (business_id, invoice_id, amount_cents, payment_date, transaction_id)
            VALUES (?, ?, ?, ?, ?)
        """, (business_id, invoice_id, amount_cents, payment_date, transaction_id))
        payment_id = p_cursor.lastrowid

        new_paid_total = inv["paid_cents"] + amount_cents
        new_status = "paid" if new_paid_total >= inv["total_cents"] else "partially_paid"
        connection.execute("""
            UPDATE invoices SET status = ? WHERE id = ?
        """, (new_status, invoice_id))

    return jsonify({
        "payment_id": payment_id,
        "invoice_id": invoice_id,
        "amount_cents": amount_cents,
        "payment_date": payment_date,
        "transaction_id": transaction_id,
        "invoice_status": new_status,
        "message": "Tahsilat kaydedildi ve mali hareketlere gelir olarak işlendi."
    }), 201


# --- Özet Paneli ve Analitik (Dashboard & Charts) API Uçları ---

MONTH_NAMES_TR = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"
]


@app.get("/api/dashboard/summary")
@login_required
def dashboard_summary():
    today = date.today()
    year_param = request.args.get("year", type=int) or today.year
    month_param = request.args.get("month", type=int) or today.month

    if not (2000 <= year_param <= 2100):
        return jsonify(error="Geçersiz yıl parametresi."), 400
    if not (1 <= month_param <= 12):
        return jsonify(error="Geçersiz ay parametresi."), 400

    month_str = f"{year_param}-{month_param:02d}"
    year_str = f"{year_param}"
    business_id = session["business_id"]
    today_iso = today.isoformat()

    with db() as connection:
        # 1. Seçilen Ay İçin Toplam Gelir ve Gider
        rows_month = connection.execute("""
            SELECT type, COALESCE(SUM(amount_cents), 0) AS total
            FROM transactions
            WHERE business_id = ? AND transaction_date LIKE ?
            GROUP BY type
        """, (business_id, f"{month_str}-%")).fetchall()

        month_income = 0
        month_expense = 0
        for r in rows_month:
            if r["type"] == "income":
                month_income = r["total"]
            elif r["type"] == "expense":
                month_expense = r["total"]
        month_net = month_income - month_expense

        # 2. Bekleyen Tahsilatlar (Bugün itibarıyla tüm ödeme bekleyen faturaların toplam bakiyesi)
        pending_rows = connection.execute("""
            SELECT 
                i.id, i.due_date,
                COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            WHERE i.business_id = ? AND i.status IN ('unpaid', 'partially_paid')
        """, (business_id,)).fetchall()

        pending_receivables_cents = 0
        overdue_receivables_cents = 0
        for p in pending_rows:
            remaining = max(0, p["total_cents"] - p["paid_cents"])
            pending_receivables_cents += remaining
            if p["due_date"] < today_iso:
                overdue_receivables_cents += remaining

        # 3. Yıllık 12 Ay Zaman Serisi (Chart.js için aylık gelir/gider/kar-zarar karşılaştırması)
        monthly_series = []
        for m_idx in range(1, 13):
            monthly_series.append({
                "month": f"{m_idx:02d}",
                "month_name": MONTH_NAMES_TR[m_idx - 1],
                "income_cents": 0,
                "expense_cents": 0,
                "net_cents": 0,
            })

        year_rows = connection.execute("""
            SELECT 
                CAST(strftime('%m', transaction_date) AS INTEGER) AS m,
                type,
                SUM(amount_cents) AS total
            FROM transactions
            WHERE business_id = ? AND transaction_date LIKE ?
            GROUP BY m, type
        """, (business_id, f"{year_str}-%")).fetchall()

        for yr in year_rows:
            m_num = yr["m"]
            if 1 <= m_num <= 12:
                if yr["type"] == "income":
                    monthly_series[m_num - 1]["income_cents"] = yr["total"]
                elif yr["type"] == "expense":
                    monthly_series[m_num - 1]["expense_cents"] = yr["total"]
                monthly_series[m_num - 1]["net_cents"] = (
                    monthly_series[m_num - 1]["income_cents"] - monthly_series[m_num - 1]["expense_cents"]
                )

        # 4. Seçilen Ayın Gider Dağılımı (Kategori Bazında Halka / Pasta Grafiği İçin)
        cat_rows = connection.execute("""
            SELECT c.name AS category, SUM(t.amount_cents) AS total_cents
            FROM transactions t
            JOIN categories c ON c.id = t.category_id
            WHERE t.business_id = ? AND t.type = 'expense' AND t.transaction_date LIKE ?
            GROUP BY c.id
            ORDER BY total_cents DESC
        """, (business_id, f"{month_str}-%")).fetchall()

        categories_breakdown = []
        for cr in cat_rows:
            pct = round((cr["total_cents"] / month_expense * 100), 1) if month_expense > 0 else 0.0
            categories_breakdown.append({
                "category": cr["category"],
                "cents": cr["total_cents"],
                "percentage": pct,
            })

        # 5. Seçilen ayın en son 5 finansal hareketi
        recent_tx_rows = connection.execute("""
            SELECT t.id, t.type, t.amount_cents, t.transaction_date,
                   t.description, c.name AS category
            FROM transactions t
            JOIN categories c ON c.id = t.category_id
            WHERE t.business_id = ? AND t.transaction_date LIKE ?
            ORDER BY t.transaction_date DESC, t.id DESC
            LIMIT 5
        """, (business_id, f"{month_str}-%")).fetchall()

        # 6. Tahsilat Bekleyen İlk 5 Fatura (Vadesi geçenler ve vadesi en yakın olanlar)
        pending_inv_rows = connection.execute("""
            SELECT 
                i.id, i.invoice_number, c.name AS customer_name, i.due_date, i.status,
                COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            JOIN customers c ON c.id = i.customer_id
            WHERE i.business_id = ? AND i.status IN ('unpaid', 'partially_paid')
            ORDER BY i.due_date ASC, i.id ASC
            LIMIT 5
        """, (business_id,)).fetchall()

        pending_invoices_list = []
        for pir in pending_inv_rows:
            rem = max(0, pir["total_cents"] - pir["paid_cents"])
            pending_invoices_list.append({
                "id": pir["id"],
                "invoice_number": pir["invoice_number"],
                "customer_name": pir["customer_name"],
                "due_date": pir["due_date"],
                "status": pir["status"],
                "remaining_cents": rem,
                "is_overdue": pir["due_date"] < today_iso,
            })

    return jsonify({
        "period": {
            "year": year_param,
            "month": month_param,
            "month_name": MONTH_NAMES_TR[month_param - 1],
            "period_string": month_str,
        },
        "cards": {
            "income_cents": month_income,
            "expense_cents": month_expense,
            "net_cents": month_net,
            "pending_receivables_cents": pending_receivables_cents,
            "overdue_receivables_cents": overdue_receivables_cents,
        },
        "charts": {
            "monthly_series": monthly_series,
            "categories_breakdown": categories_breakdown,
        },
        "lists": {
            "recent_transactions": [as_record(r) for r in recent_tx_rows],
            "pending_invoices": pending_invoices_list,
        }
    })


# --- Raporlama ve Dışa Aktarma (Export: CSV & PDF) API Uçları ---

def tr_pdf_safe(text):
    if not text:
        return ""
    tr_map = str.maketrans({
        "ı": "i", "İ": "I", "ğ": "g", "Ğ": "G",
        "ş": "s", "Ş": "S", "ç": "c", "Ç": "C",
        "ö": "o", "Ö": "O", "ü": "u", "Ü": "U"
    })
    return str(text).translate(tr_map)


def generate_invoice_pdf(business_name, invoice, items, payments):
    if not HAVE_REPORTLAB:
        raise RuntimeError("PDF oluşturucu kütüphane (reportlab) yüklü değil.")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Header / Title
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, height - 60, tr_pdf_safe(business_name))
    c.setFont("Helvetica", 9)
    c.drawString(50, height - 75, "Hesap — On Muhasebe ve Fatura Sistemi")

    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(width - 50, height - 60, "FATURA")
    c.setFont("Helvetica", 10)
    c.drawRightString(width - 50, height - 75, f"No: {invoice['invoice_number']}")

    # Line separator
    c.setLineWidth(1)
    c.setStrokeColor(colors.HexColor("#24745b"))
    c.line(50, height - 85, width - 50, height - 85)

    # Info Grid: Customer & Invoice Details
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, height - 110, "MUSTERI:")
    c.setFont("Helvetica", 10)
    c.drawString(50, height - 125, tr_pdf_safe(invoice["customer_name"]))
    if invoice.get("customer_email"):
        c.drawString(50, height - 140, invoice["customer_email"])

    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(width - 160, height - 110, "Duzenleme Tarihi:")
    c.drawRightString(width - 160, height - 125, "Vade Tarihi:")
    c.drawRightString(width - 160, height - 140, "Durum:")

    c.setFont("Helvetica", 10)
    c.drawString(width - 150, height - 110, invoice["issue_date"])
    c.drawString(width - 150, height - 125, invoice["due_date"])

    status_tr = {
        "unpaid": "ODENMEDI",
        "partially_paid": "KISMI ODENDI",
        "paid": "ODENDI",
        "cancelled": "IPTAL EDILDI"
    }.get(invoice["status"], invoice["status"].upper())
    c.drawString(width - 150, height - 140, status_tr)

    # Table Header
    y = height - 180
    c.setFillColor(colors.HexColor("#f4f7f5"))
    c.rect(50, y - 5, width - 100, 20, fill=True, stroke=False)

    c.setFillColor(colors.HexColor("#1b3b2b"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(60, y, "ACIKLAMA")
    c.drawRightString(360, y, "MIKTAR")
    c.drawRightString(450, y, "BIRIM FIYAT")
    c.drawRightString(width - 60, y, "TUTAR")

    # Table Rows
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.black)
    y -= 20
    for it in items:
        unit_tl = it["unit_amount_cents"] / 100
        line_total_tl = (it["quantity"] * it["unit_amount_cents"]) / 100
        c.drawString(60, y, tr_pdf_safe(it["description"][:45]))
        c.drawRightString(360, y, str(it["quantity"]))
        c.drawRightString(450, y, f"{unit_tl:,.2f} TL")
        c.drawRightString(width - 60, y, f"{line_total_tl:,.2f} TL")
        y -= 18

    # Totals Section
    c.setStrokeColor(colors.HexColor("#dddddd"))
    c.line(50, y + 8, width - 50, y + 8)
    y -= 15

    total_tl = invoice["total_cents"] / 100
    paid_tl = invoice["paid_cents"] / 100
    rem_tl = invoice["remaining_cents"] / 100

    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(450, y, "GENEL TOPLAM:")
    c.drawRightString(width - 60, y, f"{total_tl:,.2f} TL")
    y -= 15

    c.drawRightString(450, y, "TAHSIL EDILEN:")
    c.drawRightString(width - 60, y, f"{paid_tl:,.2f} TL")
    y -= 15

    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(colors.HexColor("#b34e42") if rem_tl > 0 else colors.HexColor("#24745b"))
    c.drawRightString(450, y, "KALAN BAKIYE:")
    c.drawRightString(width - 60, y, f"{rem_tl:,.2f} TL")

    # Footer note
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.HexColor("#777777"))
    c.drawString(50, 40, "Hesap On Muhasebe Sistemi tarafindan otomatik olusturulmustur.")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


def generate_summary_pdf(business_name, year, month, cards, categories_breakdown):
    if not HAVE_REPORTLAB:
        raise RuntimeError("PDF oluşturucu kütüphane (reportlab) yüklü değil.")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    month_name = MONTH_NAMES_TR[month - 1] if 1 <= month <= 12 else str(month)

    # Header
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, height - 60, tr_pdf_safe(business_name))
    c.setFont("Helvetica", 9)
    c.drawString(50, height - 75, "Mali Durum Ozet Raporu")

    c.setFont("Helvetica-Bold", 14)
    c.drawRightString(width - 50, height - 60, f"{tr_pdf_safe(month_name)} {year}")

    c.setLineWidth(1)
    c.setStrokeColor(colors.HexColor("#24745b"))
    c.line(50, height - 85, width - 50, height - 85)

    y = height - 120
    inc_tl = cards["income_cents"] / 100
    exp_tl = cards["expense_cents"] / 100
    net_tl = cards["net_cents"] / 100
    rec_tl = cards["pending_receivables_cents"] / 100

    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "DONEM MALI GOSTERGELERI:")
    y -= 22

    metrics = [
        ("Toplam Tahsil Edilen Gelir", f"{inc_tl:,.2f} TL"),
        ("Toplam Odenen Gider", f"{exp_tl:,.2f} TL"),
        ("Donem Farki (Net Kar/Zarar)", f"{net_tl:,.2f} TL"),
        ("Bekleyen Toplam Alacaklar (Faturalar)", f"{rec_tl:,.2f} TL"),
    ]

    for label, val in metrics:
        c.setFont("Helvetica", 9)
        c.drawString(60, y, tr_pdf_safe(label))
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(width - 60, y, val)
        y -= 16

    y -= 15
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "GIDERLERIN KATEGORI DAGILIMI:")
    y -= 20

    c.setFillColor(colors.HexColor("#f4f7f5"))
    c.rect(50, y - 5, width - 100, 20, fill=True, stroke=False)
    c.setFillColor(colors.HexColor("#1b3b2b"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(60, y, "KATEGORI")
    c.drawRightString(380, y, "TUTAR")
    c.drawRightString(width - 60, y, "ORAN")

    c.setFont("Helvetica", 9)
    c.setFillColor(colors.black)
    y -= 20
    if not categories_breakdown:
        c.drawString(60, y, "Bu donemde kayitli gider bulunmamaktadir.")
        y -= 20
    else:
        for cat in categories_breakdown:
            c_tl = cat["cents"] / 100
            c.drawString(60, y, tr_pdf_safe(cat["category"]))
            c.drawRightString(380, y, f"{c_tl:,.2f} TL")
            c.drawRightString(width - 60, y, f"%{cat['percentage']:.1f}")
            y -= 16

    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.HexColor("#777777"))
    c.drawString(50, 40, "Hesap On Muhasebe Sistemi tarafindan otomatik olusturulmustur.")

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


@app.get("/api/reports/transactions/export")
@login_required
def export_transactions_csv():
    kind = request.args.get("type", "").strip()
    month = request.args.get("month", "").strip()
    business_id = session["business_id"]

    sql = """
        SELECT t.transaction_date, t.type, c.name AS category, t.description, t.amount_cents
        FROM transactions t
        JOIN categories c ON c.id = t.category_id
        WHERE t.business_id = ?
    """
    params = [business_id]
    if kind in ("income", "expense"):
        sql += " AND t.type = ?"
        params.append(kind)
    if month:
        sql += " AND t.transaction_date LIKE ?"
        params.append(f"{month}%")

    sql += " ORDER BY t.transaction_date DESC, t.id DESC"

    with db() as connection:
        rows = connection.execute(sql, params).fetchall()

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Tarih", "İşlem Türü", "Kategori", "Açıklama", "Tutar (TL)"])

    for r in rows:
        type_label = "Gelir" if r["type"] == "income" else "Gider"
        amount_tl = f"{r['amount_cents'] / 100:.2f}".replace(".", ",")
        writer.writerow([r["transaction_date"], type_label, r["category"], r["description"], amount_tl])

    csv_data = "\ufeff" + output.getvalue()
    filename = f"hesap_islemler_{date.today().isoformat()}.csv"

    return Response(
        csv_data.encode("utf-8"),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Type": "text/csv; charset=utf-8"
        }
    )


@app.get("/api/reports/invoices/export")
@login_required
def export_invoices_csv():
    business_id = session["business_id"]
    sql = """
        SELECT 
            i.invoice_number, c.name AS customer_name, i.issue_date, i.due_date, i.status,
            COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
            COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
        FROM invoices i
        JOIN customers c ON c.id = i.customer_id
        WHERE i.business_id = ?
        ORDER BY i.issue_date DESC, i.id DESC
    """
    with db() as connection:
        rows = connection.execute(sql, (business_id,)).fetchall()

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow([
        "Fatura No", "Müşteri", "Düzenleme Tarihi", "Vade Tarihi",
        "Durum", "Toplam Tutar (TL)", "Tahsil Edilen (TL)", "Kalan Bakiye (TL)"
    ])

    status_labels = {
        "unpaid": "Ödenmedi",
        "partially_paid": "Kısmi Ödendi",
        "paid": "Ödendi",
        "cancelled": "İptal Edildi"
    }

    for r in rows:
        rem_cents = max(0, r["total_cents"] - r["paid_cents"])
        total_tl = f"{r['total_cents'] / 100:.2f}".replace(".", ",")
        paid_tl = f"{r['paid_cents'] / 100:.2f}".replace(".", ",")
        rem_tl = f"{rem_cents / 100:.2f}".replace(".", ",")
        st = status_labels.get(r["status"], r["status"])

        writer.writerow([
            r["invoice_number"], r["customer_name"], r["issue_date"], r["due_date"],
            st, total_tl, paid_tl, rem_tl
        ])

    csv_data = "\ufeff" + output.getvalue()
    filename = f"hesap_faturalar_{date.today().isoformat()}.csv"

    return Response(
        csv_data.encode("utf-8"),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Type": "text/csv; charset=utf-8"
        }
    )


@app.get("/api/reports/invoices/<int:invoice_id>/pdf")
@login_required
def export_invoice_pdf(invoice_id):
    if not HAVE_REPORTLAB:
        return jsonify(error="PDF servisi için 'reportlab' kütüphanesi kurulu olmalıdır."), 501

    business_id = session["business_id"]
    with db() as connection:
        biz = connection.execute("SELECT name FROM businesses WHERE id = ?", (business_id,)).fetchone()
        biz_name = biz["name"] if biz else "İşletmem"

        row = connection.execute("""
            SELECT 
                i.id, i.customer_id, c.name AS customer_name, c.email AS customer_email,
                i.invoice_number, i.issue_date, i.due_date, i.status, i.created_at,
                COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            JOIN customers c ON c.id = i.customer_id
            WHERE i.id = ? AND i.business_id = ?
        """, (invoice_id, business_id)).fetchone()

        if row is None:
            return jsonify(error="Fatura bulunamadı."), 404

        items = connection.execute("""
            SELECT id, description, quantity, unit_amount_cents
            FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC
        """, (invoice_id,)).fetchall()

        payments = connection.execute("""
            SELECT id, amount_cents, payment_date, transaction_id, created_at
            FROM invoice_payments WHERE invoice_id = ? ORDER BY payment_date ASC, id ASC
        """, (invoice_id,)).fetchall()

    inv_dict = as_invoice_summary(row)
    pdf_bytes = generate_invoice_pdf(biz_name, inv_dict, items, payments)
    filename = f"fatura_{inv_dict['invoice_number']}.pdf"

    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.get("/api/reports/summary/pdf")
@login_required
def export_summary_pdf():
    if not HAVE_REPORTLAB:
        return jsonify(error="PDF servisi için 'reportlab' kütüphanesi kurulu olmalıdır."), 501

    today = date.today()
    year = request.args.get("year", type=int) or today.year
    month = request.args.get("month", type=int) or today.month

    if not (2000 <= year <= 2100) or not (1 <= month <= 12):
        return jsonify(error="Geçersiz dönem parametreleri."), 400

    business_id = session["business_id"]
    month_str = f"{year}-{month:02d}"

    with db() as connection:
        biz = connection.execute("SELECT name FROM businesses WHERE id = ?", (business_id,)).fetchone()
        biz_name = biz["name"] if biz else "İşletmem"

        rows_m = connection.execute("""
            SELECT type, COALESCE(SUM(amount_cents), 0) AS total
            FROM transactions
            WHERE business_id = ? AND transaction_date LIKE ?
            GROUP BY type
        """, (business_id, f"{month_str}-%")).fetchall()

        m_inc = 0
        m_exp = 0
        for r in rows_m:
            if r["type"] == "income":
                m_inc = r["total"]
            elif r["type"] == "expense":
                m_exp = r["total"]

        pending_rows = connection.execute("""
            SELECT 
                i.id,
                COALESCE((SELECT SUM(quantity * unit_amount_cents) FROM invoice_items WHERE invoice_id = i.id), 0) AS total_cents,
                COALESCE((SELECT SUM(amount_cents) FROM invoice_payments WHERE invoice_id = i.id), 0) AS paid_cents
            FROM invoices i
            WHERE i.business_id = ? AND i.status IN ('unpaid', 'partially_paid')
        """, (business_id,)).fetchall()

        pending_tot = sum(max(0, p["total_cents"] - p["paid_cents"]) for p in pending_rows)

        cat_rows = connection.execute("""
            SELECT c.name AS category, SUM(t.amount_cents) AS total_cents
            FROM transactions t
            JOIN categories c ON c.id = t.category_id
            WHERE t.business_id = ? AND t.type = 'expense' AND t.transaction_date LIKE ?
            GROUP BY c.id
            ORDER BY total_cents DESC
        """, (business_id, f"{month_str}-%")).fetchall()

        categories_breakdown = []
        for cr in cat_rows:
            pct = round((cr["total_cents"] / m_exp * 100), 1) if m_exp > 0 else 0.0
            categories_breakdown.append({
                "category": cr["category"],
                "cents": cr["total_cents"],
                "percentage": pct,
            })

    cards = {
        "income_cents": m_inc,
        "expense_cents": m_exp,
        "net_cents": m_inc - m_exp,
        "pending_receivables_cents": pending_tot,
    }

    pdf_bytes = generate_summary_pdf(biz_name, year, month, cards, categories_breakdown)
    filename = f"mali_ozet_{year}_{month:02d}.pdf"

    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5500, debug=True)
