"""JSON answers for errors that the endpoints do not handle themselves."""

from flask import current_app, jsonify, request


def handle_database_error(error):
    if "locked" not in str(error):
        return handle_unexpected_error(error)
    return jsonify(error="Veritabanı şu anda meşgul. Lütfen birkaç saniye sonra tekrar deneyin."), 409


def handle_invalid_text(error):
    return jsonify(error="Gönderilen metin geçersiz bir Unicode veya kontrol karakteri içeriyor."), 400


API_ERROR_MESSAGES = {
    404: "İstenen adres bulunamadı.",
    405: "Bu adres için istek yöntemi desteklenmiyor.",
    413: "Gönderilen veri çok büyük.",
    500: "Sunucuda beklenmeyen bir hata oluştu.",
}


def handle_http_error(error):
    """Keep Flask's own errors (404, 405, ...) in JSON for API clients."""
    if not request.path.startswith("/api/"):
        return error
    response = error.get_response()
    response.data = jsonify(error=API_ERROR_MESSAGES.get(error.code, "İstek işlenemedi.")).data
    response.content_type = "application/json"
    return response


def handle_unexpected_error(error):
    """Log the traceback and answer API clients with JSON, also in debug mode."""
    if not request.path.startswith("/api/"):
        raise error
    current_app.logger.error("Beklenmeyen hata: %s %s", request.method, request.path, exc_info=error)
    return jsonify(error=API_ERROR_MESSAGES[500]), 500
