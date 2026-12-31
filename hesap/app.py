"""Builds the Flask application from the blueprints and the shared handlers."""

import os
import sqlite3

from flask import Flask
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter

from hesap import auth, business, categories, customers, health, imports, invoices, members, pages, reports, summary, transactions
from hesap.api_request import ApiRequest, InvalidTextError
from hesap.config import load_secret_key
from hesap.db import MAX_INTEGER
from hesap.errors import handle_database_error, handle_http_error, handle_invalid_text, handle_unexpected_error
from hesap.security import MAX_BODY_BYTES, apply_security_headers, limit_body_size


class RecordIdConverter(IntegerConverter):
    """``<int:...>`` in the routes; an id that SQLite cannot hold becomes 0, which no record has."""

    def to_python(self, value):
        number = super().to_python(value)
        return number if number <= MAX_INTEGER else 0


def create_app(import_name):
    app = Flask(import_name, static_folder=None)
    app.request_class = ApiRequest
    app.url_map.converters["int"] = RecordIdConverter
    app.secret_key = load_secret_key()
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_BODY_BYTES,
        HTTPS_MODE=os.environ.get("HESAP_HTTPS", "0") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("HESAP_HTTPS", "0") == "1",
    )
    app.before_request(limit_body_size)
    app.after_request(apply_security_headers)
    app.register_error_handler(sqlite3.OperationalError, handle_database_error)
    app.register_error_handler(InvalidTextError, handle_invalid_text)
    app.register_error_handler(HTTPException, handle_http_error)
    app.register_error_handler(Exception, handle_unexpected_error)
    for module in (pages, health, auth, business, categories, transactions, customers, invoices, summary, reports, imports, members):
        app.register_blueprint(module.bp)
    return app
