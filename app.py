import os
import secrets

from dotenv import load_dotenv
from flask import Flask, flash, redirect, request, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import RequestEntityTooLarge

from routes.auth import auth_bp
from routes.owner import owner_bp
from routes.tenant import tenant_bp
from services.auth import current_user
from services.supabase_client import get_admin_client

load_dotenv()

DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


def _is_production() -> bool:
    return os.getenv("FLASK_ENV") == "production" or os.getenv("VERCEL") == "1"


def _create_app() -> Flask:
    app = Flask(__name__, template_folder="templates")

    secret_key = (os.getenv("FLASK_SECRET_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if not secret_key:
        if _is_production():
            raise RuntimeError(
                "FLASK_SECRET_KEY wajib diatur pada environment production/Vercel."
            )
        secret_key = secrets.token_hex(32)

    app.config["SECRET_KEY"] = secret_key
    app.config["WTF_CSRF_TIME_LIMIT"] = 3600
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["MAX_CONTENT_LENGTH"] = int(
        os.getenv("MAX_CONTENT_LENGTH") or DEFAULT_MAX_UPLOAD_BYTES
    )
    if _is_production():
        app.config["SESSION_COOKIE_SECURE"] = True

    csrf = CSRFProtect()
    csrf.init_app(app)

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        # Izinkan CDN Tailwind, Google Fonts (Plus Jakarta Sans), dan inline style/script template.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.tailwindcss.com 'unsafe-inline'; "
            "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https:; "
            "connect-src 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'",
        )
        if _is_production():
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        flash("Ukuran file terlalu besar. Maksimal 5 MB.", "error")
        if request.path.startswith("/tenant/payments"):
            return redirect(url_for("tenant.payments")), 413
        if request.path.startswith("/owner/rooms"):
            return redirect(url_for("owner.rooms")), 413
        return redirect(url_for("auth.index")), 413

    @app.context_processor
    def inject_nav_counts():
        user = current_user()
        if not user or user.get("role") != "owner":
            return {"open_complaints_count": 0, "due_count": 0}
        try:
            db = get_admin_client()
            complaints = (
                db.table("complaints")
                .select("id")
                .eq("status", "open")
                .execute()
                .data
                or []
            )
            invoices = (
                db.table("invoices")
                .select("id")
                .in_("status", ["unpaid", "pending", "overdue"])
                .execute()
                .data
                or []
            )
            return {
                "open_complaints_count": len(complaints),
                "due_count": len(invoices),
            }
        except Exception:
            app.logger.exception("Gagal memuat jumlah badge navigasi owner")
            return {"open_complaints_count": 0, "due_count": 0}

    app.register_blueprint(auth_bp)
    app.register_blueprint(owner_bp)
    app.register_blueprint(tenant_bp)

    return app


app = _create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
