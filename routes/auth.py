from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from services.auth import current_user
from services.kost_helpers import build_wa_link, fetch_owner_phone
from services.security import check_rate_limit, get_client_ip
from services.supabase_client import get_admin_client, get_auth_client

auth_bp = Blueprint("auth", __name__)

LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SECONDS = 300


@auth_bp.route("/")
def index():
    user = current_user()
    if user:
        if user.get("role") == "tenant":
            return redirect(url_for("tenant.dashboard"))
        return redirect(url_for("owner.dashboard"))

    rooms = []
    owner_phone = None
    try:
        db = get_admin_client()
        rooms = db.table("rooms").select("*").order("name").execute().data or []
        owner_phone = fetch_owner_phone(db)
    except Exception:
        current_app.logger.exception("Gagal memuat daftar kamar untuk landing page")

    total_rooms = len(rooms)
    available_count = 0
    occupied_or_maintenance_count = 0

    for r in rooms:
        status = r.get("status")
        if status == "available":
            available_count += 1
            msg = (
                f"Halo Pemilik Kost, saya tertarik memesan kamar {r.get('name') or '-'} "
                f"({r.get('category') or 'biasa'}) dengan harga "
                f"Rp {float(r.get('price') or 0):,.0f}/bulan. Apakah masih tersedia?"
            )
            r["wa_booking_link"] = build_wa_link(owner_phone, msg)
        else:
            occupied_or_maintenance_count += 1
            r["wa_booking_link"] = None

    return render_template(
        "landing.html",
        rooms=rooms,
        total_rooms=total_rooms,
        available_count=available_count,
        occupied_or_maintenance_count=occupied_or_maintenance_count,
    )


def _get_tenant_forgot_wa_link() -> str:
    owner_phone = None
    try:
        db = get_admin_client()
        owner_phone = fetch_owner_phone(db)
    except Exception:
        current_app.logger.exception("Gagal memuat nomor pemilik untuk bantuan reset password")
    msg = (
        "Halo Pemilik Kost, saya lupa password akun penghuni Kost App saya. "
        "Mohon bantuannya untuk reset password. Terima kasih."
    )
    return build_wa_link(owner_phone, msg)


def _handle_login(expected_role: str):
    title = "Login Pemilik Kost" if expected_role == "owner" else "Login Penghuni Kost"
    forgot_wa_link = _get_tenant_forgot_wa_link() if expected_role == "tenant" else None
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not email or not password:
            flash("Email dan password wajib diisi.", "error")
            return render_template(
                "login.html",
                login_role=expected_role,
                title=title,
                forgot_wa_link=forgot_wa_link,
            )

        rate_key = f"{get_client_ip()}:{expected_role}:{email}"
        if not check_rate_limit("login", rate_key, LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW_SECONDS):
            flash("Terlalu banyak percobaan login. Silakan tunggu beberapa menit.", "error")
            return (
                render_template(
                    "login.html",
                    login_role=expected_role,
                    title=title,
                    forgot_wa_link=forgot_wa_link,
                ),
                429,
            )

        try:
            auth_client = get_auth_client()
            auth_res = auth_client.auth.sign_in_with_password(
                {"email": email, "password": password}
            )
            auth_user = getattr(auth_res, "user", None)
            if not auth_user:
                flash("Login gagal. Periksa email dan password.", "error")
                return render_template(
                    "login.html",
                    login_role=expected_role,
                    title=title,
                    forgot_wa_link=forgot_wa_link,
                )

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
                .eq("status", "active")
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
        except Exception:
            current_app.logger.exception("Gagal proses login untuk peran %s", expected_role)
            flash("Gagal login. Periksa email dan password atau coba lagi nanti.", "error")

    return render_template(
        "login.html",
        login_role=expected_role,
        title=title,
        forgot_wa_link=forgot_wa_link,
    )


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
