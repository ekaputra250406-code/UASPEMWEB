import math
import os
import threading
import time
from collections import defaultdict, deque
from typing import BinaryIO

from flask import request

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)

_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}
_ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
_MAX_HEADER_BYTES = 16


def get_client_ip() -> str:
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return forwarded or (request.remote_addr or "unknown")


def check_rate_limit(bucket: str, key: str, limit: int, window_seconds: int) -> bool:
    """Sliding-window rate limiter di memori (untuk single process / warm instance)."""
    now = time.monotonic()
    cutoff = now - window_seconds
    full_key = f"{bucket}:{key}"
    with _RATE_LOCK:
        hits = _RATE_BUCKETS[full_key]
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


def reset_rate_limits() -> None:
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def parse_finite_float(
    raw: str | None,
    *,
    min_value: float = 0.0,
    strictly_greater: bool = False,
) -> float:
    """Parse string numerik menjadi float finite dan validasi batas bawah."""
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("Nilai harus berupa angka valid.")
    if strictly_greater and value <= min_value:
        raise ValueError(f"Nilai harus lebih besar dari {min_value}.")
    if not strictly_greater and value < min_value:
        raise ValueError(f"Nilai tidak boleh kurang dari {min_value}.")
    return value


def _detect_proof_mime(header: bytes) -> tuple[str, str] | None:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ".webp", "image/webp"
    if header.startswith(b"%PDF-"):
        return ".pdf", "application/pdf"
    return None


def validate_proof_file(stream: BinaryIO, filename: str) -> tuple[str, str]:
    """Validasi ekstensi dan magic bytes file bukti pembayaran.

    Mengembalikan tuple (ekstensi_aman, content_type_terverifikasi).
    """
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValueError("Format file harus PNG, JPG, JPEG, WEBP, atau PDF.")

    header = stream.read(_MAX_HEADER_BYTES)
    stream.seek(0)
    detected = _detect_proof_mime(header)
    if not detected:
        raise ValueError("Isi file tidak sesuai format gambar atau PDF yang valid.")

    canonical_ext, content_type = detected
    # Samakan .jpeg dengan signature .jpg agar tidak menolak file JPEG sah.
    ext_matches = ext == canonical_ext or (ext == ".jpeg" and canonical_ext == ".jpg")
    if not ext_matches:
        raise ValueError("Ekstensi file tidak cocok dengan isi file.")

    return canonical_ext, content_type


def validate_image_file(stream: BinaryIO, filename: str) -> tuple[str, str]:
    """Validasi ekstensi dan magic bytes file gambar (PNG, JPG, JPEG, WEBP).

    Mengembalikan tuple (ekstensi_aman, content_type_terverifikasi).
    """
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Format foto harus PNG, JPG, JPEG, atau WEBP.")

    header = stream.read(_MAX_HEADER_BYTES)
    stream.seek(0)
    detected = _detect_proof_mime(header)
    if not detected or detected[0] not in _ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Isi file tidak sesuai format gambar yang valid.")

    canonical_ext, content_type = detected
    ext_matches = ext == canonical_ext or (ext == ".jpeg" and canonical_ext == ".jpg")
    if not ext_matches:
        raise ValueError("Ekstensi foto tidak cocok dengan isi file.")

    return canonical_ext, content_type
