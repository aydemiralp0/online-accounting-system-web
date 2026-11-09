"""Local Flask API for the Hesap income and expense screen."""

from datetime import date
from functools import wraps
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3

from flask import Flask, jsonify, redirect, request, send_from_directory, session


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "database" / "hesap.db"
app = Flask(__name__, static_folder=None)
app.secret_key = os.environ.get("HESAP_SECRET_KEY", "local-development-key-change-before-deployment")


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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5500, debug=True)
