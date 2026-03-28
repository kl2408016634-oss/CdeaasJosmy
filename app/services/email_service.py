"""
Email delivery for OTP and admin notifications.

Two transports (pick one):
  1) Resend HTTP API — set RESEND_API_KEY (recommended on App Runner if SMTP is blocked).
  2) SMTP — set SMTP_EMAIL + SMTP_PASSWORD (optional SMTP_SERVER, SMTP_PORT).

Optional for Resend: RESEND_FROM (default uses Resend test sender).
Never commit real API keys or passwords in source control.
"""

from __future__ import annotations

import json
import os
import smtplib
import urllib.error
import urllib.request
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

_missing_email_logged = False

RESEND_API_URL = "https://api.resend.com/emails"


def _resend_configured() -> bool:
    return bool((os.environ.get("RESEND_API_KEY") or "").strip())


def get_smtp_credentials():
    """Read SMTP settings from the environment at call time (works on App Runner / PaaS)."""
    email = os.environ.get("SMTP_EMAIL", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    server = os.environ.get("SMTP_SERVER", "smtp.gmail.com").strip() or "smtp.gmail.com"
    try:
        port = int(os.environ.get("SMTP_PORT", "587") or "587")
    except ValueError:
        port = 587
    return email, password, server, port


def _smtp_configured() -> bool:
    email, password, _, _ = get_smtp_credentials()
    return bool(email and password)


def is_smtp_configured():
    """
    True if email can be sent via Resend or SMTP.
    Field name kept as smtp_configured in /health for API compatibility.
    """
    return _resend_configured() or _smtp_configured()


def _send_via_resend(to_email: str, subject: str, text_body: str, html_body: str | None) -> bool:
    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not api_key:
        return False

    from_addr = (os.environ.get("RESEND_FROM") or "").strip()
    if not from_addr:
        from_addr = "CDEaaS Security <onboarding@resend.dev>"

    payload: dict = {
        "from": from_addr,
        "to": [to_email],
        "subject": subject,
        "text": text_body,
    }
    if html_body:
        payload["html"] = html_body

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        RESEND_API_URL,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if 200 <= resp.status < 300:
                return True
            body = resp.read().decode("utf-8", errors="replace")
            print(f"[EMAIL ERROR] Resend HTTP {resp.status}: {body[:500]}")
            return False
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
        print(f"[EMAIL ERROR] Resend failed: {e.code} {err[:500]}")
        return False
    except Exception as e:
        print(f"[EMAIL ERROR] Resend failed: {e}")
        return False


def _send_via_smtp(
    recipient_email: str,
    subject: str,
    text_body: str,
    html_body: str | None,
    from_display: str,
) -> bool:
    smtp_email, smtp_password, smtp_server, smtp_port = get_smtp_credentials()
    if not (smtp_email and smtp_password):
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_display
    msg["To"] = recipient_email
    msg.attach(MIMEText(text_body, "plain"))
    if html_body:
        msg.attach(MIMEText(html_body, "html"))

    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_server, smtp_port) as server:
            server.login(smtp_email, smtp_password)
            server.sendmail(smtp_email, recipient_email, msg.as_string())
    else:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_email, smtp_password)
            server.sendmail(smtp_email, recipient_email, msg.as_string())
    return True


def send_plain_email(recipient_email: str, subject: str, body_text: str) -> bool:
    """Plain-text only (admin notifications). Uses Resend if configured, else SMTP."""
    if _resend_configured():
        return _send_via_resend(recipient_email, subject, body_text, None)
    if _smtp_configured():
        smtp_email, _, _, _ = get_smtp_credentials()
        return _send_via_smtp(
            recipient_email,
            subject,
            body_text,
            None,
            f"CDEaaS Admin <{smtp_email}>",
        )
    return False


def send_otp_email(recipient_email, otp_code, filename, expires_minutes):
    global _missing_email_logged
    subject = "CDEaaS Security - Your Verification Code"

    text_body = (
        f"CDEaaS - Cloud Data Encryption as a Service\n"
        f"=============================================\n\n"
        f"Your one-time verification code is:\n\n"
        f"    {otp_code}\n\n"
        f"This code expires in {expires_minutes} minutes.\n"
        f"File: {filename}\n\n"
        f"If you did not request this code, please ignore\n"
        f"this email and secure your account immediately.\n\n"
        f"- CDEaaS Security Team"
    )

    html_body = f"""
        <div style="font-family:Arial,sans-serif;max-width:480px;margin:0 auto;padding:20px;">
            <div style="background-color:#1a1a2e;padding:20px;border-radius:8px 8px 0 0;text-align:center;">
                <h1 style="color:#fff;margin:0;font-size:22px;">CDEaaS</h1>
                <p style="color:#a0a0c0;margin:4px 0 0;font-size:12px;">Cloud Data Encryption as a Service</p>
            </div>
            <div style="background:#fff;padding:30px;border:1px solid #e0e0e0;">
                <p style="color:#333;font-size:15px;margin:0 0 20px;">Your one-time verification code is:</p>
                <div style="background:#f0f4ff;border:2px solid #1a73e8;border-radius:8px;padding:20px;text-align:center;margin:0 0 20px;">
                    <span style="font-size:36px;font-weight:700;letter-spacing:8px;font-family:monospace;color:#1a1a2e;">{otp_code}</span>
                </div>
                <p style="color:#666;font-size:13px;margin:0 0 8px;"><strong>Expires in:</strong> {expires_minutes} minutes</p>
                <p style="color:#666;font-size:13px;margin:0 0 20px;"><strong>File:</strong> {filename}</p>
                <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
                <p style="color:#999;font-size:11px;margin:0;">If you did not request this code, please ignore this email and secure your account.</p>
            </div>
            <div style="background:#f5f6fa;padding:12px;border-radius:0 0 8px 8px;text-align:center;border:1px solid #e0e0e0;border-top:none;">
                <p style="color:#888;font-size:11px;margin:0;">CDEaaS Security - CT206 Final Year Project</p>
            </div>
        </div>
        """

    if _resend_configured():
        ok = _send_via_resend(recipient_email, subject, text_body, html_body)
        if ok:
            print(f"[EMAIL] OTP sent to {recipient_email} (Resend)")
        return ok

    if not _smtp_configured():
        if not _missing_email_logged:
            print(
                "[EMAIL] Email not configured: set RESEND_API_KEY or SMTP_EMAIL + SMTP_PASSWORD. "
                "OTP still available via simulated inbox in the app."
            )
            _missing_email_logged = True
        return False

    try:
        smtp_email, _, _, _ = get_smtp_credentials()
        from_display = f"CDEaaS Security <{smtp_email}>"
        _send_via_smtp(recipient_email, subject, text_body, html_body, from_display)
        print(f"[EMAIL] OTP sent to {recipient_email} (SMTP)")
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] Failed to send to {recipient_email}: {e}")
        return False
