import uuid
from datetime import date, datetime, timezone

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from services.auth import current_user, role_required
from services.kost_helpers import (
    build_wa_link,
    fetch_owner_phone,
    get_payment_bucket,
    get_tenant_active_tenancy,
)
from services.security import (
    check_rate_limit,
    get_client_ip,
    parse_finite_float,
    validate_proof_file,
)
from services.supabase_client import get_admin_client, get_auth_client

tenant_bp = Blueprint("tenant", __name__, url_prefix="/tenant")

COMPLAINT_RATE_LIMIT = 5
COMPLAINT_RATE_WINDOW_SECONDS = 600
MIN_PASSWORD_LENGTH = 8


def _fetch_complaints(db) -> list[dict]:
    return (
        db.table("complaints")
        .select("id, category, title, status, created_at")
        .order("created_at", desc=True)
        .limit(10)
        .execute()
        .data
        or []
    )


@tenant_bp.route("/dashboard")
@role_required("tenant")
def dashboard():
    db = get_admin_client()
    user = current_user()
    tenancy = get_tenant_active_tenancy(db, user.get("tenant_id", ""))
    available_rooms = (
        db.table("rooms")
        .select("id, name, category, price")
        .eq("status", "available")
        .execute()
        .data
        or []
    )
    invoices = []
    if tenancy:
        invoices = (
            db.table("invoices")
            .select("*")
            .eq("tenancy_id", tenancy["id"])
            .order("due_date", desc=True)
            .execute()
            .data
            or []
        )
    return render_template(
        "dashboard.html",
        tenancy=tenancy,
        available_rooms=available_rooms,
        invoices=invoices,
    )


@tenant_bp.route("/rooms")
@role_required("tenant")
def rooms():
    db = get_admin_client()
    owner_wa = fetch_owner_phone(db)
    room_rows = db.table("rooms").select("*").order("name").execute().data or []
    for r in room_rows:
        msg = (
            f"Halo Pemilik, saya tertarik menyewa kamar {r.get('name')} "
            f"({r.get('category')}, Rp {float(r.get('price') or 0):,.0f}/bln)."
        )
        r["wa_booking_link"] = build_wa_link(owner_wa, msg)
    return render_template("rooms.html", rooms=room_rows)


@tenant_bp.route("/maintenance", methods=["GET", "POST"])
@role_required("tenant")
def maintenance():
    db = get_admin_client()
    if request.method == "POST":
        user = current_user() or {}
        rate_key = f"{user.get('tenant_id') or get_client_ip()}"
        if not check_rate_limit(
            "complaint", rate_key, COMPLAINT_RATE_LIMIT, COMPLAINT_RATE_WINDOW_SECONDS
        ):
            flash("Terlalu banyak komplain dikirim dalam waktu singkat. Coba lagi nanti.", "error")
            return render_template("maintenance.html", complaints=_fetch_complaints(db)), 429

        category = (request.form.get("category") or "kerusakan").strip()
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        if category not in ("kerusakan", "tetangga"):
            category = "kerusakan"
        if not title or not description:
            flash("Judul dan deskripsi komplain wajib diisi.", "error")
            return redirect(url_for("tenant.maintenance"))
        try:
            db.table("complaints").insert(
                {
                    "category": category,
                    "title": title,
                    "description": description,
                    "status": "open",
                }
            ).execute()
            flash("Komplain anonim berhasil dikirim.", "success")
        except Exception:
            current_app.logger.exception("Gagal menyimpan komplain anonim")
            flash("Gagal mengirim komplain. Silakan coba lagi.", "error")
        return redirect(url_for("tenant.maintenance"))

    return render_template("maintenance.html", complaints=_fetch_complaints(db))


@tenant_bp.route("/payments", methods=["GET", "POST"])
@role_required("tenant")
def payments():
    db = get_admin_client()
    payment_bucket = get_payment_bucket()
    user = current_user()
    tenancy = get_tenant_active_tenancy(db, user.get("tenant_id", ""))
    if not tenancy:
        flash("Kamu belum memiliki kontrak kamar aktif.", "error")
        return redirect(url_for("tenant.dashboard"))

    if request.method == "POST":
        file = request.files.get("proof")
        invoice_id = (request.form.get("invoice_id") or "").strip()
        amount_raw = (request.form.get("amount") or "").strip()

        if not file or not file.filename:
            flash("Pilih file bukti pembayaran (gambar atau PDF).", "error")
            return redirect(url_for("tenant.payments"))

        try:
            ext, content_type = validate_proof_file(file.stream, file.filename)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("tenant.payments"))

        amount = None
        if invoice_id:
            try:
                existing_invoices = (
                    db.table("invoices")
                    .select("id, status")
                    .eq("id", invoice_id)
                    .eq("tenancy_id", tenancy["id"])
                    .limit(1)
                    .execute()
                    .data
                    or []
                )
            except Exception:
                current_app.logger.exception("Gagal memvalidasi invoice %s", invoice_id)
                flash("Gagal memeriksa data tagihan. Silakan coba lagi.", "error")
                return redirect(url_for("tenant.payments"))

            if not existing_invoices:
                flash("Tagihan tidak ditemukan.", "error")
                return redirect(url_for("tenant.payments"))
            if existing_invoices[0].get("status") == "paid":
                flash("Tagihan yang sudah lunas tidak dapat diubah.", "error")
                return redirect(url_for("tenant.payments"))
        else:
            room_price = (tenancy.get("rooms") or {}).get("price") or 0
            try:
                amount = (
                    parse_finite_float(amount_raw, min_value=0.0, strictly_greater=True)
                    if amount_raw
                    else parse_finite_float(str(room_price), min_value=0.0, strictly_greater=True)
                )
            except (TypeError, ValueError):
                flash("Nominal transfer harus berupa angka valid lebih dari 0.", "error")
                return redirect(url_for("tenant.payments"))

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        object_path = f"{tenancy['id']}/{timestamp}_{uuid.uuid4().hex[:8]}{ext}"
        try:
            content = file.read()
            db.storage.from_(payment_bucket).upload(
                object_path,
                content,
                {"content-type": content_type, "upsert": "false"},
            )

            if invoice_id:
                updated = (
                    db.table("invoices")
                    .update({"proof_path": object_path, "status": "pending"})
                    .eq("id", invoice_id)
                    .eq("tenancy_id", tenancy["id"])
                    .neq("status", "paid")
                    .execute()
                    .data
                    or []
                )
                if not updated:
                    flash("Tagihan tidak dapat diperbarui karena sudah lunas.", "error")
                    return redirect(url_for("tenant.payments"))
            else:
                db.table("invoices").insert(
                    {
                        "tenancy_id": tenancy["id"],
                        "amount": amount,
                        "due_date": date.today().isoformat(),
                        "status": "pending",
                        "proof_path": object_path,
                    }
                ).execute()

            flash(
                "Bukti pembayaran berhasil diupload. Menunggu verifikasi pemilik.",
                "success",
            )
        except Exception:
            current_app.logger.exception(
                "Gagal mengupload bukti pembayaran untuk tenancy %s", tenancy["id"]
            )
            flash("Gagal upload bukti pembayaran. Silakan coba lagi.", "error")
        return redirect(url_for("tenant.payments"))

    invoices = (
        db.table("invoices")
        .select("*")
        .eq("tenancy_id", tenancy["id"])
        .order("due_date", desc=True)
        .execute()
        .data
        or []
    )
    return render_template("payments.html", invoices=invoices, tenancy=tenancy)


@tenant_bp.route("/change-password", methods=["POST"])
@role_required("tenant")
def change_password():
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    if not current_password or not new_password or not confirm_password:
        flash("Semua kolom password wajib diisi.", "error")
        return redirect(url_for("tenant.dashboard"))

    if len(new_password) < MIN_PASSWORD_LENGTH:
        flash(f"Password baru minimal {MIN_PASSWORD_LENGTH} karakter.", "error")
        return redirect(url_for("tenant.dashboard"))

    if new_password != confirm_password:
        flash("Konfirmasi password baru tidak cocok.", "error")
        return redirect(url_for("tenant.dashboard"))

    user = current_user() or {}
    email = user.get("email")
    auth_user_id = user.get("id")
    if not email or not auth_user_id:
        flash("Sesi tidak valid. Silakan login kembali.", "error")
        return redirect(url_for("auth.login_tenant"))

    try:
        auth_res = get_auth_client().auth.sign_in_with_password(
            {"email": email, "password": current_password}
        )
        if not getattr(auth_res, "user", None):
            flash("Password saat ini salah.", "error")
            return redirect(url_for("tenant.dashboard"))
    except Exception:
        flash("Password saat ini salah.", "error")
        return redirect(url_for("tenant.dashboard"))

    try:
        get_admin_client().auth.admin.update_user_by_id(
            auth_user_id, {"password": new_password}
        )
        flash("Password akun berhasil diperbarui.", "success")
    except Exception:
        current_app.logger.exception("Gagal memperbarui password penghuni %s", auth_user_id)
        flash("Gagal memperbarui password. Silakan coba lagi.", "error")

    return redirect(url_for("tenant.dashboard"))
