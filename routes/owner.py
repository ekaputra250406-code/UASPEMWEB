import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

from flask import (
    Blueprint,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from services.auth import role_required
from services.kost_helpers import (
    build_wa_link,
    get_payment_bucket,
    get_room_photos_bucket,
    hydrate_tenancies,
)
from services.security import parse_finite_float, validate_image_file
from services.supabase_client import get_admin_client

owner_bp = Blueprint("owner", __name__, url_prefix="/owner")

SIGNED_URL_TTL_SECONDS = 300
MIN_PASSWORD_LENGTH = 8
MAX_ROOM_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MB


def _upload_room_photo(db, photo_file) -> str:
    """Validasi dan unggah foto kamar ke bucket publik, kembalikan public URL."""
    ext, content_type = validate_image_file(photo_file.stream, photo_file.filename)
    content = photo_file.read()
    if len(content) > MAX_ROOM_PHOTO_BYTES:
        raise ValueError("Ukuran foto kamar maksimal 5 MB.")
    if not content:
        raise ValueError("File foto kamar kosong.")

    bucket = get_room_photos_bucket()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    object_path = f"rooms/{timestamp}_{uuid.uuid4().hex[:8]}{ext}"
    db.storage.from_(bucket).upload(
        object_path,
        content,
        {"content-type": content_type, "upsert": "false"},
    )
    public_res = db.storage.from_(bucket).get_public_url(object_path)
    if isinstance(public_res, dict):
        return public_res.get("publicUrl") or public_res.get("public_url") or ""
    return str(public_res)


@owner_bp.route("/dashboard")
@role_required("owner")
def dashboard():
    db = get_admin_client()
    rooms = db.table("rooms").select("*").order("name").execute().data or []
    active_tenancies = (
        db.table("tenancies")
        .select("*")
        .eq("status", "active")
        .execute()
        .data
        or []
    )
    active_tenancies = hydrate_tenancies(db, active_tenancies)

    active_by_room = {t["room_id"]: t for t in active_tenancies if t.get("room_id")}
    occupied_count = 0
    available_count = 0

    for r in rooms:
        t = active_by_room.get(r["id"])
        r["is_occupied_live"] = bool(t)
        r["tenant_name"] = (t.get("tenants") or {}).get("full_name") if t else None
        if r["is_occupied_live"] or r.get("status") == "occupied":
            occupied_count += 1
        elif r.get("status") == "available":
            available_count += 1

    paid_invoices = (
        db.table("invoices")
        .select("amount")
        .eq("status", "paid")
        .execute()
        .data
        or []
    )
    expenses = db.table("expenses").select("*").execute().data or []
    recent_expenses = sorted(
        expenses,
        key=lambda e: e.get("created_at") or e.get("expense_date") or "",
        reverse=True,
    )[:10]

    total_income = sum(float(i.get("amount") or 0) for i in paid_invoices)
    total_expenses = sum(float(e.get("amount") or 0) for e in expenses)
    net_profit = total_income - total_expenses

    return render_template(
        "dashboard.html",
        rooms=rooms,
        occupied_count=occupied_count,
        available_count=available_count,
        total_income=total_income,
        total_expenses=total_expenses,
        net_profit=net_profit,
        recent_expenses=recent_expenses,
    )


@owner_bp.route("/expenses", methods=["POST"])
@role_required("owner")
def create_expense():
    db = get_admin_client()
    amount_raw = (request.form.get("amount") or "").strip()
    description = (request.form.get("description") or "").strip()
    category = (request.form.get("category") or "").strip()

    try:
        amount = parse_finite_float(amount_raw, min_value=0.0, strictly_greater=True)
    except (TypeError, ValueError):
        flash("Nominal pengeluaran harus berupa angka valid lebih dari 0.", "error")
        return redirect(url_for("owner.dashboard"))

    payload: dict = {"amount": amount}
    if description:
        payload["description"] = description
    if category:
        payload["category"] = category

    try:
        db.table("expenses").insert(payload).execute()
        flash("Pengeluaran baru berhasil dicatat.", "success")
    except Exception:
        current_app.logger.exception("Gagal mencatat pengeluaran baru")
        flash("Gagal mencatat pengeluaran. Silakan coba lagi.", "error")
    return redirect(url_for("owner.dashboard"))


@owner_bp.route("/rooms", methods=["GET", "POST"])
@role_required("owner")
def rooms():
    db = get_admin_client()
    if request.method == "POST":
        action = (request.form.get("action") or "").strip()
        name = (request.form.get("name") or "").strip()
        category = (request.form.get("category") or "biasa").strip()
        status = (request.form.get("status") or "available").strip()
        notes = (request.form.get("notes") or "").strip()

        if category not in ("biasa", "eksklusif"):
            category = "biasa"
        if status not in ("available", "occupied", "maintenance"):
            status = "available"

        try:
            price = parse_finite_float(request.form.get("price") or "0", min_value=0.0)
        except (TypeError, ValueError):
            flash("Harga kamar tidak valid.", "error")
            return redirect(url_for("owner.rooms"))

        photo_file = request.files.get("photo")
        photo_url = None
        if photo_file and photo_file.filename:
            try:
                photo_url = _upload_room_photo(db, photo_file)
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("owner.rooms"))
            except Exception:
                current_app.logger.exception("Gagal mengunggah foto kamar")
                flash("Gagal mengunggah foto kamar ke storage. Silakan coba lagi.", "error")
                return redirect(url_for("owner.rooms"))

        try:
            if action == "create":
                if not name:
                    flash("Nama kamar wajib diisi.", "error")
                    return redirect(url_for("owner.rooms"))
                payload = {
                    "name": name,
                    "category": category,
                    "price": price,
                    "status": status,
                    "notes": notes or None,
                }
                if photo_url:
                    payload["photo_url"] = photo_url
                db.table("rooms").insert(payload).execute()
                flash("Kamar baru berhasil ditambahkan.", "success")
            elif action == "update":
                room_id = (request.form.get("room_id") or "").strip()
                if not room_id:
                    flash("ID kamar tidak ditemukan.", "error")
                    return redirect(url_for("owner.rooms"))
                payload = {
                    "name": name,
                    "category": category,
                    "price": price,
                    "status": status,
                    "notes": notes or None,
                }
                if photo_url:
                    payload["photo_url"] = photo_url
                db.table("rooms").update(payload).eq("id", room_id).execute()
                flash("Data kamar berhasil diperbarui.", "success")
        except Exception:
            current_app.logger.exception("Gagal menyimpan data kamar (action=%s)", action)
            flash("Gagal menyimpan data kamar. Silakan coba lagi.", "error")
        return redirect(url_for("owner.rooms"))

    room_rows = db.table("rooms").select("*").order("name").execute().data or []
    return render_template("rooms.html", rooms=room_rows)


def _fetch_available_rooms(db) -> list[dict]:
    return (
        db.table("rooms")
        .select("*")
        .eq("status", "available")
        .order("name")
        .execute()
        .data
        or []
    )


@owner_bp.route("/checkin", methods=["GET", "POST"])
@role_required("owner")
def checkin():
    db = get_admin_client()
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        manual_password = request.form.get("password") or ""
        password = manual_password or secrets.token_urlsafe(12)
        room_id = (request.form.get("room_id") or "").strip()
        end_date = request.form.get("end_date") or (
            date.today() + timedelta(days=30)
        ).isoformat()
        emergency_contact = (request.form.get("emergency_contact") or "").strip()
        payment_status = request.form.get("payment_status") or "unpaid"

        if not full_name or not email or not room_id:
            flash("Nama, email, dan kamar wajib diisi.", "error")
            return redirect(url_for("owner.checkin"))

        if manual_password and len(manual_password) < MIN_PASSWORD_LENGTH:
            flash(f"Password awal minimal {MIN_PASSWORD_LENGTH} karakter.", "error")
            return redirect(url_for("owner.checkin"))

        room_claimed = False
        try:
            room_rows = (
                db.table("rooms")
                .select("id, name, price, status")
                .eq("id", room_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if not room_rows:
                flash("Kamar tidak ditemukan.", "error")
                return redirect(url_for("owner.checkin"))
            room = room_rows[0]
            if room.get("status") != "available":
                flash("Kamar sudah tidak tersedia untuk check-in.", "error")
                return redirect(url_for("owner.checkin"))

            amount_raw = (request.form.get("amount") or "").strip()
            deposit_raw = (request.form.get("deposit") or "").strip()
            try:
                amount = (
                    parse_finite_float(amount_raw, min_value=0.0)
                    if amount_raw
                    else parse_finite_float(str(room.get("price") or 0), min_value=0.0)
                )
                deposit = (
                    parse_finite_float(deposit_raw, min_value=0.0)
                    if deposit_raw
                    else 0.0
                )
            except (TypeError, ValueError):
                flash("Nominal tagihan dan deposit harus berupa angka valid (>= 0).", "error")
                return redirect(url_for("owner.checkin"))

            # Klaim kamar secara kondisional sebelum membuat akun untuk mencegah double-booking.
            claimed = (
                db.table("rooms")
                .update({"status": "occupied"})
                .eq("id", room_id)
                .eq("status", "available")
                .execute()
                .data
                or []
            )
            if not claimed:
                flash("Kamar sudah tidak tersedia untuk check-in.", "error")
                return redirect(url_for("owner.checkin"))
            room_claimed = True

            try:
                created = db.auth.admin.create_user(
                    {
                        "email": email,
                        "password": password,
                        "email_confirm": True,
                        "user_metadata": {"full_name": full_name, "role": "tenant"},
                    }
                )
                auth_user_id = getattr(getattr(created, "user", None), "id", None)
                if not auth_user_id:
                    raise RuntimeError("Respons create_user tidak mengembalikan user id.")
            except Exception:
                current_app.logger.exception("Gagal membuat akun auth penghuni untuk email=%s", email)
                db.table("rooms").update({"status": "available"}).eq("id", room_id).execute()
                flash("Gagal membuat akun login penghuni. Pastikan email belum terdaftar.", "error")
                return redirect(url_for("owner.checkin"))

            tenant_rows = (
                db.table("tenants")
                .select("id")
                .eq("email", email)
                .limit(1)
                .execute()
                .data
                or []
            )
            if tenant_rows:
                tenant_id = tenant_rows[0]["id"]
                db.table("tenants").update(
                    {
                        "full_name": full_name,
                        "phone": phone or None,
                        "auth_user_id": auth_user_id,
                        "status": "active",
                    }
                ).eq("id", tenant_id).execute()
            else:
                inserted_tenant = (
                    db.table("tenants")
                    .insert(
                        {
                            "auth_user_id": auth_user_id,
                            "email": email,
                            "full_name": full_name,
                            "phone": phone or None,
                            "status": "active",
                        }
                    )
                    .execute()
                    .data
                )
                tenant_id = inserted_tenant[0]["id"]

            inserted_tenancy = (
                db.table("tenancies")
                .insert(
                    {
                        "room_id": room_id,
                        "tenant_id": tenant_id,
                        "duration_type": "monthly",
                        "deposit_amount": deposit,
                        "emergency_contact": emergency_contact or None,
                        "end_date": end_date,
                        "status": "active",
                    }
                )
                .execute()
                .data
            )
            tenancy_id = inserted_tenancy[0]["id"]

            db.table("invoices").insert(
                {
                    "tenancy_id": tenancy_id,
                    "amount": amount,
                    "due_date": end_date,
                    "status": "paid" if payment_status == "paid" else "unpaid",
                }
            ).execute()

            # Tampilkan password awal sekali saja di response HTML (no-store),
            # bukan di flash() agar tidak tersimpan di cookie session.
            created_account = {
                "full_name": full_name,
                "email": email,
                "room_name": room["name"],
                "password": password,
            }
            response = make_response(
                render_template(
                    "checkin.html",
                    rooms=_fetch_available_rooms(db),
                    created_account=created_account,
                )
            )
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception:
            if room_claimed:
                try:
                    db.table("rooms").update({"status": "available"}).eq("id", room_id).execute()
                except Exception:
                    current_app.logger.exception("Gagal mengembalikan status kamar %s", room_id)
            current_app.logger.exception("Gagal memproses check-in untuk kamar %s", room_id)
            flash("Gagal memproses check-in. Silakan coba lagi.", "error")
            return redirect(url_for("owner.checkin"))

    return render_template("checkin.html", rooms=_fetch_available_rooms(db))


def _fetch_tenancies(db) -> list[dict]:
    tenancies = (
        db.table("tenancies")
        .select("*")
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    return hydrate_tenancies(db, tenancies)


@owner_bp.route("/tenants")
@role_required("owner")
def tenants():
    db = get_admin_client()
    return render_template("tenants.html", tenancies=_fetch_tenancies(db))


@owner_bp.route("/tenants/<tenancy_id>/reset-password", methods=["POST"])
@role_required("owner")
def reset_tenant_password(tenancy_id: str):
    try:
        uuid.UUID(tenancy_id)
    except ValueError:
        flash("ID kontrak penghuni tidak valid.", "error")
        return redirect(url_for("owner.tenants"))

    db = get_admin_client()
    try:
        rows = (
            db.table("tenancies")
            .select("id, tenant_id, room_id, status")
            .eq("id", tenancy_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            flash("Data kontrak penghuni tidak ditemukan.", "error")
            return redirect(url_for("owner.tenants"))

        tenancy = rows[0]
        if tenancy.get("status") != "active":
            flash("Hanya kontrak penghuni aktif yang dapat direset password-nya.", "error")
            return redirect(url_for("owner.tenants"))

        tenant_id = tenancy.get("tenant_id")
        if not tenant_id:
            flash("Data penghuni tidak terhubung dengan kontrak ini.", "error")
            return redirect(url_for("owner.tenants"))

        tenant_rows = (
            db.table("tenants")
            .select("id, auth_user_id, email, full_name, status")
            .eq("id", tenant_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not tenant_rows:
            flash("Akun penghuni tidak ditemukan.", "error")
            return redirect(url_for("owner.tenants"))

        tenant = tenant_rows[0]
        auth_user_id = tenant.get("auth_user_id")
        if not auth_user_id:
            flash("Penghuni ini belum memiliki akun login (auth_user_id kosong).", "error")
            return redirect(url_for("owner.tenants"))

        new_password = secrets.token_urlsafe(12)
        db.auth.admin.update_user_by_id(auth_user_id, {"password": new_password})

        reset_account = {
            "full_name": tenant.get("full_name") or "-",
            "email": tenant.get("email") or "-",
            "password": new_password,
        }
        response = make_response(
            render_template(
                "tenants.html",
                tenancies=_fetch_tenancies(db),
                reset_account=reset_account,
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return response
    except Exception:
        current_app.logger.exception("Gagal mereset password penghuni untuk kontrak %s", tenancy_id)
        flash("Gagal mereset password penghuni. Silakan coba lagi.", "error")
        return redirect(url_for("owner.tenants"))


@owner_bp.route("/tenants/<tenancy_id>/checkout", methods=["POST"])
@role_required("owner")
def checkout_tenant(tenancy_id: str):
    db = get_admin_client()
    try:
        rows = (
            db.table("tenancies")
            .select("id, room_id, tenant_id, status")
            .eq("id", tenancy_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            flash("Data kontrak penghuni tidak ditemukan.", "error")
            return redirect(url_for("owner.tenants"))

        tenancy = rows[0]
        if tenancy.get("status") != "active":
            flash("Kontrak penghuni ini sudah tidak aktif.", "error")
            return redirect(url_for("owner.tenants"))

        db.table("tenancies").update({"status": "ended"}).eq("id", tenancy_id).execute()
        if tenancy.get("tenant_id"):
            db.table("tenants").update({"status": "inactive"}).eq(
                "id", tenancy["tenant_id"]
            ).execute()
        if tenancy.get("room_id"):
            db.table("rooms").update({"status": "available"}).eq(
                "id", tenancy["room_id"]
            ).execute()

        flash("Check-out berhasil. Kontrak diakhiri dan kamar kembali tersedia.", "success")
    except Exception:
        current_app.logger.exception("Gagal memproses check-out kontrak %s", tenancy_id)
        flash("Gagal memproses check-out penghuni. Silakan coba lagi.", "error")
    return redirect(url_for("owner.tenants"))


@owner_bp.route("/maintenance")
@role_required("owner")
def maintenance():
    db = get_admin_client()
    complaints = (
        db.table("complaints")
        .select("*")
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    return render_template("maintenance.html", complaints=complaints)


@owner_bp.route("/maintenance/<complaint_id>/resolve", methods=["POST"])
@role_required("owner")
def resolve_complaint(complaint_id: str):
    db = get_admin_client()
    try:
        db.table("complaints").update({"status": "resolved"}).eq(
            "id", complaint_id
        ).execute()
        flash("Komplain ditandai selesai.", "success")
    except Exception:
        current_app.logger.exception("Gagal memperbarui komplain %s", complaint_id)
        flash("Gagal memperbarui komplain. Silakan coba lagi.", "error")
    return redirect(url_for("owner.maintenance"))


@owner_bp.route("/maintenance/clear-resolved", methods=["POST"])
@role_required("owner")
def clear_resolved_complaints():
    db = get_admin_client()
    try:
        db.table("complaints").delete().eq("status", "resolved").execute()
        flash("Semua komplain yang sudah selesai telah dibersihkan.", "success")
    except Exception:
        current_app.logger.exception("Gagal membersihkan komplain selesai")
        flash("Gagal membersihkan komplain. Silakan coba lagi.", "error")
    return redirect(url_for("owner.maintenance"))


@owner_bp.route("/payments")
@role_required("owner")
def payments():
    db = get_admin_client()
    payment_bucket = get_payment_bucket()
    invoices = (
        db.table("invoices")
        .select("*")
        .order("due_date", desc=True)
        .execute()
        .data
        or []
    )
    tenancy_ids = [i["tenancy_id"] for i in invoices if i.get("tenancy_id")]
    tenancies = []
    if tenancy_ids:
        t_rows = (
            db.table("tenancies")
            .select("*")
            .in_("id", tenancy_ids)
            .execute()
            .data
            or []
        )
        tenancies = hydrate_tenancies(db, t_rows)
    tenancy_map = {t["id"]: t for t in tenancies}

    enriched = []
    for inv in invoices:
        item = dict(inv)
        t = tenancy_map.get(inv.get("tenancy_id")) or {}
        item["tenancies"] = t
        tenant = t.get("tenants") or {}
        room = t.get("rooms") or {}

        proof_url = None
        if inv.get("proof_path"):
            try:
                signed = db.storage.from_(payment_bucket).create_signed_url(
                    inv["proof_path"], SIGNED_URL_TTL_SECONDS
                )
                proof_url = signed.get("signedURL") or signed.get("signed_url")
            except Exception:
                current_app.logger.exception("Gagal membuat signed URL bukti bayar %s", inv.get("id"))
                proof_url = None
        item["proof_url"] = proof_url

        msg = (
            f"Halo {tenant.get('full_name') or 'Penghuni'}, pengingat tagihan kamar "
            f"{room.get('name') or '-'} sebesar Rp {float(inv.get('amount') or 0):,.0f} "
            f"jatuh tempo {inv.get('due_date') or '-'}."
        )
        item["wa_link"] = build_wa_link(tenant.get("phone"), msg)
        enriched.append(item)

    active_tenancies_raw = (
        db.table("tenancies")
        .select("*")
        .eq("status", "active")
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    active_tenancies = hydrate_tenancies(db, active_tenancies_raw)

    return render_template(
        "payments.html",
        invoices=enriched,
        active_tenancies=active_tenancies,
        default_due_date=(date.today() + timedelta(days=30)).isoformat(),
    )


@owner_bp.route("/invoices/create", methods=["POST"])
@role_required("owner")
def create_invoice():
    db = get_admin_client()
    tenancy_id = (request.form.get("tenancy_id") or "").strip()
    amount_raw = (request.form.get("amount") or "").strip()
    due_date = (request.form.get("due_date") or "").strip()

    if not tenancy_id or not due_date:
        flash("Kontrak penghuni dan tanggal jatuh tempo wajib diisi.", "error")
        return redirect(url_for("owner.payments"))

    try:
        date.fromisoformat(due_date)
    except ValueError:
        flash("Format tanggal jatuh tempo tidak valid.", "error")
        return redirect(url_for("owner.payments"))

    try:
        rows = (
            db.table("tenancies")
            .select("id, room_id, status")
            .eq("id", tenancy_id)
            .eq("status", "active")
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            flash("Kontrak penghuni tidak ditemukan atau sudah tidak aktif.", "error")
            return redirect(url_for("owner.payments"))

        hydrated = hydrate_tenancies(db, rows)[0]
        room_price = (hydrated.get("rooms") or {}).get("price") or 0
        try:
            amount = (
                parse_finite_float(amount_raw, min_value=0.0, strictly_greater=True)
                if amount_raw
                else parse_finite_float(str(room_price), min_value=0.0, strictly_greater=True)
            )
        except (TypeError, ValueError):
            flash("Nominal tagihan harus berupa angka valid lebih dari 0.", "error")
            return redirect(url_for("owner.payments"))

        db.table("invoices").insert(
            {
                "tenancy_id": tenancy_id,
                "amount": amount,
                "due_date": due_date,
                "status": "unpaid",
            }
        ).execute()
        flash("Tagihan baru berhasil diterbitkan.", "success")
    except Exception:
        current_app.logger.exception("Gagal membuat tagihan baru untuk tenancy %s", tenancy_id)
        flash("Gagal membuat tagihan baru. Silakan coba lagi.", "error")
    return redirect(url_for("owner.payments"))


@owner_bp.route("/payments/<invoice_id>/verify", methods=["POST"])
@role_required("owner")
def verify_invoice(invoice_id: str):
    db = get_admin_client()
    try:
        updated = (
            db.table("invoices")
            .update({"status": "paid"})
            .eq("id", invoice_id)
            .neq("status", "paid")
            .execute()
            .data
            or []
        )
        if not updated:
            flash("Tagihan tidak ditemukan atau sudah berstatus lunas.", "error")
        else:
            flash("Pembayaran berhasil diverifikasi (Lunas).", "success")
    except Exception:
        current_app.logger.exception("Gagal memverifikasi tagihan %s", invoice_id)
        flash("Gagal memverifikasi tagihan. Silakan coba lagi.", "error")
    return redirect(url_for("owner.payments"))
