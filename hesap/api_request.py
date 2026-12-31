"""Reads JSON bodies: the one place that rejects text the database cannot store."""

from flask import Request
from werkzeug.exceptions import RequestEntityTooLarge


class InvalidTextError(Exception):
    """The body contains a lone surrogate (``"\\ud800"``) or a NUL character."""


def _is_storable(text):
    # SQLite metni UTF-8 saklar; U+0000'dan sonrasını ise length() ve LIKE görmez.
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return "\0" not in text


def has_invalid_text(payload):
    """Check every string in ``payload``, also object keys; a loop, so deep nesting is safe."""
    pending = [payload]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            if not _is_storable(value):
                return True
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            pending.extend(value)
            pending.extend(value.values())
    return False


class ApiRequest(Request):
    def get_data(self, *args, **kwargs):
        """The body; 413 when a chunked one reaches the limit.

        Werkzeug cuts such a body at the limit without an error, and the rest would look like broken JSON.
        """
        data = super().get_data(*args, **kwargs)
        if self.content_length is None and self.stream.tell() >= self.max_content_length:
            raise RequestEntityTooLarge
        return data

    def get_json(self, *args, **kwargs):
        """Parsed body; raises InvalidTextError for text that cannot be stored.

        The auth endpoints get the text as it was sent: there an invalid name or
        password has to look like any other wrong one and count as an attempt.
        """
        try:
            payload = super().get_json(*args, **kwargs)
        except RecursionError:  # aşırı iç içe gövde, bozuk JSON gibi ele alınır
            return None
        if self.blueprint != "auth" and has_invalid_text(payload):
            raise InvalidTextError
        return payload
