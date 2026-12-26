from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from services.auth import current_user
from services.supabase_client import get_admin_client, get_auth_client

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/")
def index():
    user = current_user()
    if not user:
        return redirect(url_for("auth.login_owner"))
    if user.get("role") == "tenant":
        return redirect(url_for("tenant.dashboard"))
    return redirect(url_for("owner.dashboard"))


def _handle_login(expected_role: str):
    title = "Login Pemilik Kost" if expected_role == "owner" else "Login Penghuni Kost"
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not email or not password:
            flash("Email dan password wajib diisi.", "error")
            return render_template("login.html", login_role=expected_role, title=title)

        try:
            auth_client = get_auth_client()
            auth_res = auth_client.auth.sign_in_with_password(
                {"email": email, "password": password}
            )
            auth_user = getattr(auth_res, "user", None)
            if not auth_user:
                flash("Login gagal. Periksa email dan password.", "error")
                return render_template("login.html", login_role=expected_role, title=title)

            db = get_admin_client()
            if expected_role == "owner":
                owner_rows = (
                    db.table("owners")
                    .select("id, email, full_name, phone")
                    .eq("id", auth_user.id)
                    .limit(1)
                    .execute()
                    .data
                    or []
                )
                if not owner_rows:
                    flash("Akun ini bukan pemilik kost.", "error")
                    return redirect(url_for("auth.login_owner"))

                owner = owner_rows[0]
                session.clear()
                session["user"] = {
                    "id": owner["id"],
                    "role": "owner",
                    "name": owner.get("full_name") or email,
                    "email": owner.get("email") or email,
                }
                return redirect(url_for("owner.dashboard"))

            tenant_rows = (
                db.table("tenants")
                .select("id, auth_user_id, email, full_name, phone, status")
                .eq("auth_user_id", auth_user.id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if not tenant_rows:
                flash("Akun ini bukan penghuni kost aktif.", "error")
                return redirect(url_for("auth.login_tenant"))

            tenant = tenant_rows[0]
            session.clear()
            session["user"] = {
                "id": auth_user.id,
                "tenant_id": tenant["id"],
                "role": "tenant",
                "name": tenant.get("full_name") or email,
                "email": tenant.get("email") or email,
            }
            return redirect(url_for("tenant.dashboard"))
        except Exception as exc:
            flash(f"Gagal login: {exc}", "error")

    return render_template("login.html", login_role=expected_role, title=title)


@auth_bp.route("/login/owner", methods=["GET", "POST"])
def login_owner():
    return _handle_login("owner")


@auth_bp.route("/login/tenant", methods=["GET", "POST"])
def login_tenant():
    return _handle_login("tenant")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Kamu sudah keluar.", "success")
    return redirect(url_for("auth.login_owner"))
