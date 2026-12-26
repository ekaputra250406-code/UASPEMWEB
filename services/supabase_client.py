import os

from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()

_supabase_admin: Client | None = None
_supabase_auth: Client | None = None


def _require_env(name: str) -> str:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise RuntimeError(f"{name} belum diatur di environment/.env")
    return value


def get_admin_client() -> Client:
    """Kembalikan singleton client Supabase (service role, bypass RLS)."""
    global _supabase_admin
    if _supabase_admin is None:
        url = _require_env("SUPABASE_URL")
        service_key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("SUPABASE_ANON_KEY")
            or ""
        ).strip()
        if not service_key:
            raise RuntimeError("SUPABASE_SERVICE_ROLE_KEY belum diatur di environment/.env")
        _supabase_admin = create_client(url, service_key)
    return _supabase_admin


def get_auth_client() -> Client:
    """Kembalikan singleton client Supabase (anon key) untuk autentikasi user."""
    global _supabase_auth
    if _supabase_auth is None:
        url = _require_env("SUPABASE_URL")
        anon_key = _require_env("SUPABASE_ANON_KEY")
        _supabase_auth = create_client(url, anon_key)
    return _supabase_auth


def __getattr__(name: str):
    if name in ("supabase_admin", "supabase_client"):
        return get_admin_client()
    if name == "supabase_auth":
        return get_auth_client()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
