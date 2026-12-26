import os
import secrets

from dotenv import load_dotenv
from flask import Flask
from flask_wtf.csrf import CSRFProtect

from routes.auth import auth_bp
from routes.owner import owner_bp
from routes.tenant import tenant_bp
from services.auth import current_user
from services.supabase_client import get_admin_client

load_dotenv()


def _create_app() -> Flask:
    app = Flask(__name__, template_folder="templates")

    secret_key = os.getenv("FLASK_SECRET_KEY") or os.getenv("SECRET_KEY")
    if not secret_key:
        secret_key = secrets.token_hex(32)
    app.config["SECRET_KEY"] = secret_key
    app.config["WTF_CSRF_TIME_LIMIT"] = 3600
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if os.getenv("FLASK_ENV") == "production" or os.getenv("VERCEL") == "1":
        app.config["SESSION_COOKIE_SECURE"] = True

    csrf = CSRFProtect()
    csrf.init_app(app)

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
            return {"open_complaints_count": 0, "due_count": 0}

    app.register_blueprint(auth_bp)
    app.register_blueprint(owner_bp)
    app.register_blueprint(tenant_bp)

    return app


app = _create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
