# Project Context & Rules (UASPEMWEB - Aplikasi Web Kos)

## Tech Stack & Arsitektur
- **Backend**: Python, Flask 3.1.3, Flask-WTF 1.3.0 (global CSRFProtect), python-dotenv.
- **Frontend**: Jinja2 3.1.6 + Tailwind CSS via CDN (`templates/base.html`).
- **BaaS**: Supabase (`supabase==2.34.3`) untuk Auth, PostgreSQL Database (PostgREST), dan Storage bucket `payment-proofs`.
- **Deployment**: Vercel Serverless (`vercel.json` -> `api/index.py`).

## Struktur Proyek
- `app.py`: Aplikasi inti Flask (`_create_app()`), auth, RBAC (`@role_required("owner" | "tenant")`), helper (`hydrate_tenancies`, `build_wa_link`), dan seluruh route.
- `services/supabase_client.py`: Definisi client Supabase (`supabase_admin` dan `supabase_auth`).
- `templates/`: Template Jinja2 (`base.html`, `login.html`, `dashboard.html`, `rooms.html`, `checkin.html`, `tenants.html`, `maintenance.html`, `payments.html`).
- `api/index.py`: Entry point Vercel.

## Skema Database Supabase
- `owners`: `id, email, full_name, phone`
- `tenants`: `id, auth_user_id, email, full_name, phone, status`
- `rooms`: `id, name, category, price, status, notes`
- `tenancies`: `id, room_id, tenant_id, duration_type, deposit_amount, emergency_contact, end_date, status`
- `invoices`: `id, tenancy_id, amount, due_date, status, proof_path`
- `expenses`: `amount`
- `complaints`: `id, category, title, description, status, created_at`

## Aturan Pengembangan & Refactoring
1. **Proteksi CSRF**: Setiap form HTML POST di `templates/*.html` wajib menyertakan `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`.
2. **Pemisahan Client Supabase**: Gunakan `SUPABASE_ANON_KEY` hanya untuk autentikasi login (`sign_in_with_password`), dan gunakan `SUPABASE_SERVICE_ROLE_KEY` untuk operasi CRUD/admin. Saat melakukan refactoring, manfaatkan client tunggal dari `services/supabase_client.py` agar tidak menginisialisasi ulang client di setiap request.
3. **Kompatibilitas Serverless (Vercel)**: Pastikan kode tidak bergantung pada penyimpanan file lokal permanen (gunakan Supabase Storage) dan selalu gunakan `FLASK_SECRET_KEY` dari environment variable.
4. **Database**: Cek struktur tabel/kolom aktual via MCP Supabase sebelum membuat atau mengubah query di `app.py`.
5. **Keamanan**: Jangan pernah mengubah `.gitignore` untuk melacak `.env` atau menuliskan kredensial Supabase secara langsung di dalam kode.
