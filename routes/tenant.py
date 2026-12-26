import os
import uuid
from datetime import date, datetime, timezone

from flask import Blueprint, flash, redirect, render_template, request, url_for

from services.auth import current_user, role_required
from services.kost_helpers import (
    build_wa_link,
    fetch_owner_phone,
    get_payment_bucket,
    get_tenant_active_tenancy,
)
from services.supabase_client import get_admin_client

tenant_bp = Blueprint("tenant", __name__, url_prefix="/tenant")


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
        except Exception as exc:
            flash(f"Gagal mengirim komplain: {exc}", "error")
        return redirect(url_for("tenant.maintenance"))

    complaints = (
        db.table("complaints")
        .select("id, category, title, status, created_at")
        .order("created_at", desc=True)
        .limit(10)
        .execute()
        .data
        or []
    )
    return render_template("maintenance.html", complaints=complaints)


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
        amount_raw = request.form.get("amount")

        if not file or not file.filename:
            flash("Pilih file screenshot bukti pembayaran.", "error")
            return redirect(url_for("tenant.payments"))

        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            flash("Format file harus PNG, JPG, JPEG, atau WEBP.", "error")
            return redirect(url_for("tenant.payments"))

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        object_path = f"{tenancy['id']}/{timestamp}_{uuid.uuid4().hex[:8]}{ext}"
        try:
            content = file.read()
            db.storage.from_(payment_bucket).upload(
                object_path,
                content,
                {"content-type": file.mimetype or "image/jpeg", "upsert": "false"},
            )

            if invoice_id:
                db.table("invoices").update(
                    {"proof_path": object_path, "status": "pending"}
                ).eq("id", invoice_id).eq("tenancy_id", tenancy["id"]).execute()
            else:
                room_price = float((tenancy.get("rooms") or {}).get("price") or 0)
                amount = float(amount_raw) if amount_raw else room_price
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
        except Exception as exc:
            flash(f"Gagal upload bukti pembayaran: {exc}", "error")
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
