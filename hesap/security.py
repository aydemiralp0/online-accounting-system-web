"""Sessions, login_required, the login rate limit and the security headers."""

from functools import wraps
import secrets
import threading
import time

from flask import current_app, g, jsonify, request, session
from werkzeug.exceptions import RequestEntityTooLarge

from hesap.db import db


AUTH_RATE_LIMIT_MAX_ATTEMPTS = 10
AUTH_RATE_LIMIT_MAX_PER_ADDRESS = 50  # bir adresin bütün kullanıcı adlarındaki toplam hatalı girişi
AUTH_RATE_LIMIT_WINDOW_SECONDS = 60
# En büyük CSV: 5 milyon karakter (hesap/imports.py), JSON'da ``\u015f`` gibi en çok 6 bayt; kalanı gövdenin geri kalanı içindir.
MAX_BODY_BYTES = 30_100_000
MAX_AUTH_BODY_BYTES = 16 * 1024  # /api/auth/*: oturum açmadan ulaşılabilir, yalnızca birkaç kısa metin taşır
_AUTH_ATTEMPTS = {}
_AUTH_LOCK = threading.Lock()


def limit_body_size():
    """Before every request: refuse a body that announces too many bytes, without reading it.

    A chunked body has no announced size; ``ApiRequest.get_data`` stops reading it at the same limit.
    """
    if request.blueprint == "auth":
        request.max_content_length = MAX_AUTH_BODY_BYTES
    if (request.content_length or 0) > request.max_content_length:
        raise RequestEntityTooLarge


def clear_rate_limits():
    """Clear in-memory rate-limit counters (used by tests)."""
    with _AUTH_LOCK:
        _AUTH_ATTEMPTS.clear()


def _auth_limits():
    """Return the (counter key, limit) pairs that apply to the current request."""
    address = request.remote_addr or "127.0.0.1"
    if request.endpoint in ("auth.change_password", "auth.create_recovery_code"):
        # Hesaba bağlı ortak sayaç: çalınmış bir oturum adres veya uç değiştirerek sınırı aşamaz.
        return [(("current_password", session["user_id"]), AUTH_RATE_LIMIT_MAX_ATTEMPTS)]
    if request.endpoint not in ("auth.login", "auth.recover_account"):
        return [((request.endpoint, address), AUTH_RATE_LIMIT_MAX_ATTEMPTS)]
    data = request.get_json(silent=True)
    username = data.get("username") if isinstance(data, dict) else None
    username = username.strip().lower()[:40] if isinstance(username, str) else ""
    return [
        ((request.endpoint, address, username), AUTH_RATE_LIMIT_MAX_ATTEMPTS),
        ((request.endpoint, address), AUTH_RATE_LIMIT_MAX_PER_ADDRESS),
    ]


def _is_failed_attempt(status):
    """Whether a finished request stays in the count (``status`` is None if it raised)."""
    if request.endpoint == "auth.login":
        return status is None or status >= 400
    if request.endpoint in ("auth.change_password", "auth.create_recovery_code", "auth.recover_account"):
        return status == 403  # yalnızca hatalı şifre veya kurtarma kodu
    return True


def rate_limit_auth(function):
    """Sliding-window brute-force protection for authentication endpoints.

    Every attempt is counted before it runs, so parallel guesses cannot slip
    through; requests that were not a failed guess are then taken back out.
    Registrations always count, because mass sign-ups are successful requests.
    """
    @wraps(function)
    def wrapped(*args, **kwargs):
        now = time.monotonic()
        cutoff = now - AUTH_RATE_LIMIT_WINDOW_SECONDS
        limits = _auth_limits()
        with _AUTH_LOCK:
            for key in list(_AUTH_ATTEMPTS):
                recent = [ts for ts in _AUTH_ATTEMPTS[key] if ts > cutoff]
                if recent:
                    _AUTH_ATTEMPTS[key] = recent
                else:
                    del _AUTH_ATTEMPTS[key]
            blocked = any(len(_AUTH_ATTEMPTS.get(key, ())) >= limit for key, limit in limits)
            if not blocked:
                for key, _ in limits:
                    _AUTH_ATTEMPTS.setdefault(key, []).append(now)
        if blocked:
            resp = jsonify(error="Çok fazla deneme yapıldı. Lütfen 1 dakika bekleyip tekrar deneyin.")
            resp.status_code = 429
            resp.headers["Retry-After"] = str(AUTH_RATE_LIMIT_WINDOW_SECONDS)
            return resp
        status = None
        try:
            response = current_app.make_response(function(*args, **kwargs))
            status = response.status_code
            return response
        finally:
            if not _is_failed_attempt(status):
                with _AUTH_LOCK:
                    for key, _ in limits:
                        history = _AUTH_ATTEMPTS.get(key, [])
                        if now in history:
                            history.remove(now)
                        if not history:
                            _AUTH_ATTEMPTS.pop(key, None)
    return wrapped


# Bütün script ve stiller kendi dosyalarımızdan gelir; satır içi kod çalışmaz.
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
))


def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    if current_app.config["HTTPS_MODE"]:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


def start_session(user):
    """Bind the cookie to one specific user row, not just to reusable numeric ids."""
    session.clear()
    for field in ("user_id", "username", "business_id", "session_key"):
        session[field] = user[field]


ROLES = ("admin", "editor", "viewer")


def has_valid_session():
    """True when the cookie still matches the user, who is still a member of the business.

    SQLite can hand out a deleted id again, so ids alone do not prove identity;
    the random ``users.session_key`` does. The role is kept in ``g.role``.
    """
    user_id, business_id, session_key = (session.get(k) for k in ("user_id", "business_id", "session_key"))
    if not user_id or not business_id or not isinstance(session_key, str) or not session_key:
        return False
    with db() as connection:
        member = connection.execute("""
            SELECT u.session_key, m.role FROM users u JOIN business_members m ON m.user_id = u.id
            WHERE u.id = ? AND m.business_id = ?
        """, (user_id, business_id)).fetchone()
    if member is None or not secrets.compare_digest(member["session_key"].encode(), session_key.encode()):
        return False
    g.role = member["role"]
    return True


def _with_session(function, denied):
    """Run ``function`` for a signed-in member unless ``denied()`` returns a (message, status) pair."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not has_valid_session():
            session.clear()
            return jsonify(error="Oturum açmanız gerekiyor."), 401
        error = denied()
        if error:
            return jsonify(error=error[0]), error[1]
        return function(*args, **kwargs)
    return wrapped


def _wrong_business():
    """The cookie is shared by all tabs: a tab that shows another business must not read or write this one."""
    shown = request.headers.get("X-Business-Id")
    if shown and shown != str(session["business_id"]):
        return "Başka bir sekmede işletme değiştirildi. Sayfayı yenileyin.", 409
    return None


def _record_access_denied():
    if g.role == "viewer" and request.method not in ("GET", "HEAD"):
        return "Bu işletmede yalnızca görüntüleme yetkiniz var.", 403
    return _wrong_business()


def _admin_access_denied():
    if g.role != "admin":
        return "Bu işlem için yönetici yetkisi gerekir.", 403
    return _wrong_business()


def login_required(function):
    """For the data of the open business: every member reads, admins and editors also write."""
    return _with_session(function, _record_access_denied)


def admin_required(function):
    """For the settings, members and invitations of the open business."""
    return _with_session(function, _admin_access_denied)


def account_required(function):
    """For the user's own account, whatever their role in the open business is."""
    return _with_session(function, lambda: None)
