"""Integrasi Zernio (publish TikTok/YouTube) + tautan file publik sementara.

Tautan publik: token acak sekali pakai memetakan ke tepat satu file di dalam
folder output. Dipakai Zernio untuk mengunduh media (API mereka tidak menerima
unggahan file besar), jadi route /pub/{token} di web.py harus bisa diakses
tanpa login — keamanannya dari token acak 43 karakter + kedaluwarsa 60 menit.
"""
import os
import secrets
import time
from pathlib import Path

import httpx
from fastapi import HTTPException

import config
import db
import pipeline

API_BASE = "https://zernio.com/api"
PUBLIC_BASE = os.environ.get("KLIPKU_PUBLIC_BASE", "https://ngeklip.urayfazli.site").rstrip("/")
TOKEN_TTL_S = 60 * 60  # 60 menit

_pub_tokens: dict[str, tuple[Path, float]] = {}


def output_root() -> Path:
    return Path(pipeline.output_root()).resolve()


def _inside_output(path: Path) -> Path:
    root = output_root()
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise HTTPException(400, "File di luar folder output")
    if not resolved.is_file():
        raise HTTPException(404, "file tidak ada")
    return resolved


def resolve_clip(body) -> Path:
    """Selesaikan identifier klip -> path file, sama seperti route unduh:
    clip_id lewat tabel clips (output_path); atau session_id + nama file di
    folder output sesi itu; atau path relatif di dalam folder output."""
    if body.clip_id:
        c = db.one("SELECT output_path FROM clips WHERE id=?", (body.clip_id,))
        if not c or not c["output_path"]:
            raise HTTPException(404, "klip tidak ditemukan")
        return _inside_output(Path(c["output_path"]))
    if body.session_id and body.file:
        s = db.one("SELECT output_dir FROM sessions WHERE id=?", (body.session_id,))
        if not s or not s["output_dir"]:
            raise HTTPException(404, "sesi tidak ditemukan")
        name = Path(str(body.file).replace("\\", "/")).name
        return _inside_output(Path(s["output_dir"]) / name)
    if body.file:
        rel = Path(str(body.file).replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts:
            raise HTTPException(400, "path file tidak valid")
        return _inside_output(output_root() / rel)
    raise HTTPException(400, "clip_id (atau session_id + file) wajib diisi")


def mint_pub_token(path: Path) -> tuple[str, float]:
    resolved = _inside_output(path)
    now = time.time()
    for tok in [t for t, (_, exp) in _pub_tokens.items() if exp <= now]:
        _pub_tokens.pop(tok, None)
    token = secrets.token_urlsafe(32)  # 43 karakter
    expires = now + TOKEN_TTL_S
    _pub_tokens[token] = (resolved, expires)
    return token, expires


def pub_url(path: Path) -> tuple[str, float]:
    token, expires = mint_pub_token(path)
    return f"{PUBLIC_BASE}/pub/{token}", expires


def resolve_pub_token(token: str) -> Path | None:
    item = _pub_tokens.get(token or "")
    if not item:
        return None
    path, expires = item
    if expires <= time.time():
        _pub_tokens.pop(token, None)
        return None
    if not path.is_file():
        return None
    return path


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "Accept": "application/json",
            "User-Agent": config.API_USER_AGENT}


def _fail(resp: httpx.Response, aksi: str):
    detail = ""
    try:
        data = resp.json()
        err = data.get("error") or data.get("message") or data.get("detail")
        detail = (err.get("message") if isinstance(err, dict) else str(err or "")).strip()
    except Exception:  # noqa: BLE001
        detail = (resp.text or "").strip()[:160]
    raise HTTPException(502, f"Zernio menolak {aksi} (HTTP {resp.status_code}){': ' + detail if detail else ''}")


def accounts(key: str) -> list[dict]:
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(f"{API_BASE}/v1/accounts", headers=_headers(key))
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Tidak bisa menghubungi Zernio: {exc}") from exc
    if resp.status_code != 200:
        _fail(resp, "permintaan daftar akun")
    return resp.json().get("accounts") or []


def create_post(key: str, payload: dict) -> dict:
    try:
        with httpx.Client(timeout=120) as client:
            resp = client.post(f"{API_BASE}/v1/posts", headers=_headers(key), json=payload)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Tidak bisa menghubungi Zernio: {exc}") from exc
    if resp.status_code not in (200, 201):
        _fail(resp, "pembuatan post")
    return resp.json()


def get_post(key: str, post_id: str) -> dict:
    try:
        with httpx.Client(timeout=30) as client:
            resp = client.get(f"{API_BASE}/v1/posts/{post_id}", headers=_headers(key))
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Tidak bisa menghubungi Zernio: {exc}") from exc
    if resp.status_code != 200:
        _fail(resp, "permintaan status post")
    data = resp.json()
    return data.get("post") or data
