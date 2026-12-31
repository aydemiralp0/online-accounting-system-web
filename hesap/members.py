"""Members of a business, their roles, invitations and the business that is open in the session."""

import hashlib

from flask import Blueprint, jsonify, request, session

from database.init_db import starter_categories
from hesap.codes import new_code, normalize_code
from hesap.db import MAX_INTEGER, db, lock_for_write
from hesap.security import ROLES, account_required, admin_required, login_required


bp = Blueprint("members", __name__)

INVITE_DAYS = 7
ROLE_ERROR = "Rol yönetici, düzenleyici veya salt okunur olmalıdır."
INVITE_ERROR = "Davet kodu geçersiz, kullanılmış veya süresi dolmuş."
LAST_ADMIN_ERROR = "İşletmenin son yöneticisi çıkarılamaz ve rolü değiştirilemez. Önce başka bir üyeyi yönetici yapın."


def code_hash(code):
    """The code has 80 random bits, so a fast hash is enough and can be looked up."""
    return hashlib.sha256(normalize_code(code).encode(errors="replace")).hexdigest()


def add_member(connection, business_id, user_id, role):
    connection.execute(
        "INSERT INTO business_members (business_id, user_id, role) VALUES (?, ?, ?)", (business_id, user_id, role))


def create_business(connection, username):
    """New empty business with the starter categories; return its id."""
    business_id = connection.execute(
        "INSERT INTO businesses (name) VALUES (?)", (f"{username} işletmesi",)).lastrowid
    starter_categories(connection, business_id)
    return business_id


def find_invite(connection, code):
    """The valid invitation with this code, else None. Call it with the write lock held.

    The creator must still be an admin: a code that was stored while its creator was being
    removed, or before removal deleted codes, does not count.
    """
    connection.execute("DELETE FROM business_invites WHERE expires_at <= CURRENT_TIMESTAMP")
    if not isinstance(code, str):
        return None
    return connection.execute("""
        SELECT i.id, i.business_id, i.role FROM business_invites i
        JOIN business_members m ON m.business_id = i.business_id AND m.user_id = i.created_by AND m.role = 'admin'
        WHERE i.code_hash = ?
    """, (code_hash(code),)).fetchone()


def delete_invites_of(connection, business_id, user_id):
    """For a user who stops being an admin: their unused codes must not bring anyone in."""
    connection.execute("DELETE FROM business_invites WHERE business_id = ? AND created_by = ?", (business_id, user_id))


def use_invite(connection, invite, user_id):
    """Turn the invitation into a membership; the code is gone afterwards."""
    connection.execute("DELETE FROM business_invites WHERE id = ?", (invite["id"],))
    add_member(connection, invite["business_id"], user_id, invite["role"])


def load_businesses(connection, user_id):
    return [dict(row) for row in connection.execute("""
        SELECT b.id, b.name, m.role
        FROM business_members m JOIN businesses b ON b.id = m.business_id
        WHERE m.user_id = ? ORDER BY m.rowid
    """, (user_id,))]


def is_shared(connection, business_id, user_id):
    """True when others belong to the business or have left records in it, so authors are worth showing."""
    others = ["SELECT 1 FROM business_members WHERE business_id = :business_id AND user_id <> :user_id"] + [
        f"SELECT 1 FROM {table} WHERE business_id = :business_id AND (created_by <> :user_id OR updated_by <> :user_id)"
        for table in ("transactions", "customers", "invoices")]
    query = "SELECT " + " OR ".join(f"EXISTS ({other})" for other in others)
    return bool(connection.execute(query, {"business_id": business_id, "user_id": user_id}).fetchone()[0])


def open_business(connection, user_id, wanted=None):
    """Return the business to open and remember it: ``wanted``, else the last one, else any.

    A user without a business (removed by an admin) gets a new empty one, so nobody is locked out.
    """
    user = connection.execute("SELECT username, business_id FROM users WHERE id = ?", (user_id,)).fetchone()
    own = [row["id"] for row in load_businesses(connection, user_id)]
    business_id = next((candidate for candidate in (wanted, user["business_id"], *own) if candidate in own), None)
    if business_id is None:
        business_id = create_business(connection, user["username"])
        add_member(connection, business_id, user_id, "admin")
    connection.execute("UPDATE users SET business_id = ? WHERE id = ?", (business_id, user_id))
    return business_id


def is_last_admin(connection, business_id, user_id):
    admins = [row["user_id"] for row in connection.execute(
        "SELECT user_id FROM business_members WHERE business_id = ? AND role = 'admin'", (business_id,))]
    return admins == [user_id]


@bp.get("/api/members")
@login_required
def list_members():
    with db() as connection:
        rows = connection.execute("""
            SELECT m.user_id, u.username, m.role, m.created_at
            FROM business_members m JOIN users u ON u.id = m.user_id
            WHERE m.business_id = ? ORDER BY m.created_at, u.id
        """, (session["business_id"],)).fetchall()
    return jsonify([{**dict(row), "is_self": row["user_id"] == session["user_id"]} for row in rows])


@bp.put("/api/members/<int:user_id>")
@admin_required
def change_role(user_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    role = payload.get("role")
    if role not in ROLES:
        return jsonify(error=ROLE_ERROR), 400
    business_id = session["business_id"]
    with db() as connection:
        lock_for_write(connection)
        if role != "admin" and is_last_admin(connection, business_id, user_id):
            return jsonify(error=LAST_ADMIN_ERROR), 409
        changed = connection.execute(
            "UPDATE business_members SET role = ? WHERE business_id = ? AND user_id = ?", (role, business_id, user_id)
        ).rowcount
        if role != "admin":
            delete_invites_of(connection, business_id, user_id)
    if not changed:
        return jsonify(error="Üye bulunamadı."), 404
    return jsonify(user_id=user_id, role=role, message="Rol değiştirildi.")


def remove_member(connection, business_id, user_id):
    """Return an error answer, or None when the member is removed; the records of the member stay."""
    if is_last_admin(connection, business_id, user_id):
        return jsonify(error=LAST_ADMIN_ERROR), 409
    if not connection.execute(
            "DELETE FROM business_members WHERE business_id = ? AND user_id = ?", (business_id, user_id)).rowcount:
        return jsonify(error="Üye bulunamadı."), 404
    delete_invites_of(connection, business_id, user_id)
    return None


@bp.delete("/api/members/<int:user_id>")
@admin_required
def delete_member(user_id):
    with db() as connection:
        lock_for_write(connection)
        # Yetki, kilitten önce okundu; bu arada bu yönetici de çıkarılmış olabilir.
        still_admin = connection.execute(
            "SELECT 1 FROM business_members WHERE business_id = ? AND user_id = ? AND role = 'admin'",
            (session["business_id"], session["user_id"])).fetchone()
        if not still_admin:
            return jsonify(error="Bu işlem için yönetici yetkisi gerekir."), 403
        error = remove_member(connection, session["business_id"], user_id)
        if error:
            return error
        if user_id == session["user_id"]:
            session["business_id"] = open_business(connection, user_id)
    return jsonify(message="Üye işletmeden çıkarıldı.")


@bp.delete("/api/members/me")
@account_required
def leave_business():
    with db() as connection:
        lock_for_write(connection)
        error = remove_member(connection, session["business_id"], session["user_id"])
        if error:
            return error
        business_id = open_business(connection, session["user_id"])
    session["business_id"] = business_id
    return jsonify(message="İşletmeden ayrıldınız.")


@bp.get("/api/invites")
@admin_required
def list_invites():
    with db() as connection:
        rows = connection.execute("""
            SELECT i.id, i.role, i.created_at, i.expires_at, u.username AS created_by
            FROM business_invites i LEFT JOIN users u ON u.id = i.created_by
            WHERE i.business_id = ? AND i.expires_at > CURRENT_TIMESTAMP ORDER BY i.id
        """, (session["business_id"],)).fetchall()
    return jsonify([dict(row) for row in rows])


@bp.post("/api/invites")
@admin_required
def create_invite():
    """Create a one-time invitation; only its hash is stored, so the code is shown once."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    role = payload.get("role")
    if role not in ROLES:
        return jsonify(error=ROLE_ERROR), 400
    code = new_code()
    with db() as connection:
        invite_id = connection.execute(f"""
            INSERT INTO business_invites (business_id, code_hash, role, created_by, expires_at)
            VALUES (?, ?, ?, ?, datetime('now', '+{INVITE_DAYS} days'))
        """, (session["business_id"], code_hash(code), role, session["user_id"])).lastrowid
        invite = connection.execute(
            "SELECT id, role, created_at, expires_at FROM business_invites WHERE id = ?", (invite_id,)).fetchone()
    response = jsonify(**dict(invite), code=code)
    response.headers["Cache-Control"] = "no-store"
    return response, 201


@bp.delete("/api/invites/<int:invite_id>")
@admin_required
def delete_invite(invite_id):
    with db() as connection:
        removed = connection.execute(
            "DELETE FROM business_invites WHERE id = ? AND business_id = ?", (invite_id, session["business_id"])).rowcount
    if not removed:
        return jsonify(error="Davet bulunamadı."), 404
    return jsonify(message="Davet iptal edildi.")


def opened(connection, business_id, message):
    name = connection.execute("SELECT name FROM businesses WHERE id = ?", (business_id,)).fetchone()["name"]
    return jsonify(business_id=business_id, business_name=name, message=message.format(name=name))


@bp.post("/api/businesses/join")
@account_required
def join_business():
    """Join a business with an invitation code and open it."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    user_id = session["user_id"]
    with db() as connection:
        lock_for_write(connection)
        invite = find_invite(connection, payload.get("code"))
        if invite is None:
            return jsonify(error=INVITE_ERROR), 400
        if any(row["id"] == invite["business_id"] for row in load_businesses(connection, user_id)):
            return jsonify(error="Bu işletmenin zaten üyesisiniz; kod kullanılmadı."), 409
        use_invite(connection, invite, user_id)
        business_id = open_business(connection, user_id, invite["business_id"])
        response = opened(connection, business_id, "“{name}” işletmesine katıldınız.")
    session["business_id"] = business_id
    return response


@bp.post("/api/businesses/switch")
@account_required
def switch_business():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="İstek gövdesi geçersiz."), 400
    wanted = payload.get("business_id")
    if type(wanted) is not int or not 0 < wanted <= MAX_INTEGER:
        return jsonify(error="İşletme geçersiz."), 400
    with db() as connection:
        lock_for_write(connection)
        if all(row["id"] != wanted for row in load_businesses(connection, session["user_id"])):
            return jsonify(error="İşletme bulunamadı."), 404
        response = opened(connection, open_business(connection, session["user_id"], wanted), "“{name}” açıldı.")
    session["business_id"] = wanted
    return response
