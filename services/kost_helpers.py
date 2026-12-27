import os
import re
from urllib.parse import quote

from supabase import Client


def get_payment_bucket() -> str:
    return (os.getenv("SUPABASE_PAYMENT_BUCKET") or "payment-proofs").strip()


def get_room_photos_bucket() -> str:
    return (os.getenv("SUPABASE_ROOM_PHOTOS_BUCKET") or "room-photos").strip()


def get_owner_wa_default() -> str:
    return re.sub(r"\D", "", os.getenv("OWNER_WA_NUMBER") or "6281234567890")


def normalize_wa(phone: str | None) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        return get_owner_wa_default()
    if digits.startswith("0"):
        return "62" + digits[1:]
    return digits


def build_wa_link(phone: str | None, text: str) -> str:
    target = normalize_wa(phone)
    return f"https://wa.me/{target}?text={quote(text)}"


def fetch_owner_phone(db: Client) -> str:
    try:
        rows = db.table("owners").select("phone").limit(1).execute().data or []
        if rows and rows[0].get("phone"):
            return normalize_wa(rows[0]["phone"])
    except Exception:
        pass
    return get_owner_wa_default()


def hydrate_tenancies(db: Client, tenancies: list[dict]) -> list[dict]:
    """Lengkapi daftar tenancies dengan data relasi tenants dan rooms."""
    tenant_ids = [t["tenant_id"] for t in tenancies if t.get("tenant_id")]
    room_ids = [t["room_id"] for t in tenancies if t.get("room_id")]

    tenants_map = {}
    if tenant_ids:
        t_rows = (
            db.table("tenants")
            .select("id, full_name, email, phone, status")
            .in_("id", tenant_ids)
            .execute()
            .data
            or []
        )
        tenants_map = {r["id"]: r for r in t_rows}

    rooms_map = {}
    if room_ids:
        r_rows = (
            db.table("rooms")
            .select("id, name, category, price, status, notes")
            .in_("id", room_ids)
            .execute()
            .data
            or []
        )
        rooms_map = {r["id"]: r for r in r_rows}

    hydrated = []
    for t in tenancies:
        item = dict(t)
        item["tenants"] = tenants_map.get(t.get("tenant_id")) or {}
        item["rooms"] = rooms_map.get(t.get("room_id")) or {}
        hydrated.append(item)
    return hydrated


def get_tenant_active_tenancy(db: Client, tenant_id: str) -> dict | None:
    rows = (
        db.table("tenancies")
        .select("*")
        .eq("tenant_id", tenant_id)
        .eq("status", "active")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    return hydrate_tenancies(db, rows)[0]
