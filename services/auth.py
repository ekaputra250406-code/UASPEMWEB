from functools import wraps

from flask import flash, redirect, session, url_for


def current_user() -> dict | None:
    user = session.get("user")
    if not isinstance(user, dict) or not user.get("role"):
        return None
    return user


def role_required(expected_role: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                login_ep = "auth.login_tenant" if expected_role == "tenant" else "auth.login_owner"
                flash("Silakan login terlebih dahulu.", "error")
                return redirect(url_for(login_ep))
            if user.get("role") != expected_role:
                flash("Akses tidak diizinkan untuk peran ini.", "error")
                if user.get("role") == "tenant":
                    return redirect(url_for("tenant.dashboard"))
                return redirect(url_for("owner.dashboard"))
            return fn(*args, **kwargs)

        return wrapper

    return decorator
