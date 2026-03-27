"""
Phase B smoke test — calls the live API on http://127.0.0.1:8000.
Run from repo:  cd backend && python scripts/phase_b_smoke_test.py

Creates two disposable accounts (@smoke.test), uploads a dummy encrypted blob,
lists files, OTP decrypt flow, download, delete, then admin dashboard.
Login OTP is read from the DB (simulated inbox) because /email/inbox needs a Bearer token.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import uuid
import urllib.error
import urllib.request

# Ensure backend package imports resolve
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

BASE = os.environ.get("CDEaaS_SMOKE_API", "http://127.0.0.1:8000")


def http_json(method: str, path: str, body: dict | None = None, bearer: str | None = None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"detail": raw}


def http_get_bytes(path: str, bearer: str | None = None) -> tuple[int, bytes]:
    url = BASE + path
    headers = {}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def multipart_upload(
    path: str,
    fields: dict,
    file_bytes: bytes,
    file_name: str,
    bearer: str,
):
    boundary = uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, val in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{val}\r\n"
            ).encode()
        )
    chunks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
    )
    chunks.append(file_bytes + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Authorization": f"Bearer {bearer}",
    }
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"detail": raw}


def login_otp_from_db(login_token: str) -> str | None:
    from app.database import SessionLocal
    from app.models.otp_verification import OTPVerification, OTP_ACTION_LOGIN
    from app.models.simulated_email import SimulatedEmail

    db = SessionLocal()
    try:
        rec = (
            db.query(OTPVerification)
            .filter(
                OTPVerification.login_token == login_token,
                OTPVerification.action_type == OTP_ACTION_LOGIN,
            )
            .first()
        )
        if not rec:
            return None
        msg = (
            db.query(SimulatedEmail)
            .filter(SimulatedEmail.user_id == rec.user_id)
            .order_by(SimulatedEmail.created_at.desc())
            .first()
        )
        if not msg or not msg.body:
            return None
        m = re.search(r"\b(\d{6})\b", msg.body)
        return m.group(1) if m else None
    finally:
        db.close()


def full_login(email: str, password: str) -> tuple[int, str | None, str]:
    code, login_resp = http_json("POST", "/auth/login", {"email": email, "password": password})
    if code != 200:
        return code, None, json.dumps(login_resp)[:500]
    if login_resp.get("step") != "otp_required":
        return 0, None, "expected otp_required from /auth/login"
    lt = login_resp.get("login_token")
    if not lt:
        return 0, None, "missing login_token"
    otp = login_otp_from_db(lt)
    if not otp:
        return 0, None, "could not read login OTP from DB (simulated inbox)"
    code2, verify_resp = http_json(
        "POST",
        "/auth/verify-login",
        {"login_token": lt, "otp_code": otp},
    )
    if code2 != 200 or not verify_resp.get("token"):
        return code2, None, json.dumps(verify_resp)[:500]
    return 200, verify_resp["token"], "ok"


def otp_from_inbox(bearer: str) -> str | None:
    code, data = http_json("GET", "/email/inbox", bearer=bearer)
    if code != 200 or not isinstance(data, list) or not data:
        return None
    body = data[0].get("body") or ""
    m = re.search(r"\b(\d{6})\b", body)
    return m.group(1) if m else None


def main():
    results: dict[str, str] = {}
    ts = int(time.time())
    user_email = f"pb_user_{ts}@smoke.test"
    admin_email = f"pb_admin_{ts}@smoke.test"
    password = "SmokeTest1!"

    # Register normal user
    c, reg = http_json(
        "POST",
        "/auth/register",
        {"email": user_email, "password": password, "display_name": "PB User"},
    )
    results["register_user"] = "PASS" if c == 200 else f"FAIL HTTP {c} {reg}"

    # Register future admin
    c2, reg2 = http_json(
        "POST",
        "/auth/register",
        {"email": admin_email, "password": password, "display_name": "PB Admin"},
    )
    results["register_admin_account"] = "PASS" if c2 == 200 else f"FAIL HTTP {c2} {reg2}"

    # Promote second account to admin (dev smoke only)
    if c2 == 200:
        from app.database import SessionLocal
        from app.models.user import User

        db = SessionLocal()
        try:
            u = db.query(User).filter(User.email == admin_email).first()
            if u:
                u.role = "admin"
                db.commit()
                results["promote_test_admin_db"] = "PASS"
            else:
                results["promote_test_admin_db"] = "FAIL user not found"
        finally:
            db.close()
    else:
        results["promote_test_admin_db"] = "SKIP"

    # User login + OTP
    lc, token, note = full_login(user_email, password)
    results["login_user_otp"] = "PASS" if lc == 200 and token else f"FAIL {note}"
    if token:
        # Health already verified separately; quick ping
        hc, _ = http_json("GET", "/auth/me", bearer=token)
        results["auth_me_user"] = "PASS" if hc == 200 else f"FAIL HTTP {hc}"

        blob = b"CDEaaS phase-b smoke blob"
        h = hashlib.sha256(blob).hexdigest()
        uc, up = multipart_upload(
            "/files/upload",
            {
                "original_filename": "smoke.bin",
                "iv": "00" * 16,
                "file_hash": h,
                "security_level": "enhanced",
                "encryption_algorithm": "AES-256-GCM",
                "pbkdf2_iterations": "100000",
            },
            blob,
            "smoke.bin",
            token,
        )
        file_id = up.get("file_id") if isinstance(up, dict) else None
        results["upload_encrypted"] = (
            "PASS" if uc == 200 and file_id else f"FAIL HTTP {uc} {json.dumps(up)[:300]}"
        )

        lc2, lst = http_json("GET", "/files/list", bearer=token)
        ok_list = lc2 == 200 and isinstance(lst, list) and any(
            (isinstance(x, dict) and x.get("id") == file_id) for x in lst
        )
        results["list_files"] = "PASS" if ok_list else f"FAIL HTTP {lc2}"

        if file_id:
            oc, _ = http_json(
                "POST",
                "/otp/request",
                {"file_id": file_id, "action_type": "decrypt"},
                bearer=token,
            )
            otp_d = otp_from_inbox(token) if oc == 200 else None
            results["otp_request_decrypt"] = (
                "PASS" if oc == 200 and otp_d else f"FAIL HTTP {oc} inbox_otp={otp_d}"
            )
            if otp_d:
                vc, vr = http_json(
                    "POST",
                    "/otp/verify",
                    {"file_id": file_id, "action_type": "decrypt", "otp_code": otp_d},
                    bearer=token,
                )
                results["otp_verify_decrypt"] = (
                    "PASS" if vc == 200 and vr.get("verified") else f"FAIL HTTP {vc} {vr}"
                )
            else:
                results["otp_verify_decrypt"] = "SKIP"

            dc, raw_blob = http_get_bytes(f"/files/{file_id}/download", bearer=token)
            results["download_after_otp"] = (
                "PASS" if dc == 200 and len(raw_blob) > 0 else f"FAIL HTTP {dc} bytes={len(raw_blob)}"
            )

            del_c, _ = http_json("DELETE", f"/files/{file_id}", bearer=token)
            results["delete_file"] = "PASS" if del_c == 200 else f"FAIL HTTP {del_c}"
        else:
            for key in (
                "otp_request_decrypt",
                "otp_verify_decrypt",
                "download_after_otp",
                "delete_file",
            ):
                results[key] = "SKIP"
    else:
        for key in (
            "auth_me_user",
            "upload_encrypted",
            "list_files",
            "otp_request_decrypt",
            "otp_verify_decrypt",
            "download_after_otp",
            "delete_file",
        ):
            results[key] = "SKIP"

    # Admin login + dashboard
    la, admin_token, anote = full_login(admin_email, password)
    results["login_admin_otp"] = (
        "PASS" if la == 200 and admin_token else f"FAIL {anote}"
    )
    if admin_token:
        ad_c, ad_data = http_json("GET", "/admin/dashboard", bearer=admin_token)
        results["admin_dashboard"] = (
            "PASS" if ad_c == 200 and isinstance(ad_data, dict) else f"FAIL HTTP {ad_c}"
        )
    else:
        results["admin_dashboard"] = "SKIP"

    print(json.dumps(results, indent=2))
    fails = [k for k, v in results.items() if v.startswith("FAIL")]
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
