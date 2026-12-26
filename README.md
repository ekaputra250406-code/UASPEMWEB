# Aplikasi Manajemen Kost (UASPEMWEB)

Aplikasi web manajemen kost berbasis **Flask** (modular dengan Blueprint) dan **Supabase** (Auth, PostgreSQL/PostgREST, dan Storage) dengan tampilan **Jinja2 + Tailwind CSS**.

---

## Fitur Utama

### Panel Pemilik (`/owner/*`)
- **Dashboard**: Ringkasan kamar terisi/kosong secara real-time, pemasukan lunas, pengeluaran, dan laba bersih.
- **Kamar & Kategori**: Tambah dan perbarui data kamar (`biasa` / `eksklusif`), harga, status (`available` / `occupied` / `maintenance`), serta catatan fasilitas.
- **Check-in & Akun**: Proses check-in penghuni baru dengan validasi kamar `available`, pembuatan akun Supabase Auth otomatis, kontrak sewa (`tenancies`), tagihan awal (`invoices`), dan tampilan password awal sekali pakai (tidak disimpan di cookie session).
- **Daftar Penghuni**: Pantau kontrak penghuni aktif dan riwayat jatuh tempo.
- **Komplain Anonim**: Lihat laporan kerusakan/keluhan, tandai selesai, dan bersihkan komplain yang sudah selesai.
- **Tagihan & Bukti**: Verifikasi bukti pembayaran melalui *signed URL* (berlaku 5 menit / 300 detik) dan kirim pengingat tagihan via tautan WhatsApp.

### Panel Penghuni (`/tenant/*`)
- **Dashboard**: Ringkasan kamar aktif, jumlah kamar kosong, dan riwayat tagihan pribadi.
- **Kamar (Read-only)**: Lihat daftar kamar dan hubungi pemilik via WhatsApp untuk pemesanan.
- **Komplain Anonim**: Kirim laporan kerusakan atau keluhan tanpa menyimpan identitas akun (dilengkapi *rate limiting*).
- **Bayar & Bukti**: Upload bukti pembayaran (PNG, JPG, JPEG, WEBP, atau PDF, maksimal 5 MB) yang divalidasi berdasarkan *magic bytes* file.

---

## Struktur Proyek

```text
UASPEMWEB/
├── api/
│   └── index.py              # Entry point Vercel serverless
├── routes/
│   ├── auth.py               # Blueprint auth (/, /login/owner, /login/tenant, /logout)
│   ├── owner.py              # Blueprint owner (/owner/*)
│   └── tenant.py             # Blueprint tenant (/tenant/*)
├── services/
│   ├── supabase_client.py    # Singleton client Supabase (admin & auth)
│   ├── auth.py               # Helper session & RBAC (@role_required)
│   ├── kost_helpers.py       # Helper WhatsApp, hydrate tenancies, dll.
│   └── security.py           # Rate limiter, validasi angka & magic bytes file
├── templates/                # Template HTML Jinja2 (Tailwind CDN)
├── app.py                    # App factory, CSRF, security headers, registrasi Blueprint
├── requirements.txt          # Dependensi Python
├── vercel.json               # Konfigurasi routing Vercel
└── .env.example              # Contoh variabel environment (tanpa kunci rahasia)
```

---

## Prasyarat

- **Python 3.10+** (disarankan Python 3.11+)
- **Git**
- Project **Supabase** yang sudah memiliki:
  - Tabel: `owners`, `tenants`, `rooms`, `tenancies`, `invoices`, `expenses`, `complaints`
  - Storage bucket: `payment-proofs` (atau sesuai `SUPABASE_PAYMENT_BUCKET`)
  - Akun user pemilik/penghuni yang terdaftar di Supabase Auth dan tabel `owners` / `tenants` (status `active`)

---

## Panduan Instalasi & Menjalankan Lokal

### 1. Clone Repositori
```bash
git clone https://github.com/ekaputra250406-code/UASPEMWEB.git
cd UASPEMWEB
```

### 2. Buat & Aktifkan Virtual Environment (`.venv`)

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Windows (Command Prompt / CMD):**
```cmd
python -m venv .venv
.venv\Scripts\activate.bat
```

### 3. Install Dependensi
Pastikan `.venv` sudah aktif, lalu jalankan:
```bash
pip install -r requirements.txt
```

### 4. Konfigurasi File `.env`
Salin file `.env.example` menjadi `.env`, lalu isi nilainya dengan kredensial project Supabase tim Anda.

**Linux / macOS:**
```bash
cp .env.example .env
```

**Windows (PowerShell / CMD):**
```powershell
copy .env.example .env
```

Buka `.env` dan isi variabel berikut:

| Variabel | Keterangan |
| :--- | :--- |
| `FLASK_SECRET_KEY` | Kunci rahasia Flask untuk session & CSRF. Generate dengan `python -c "import secrets; print(secrets.token_hex(32))"`. **Wajib diisi** pada mode production/Vercel. |
| `FLASK_ENV` | Set `development` untuk lokal, atau `production` saat deployment. |
| `MAX_CONTENT_LENGTH` | Batas maksimal ukuran file upload dalam byte (default `5242880` = 5 MB). |
| `SUPABASE_URL` | URL project Supabase (`Dashboard → Project Settings → API`). |
| `SUPABASE_ANON_KEY` | Publishable/anon key Supabase (dipakai khusus untuk autentikasi login). |
| `SUPABASE_SERVICE_ROLE_KEY` | Service role key Supabase (dipakai backend untuk CRUD & pembuatan akun; **jangan pernah** dibagikan ke frontend/repo publik). |
| `SUPABASE_PAYMENT_BUCKET` | Nama bucket Supabase Storage untuk bukti bayar (default: `payment-proofs`). |
| `OWNER_WA_NUMBER` | Nomor WhatsApp default pemilik kost (format internasional tanpa `+`, contoh: `6281234567890`). |

> **Penting:** File `.env` sudah masuk `.gitignore`. **Jangan pernah** meng-commit `.env`, folder `.venv/`, atau kunci `SUPABASE_SERVICE_ROLE_KEY` ke Git.

### 5. Jalankan Server Lokal
```bash
python app.py
```

Atau menggunakan Flask CLI:
```bash
flask --app app run --host 127.0.0.1 --port 5000
```

Buka browser dan akses:
- Halaman utama (redirect ke login pemilik): `http://127.0.0.1:5000`
- Login Pemilik Kost: `http://127.0.0.1:5000/login/owner`
- Login Penghuni Kost: `http://127.0.0.1:5000/login/tenant`

---

## Catatan Keamanan & Pengujian

- Semua form `POST` dilindungi `CSRFProtect`.
- Session cookie dikonfigurasi `HttpOnly`, `SameSite=Lax`, dan `Secure` di production (`FLASK_ENV=production` atau `VERCEL=1`).
- Hanya akun di tabel `tenants` dengan `status = 'active'` yang dapat login sebagai penghuni.
- Upload bukti bayar memvalidasi ekstensi dan *magic bytes* file (PNG, JPG, JPEG, WEBP, PDF) serta tidak dapat menimpa invoice yang sudah berstatus `paid`.
- *Rate limiting* login dan pengiriman komplain anonim berjalan di memori per instance; untuk deployment multi-instance berskala besar, disarankan menggunakan Redis/edge rate limiting.
- *Security headers* (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, dan `Strict-Transport-Security` di production) diterapkan otomatis lewat `app.py`.

---

## Deployment Vercel

Konfigurasi Vercel sudah tersedia di `vercel.json` yang mengarahkan semua request ke `api/index.py`. Sebelum deploy, pastikan seluruh variabel environment di atas (terutama `FLASK_SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, dan `SUPABASE_SERVICE_ROLE_KEY`) sudah ditambahkan di **Project Settings → Environment Variables** pada Vercel.
