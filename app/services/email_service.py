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


class OtpEmailSendError(RuntimeError):
    """Raised when OTP email is configured but the provider rejects or network fails."""




def _resend_configured() -> bool:
    return bool((os.environ.get("RESEND_API_KEY") or "").strip())


def get_smtp_credentials():
    """Read SMTP settings from the environment at call time (works on App Runner / PaaS)."""
    email = (os.environ.get("SMTP_EMAIL") or os.environ.get("SMTP_USER") or "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    server = (os.environ.get("SMTP_HOST") or os.environ.get("SMTP_SERVER", "smtp.gmail.com")).strip() or "smtp.gmail.com"
    try:
        port = int(os.environ.get("SMTP_PORT", "587") or "587")
    except ValueError:
        port = 587
    return email, password, server, port


def smtp_from_address() -> str:
    """From header for SMTP: EMAIL_FROM if set, else SMTP login address."""
    return (os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_FROM") or "").strip()


def _smtp_configured() -> bool:
    email, password, _, _ = get_smtp_credentials()
    return bool(email and password)


def is_smtp_configured():
    """
    True if email can be sent via Resend or SMTP.
    Field name kept as smtp_configured in /health for API compatibility.
    """
    return _resend_configured() or _smtp_configured()


def _send_via_resend(to_email: str, subject: str, text_body: str, html_body: str | None) -> str | None:
    """
    POST to Resend. Returns None on success; on failure returns a short message for logs/UI.
    Resend requires a User-Agent header (403 error code 1010 otherwise).
    """
    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not api_key:
        return "RESEND_API_KEY is empty."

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
            "User-Agent": "CDEaaS-Backend/1.0 (Resend)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            if 200 <= resp.status < 300:
                return None
            detail = body.decode("utf-8", errors="replace")[:800]
            print(f"[EMAIL ERROR] Resend HTTP {resp.status}: {detail}")
            return f"Resend HTTP {resp.status}: {detail}"
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace") if e.fp else str(e)
        err = err[:800]
        print(f"[EMAIL ERROR] Resend failed: {e.code} {err}")
        return f"Resend HTTP {e.code}: {err}"
    except Exception as e:
        print(f"[EMAIL ERROR] Resend failed: {e}")
        return f"Resend error: {e}"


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
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    if html_body:
        msg.attach(MIMEText(html_body, "html", "utf-8"))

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
        if _send_via_resend(recipient_email, subject, body_text, None) is None:
            return True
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
        rerr = _send_via_resend(recipient_email, subject, text_body, html_body)
        if rerr is None:
            print(f"[EMAIL] OTP sent to {recipient_email} (Resend)")
            return True
        print("[EMAIL] Resend did not accept the message; see [EMAIL ERROR] logs above.")
        if not _smtp_configured():
            hint = (
                " Resend test mode: you may only send to your own signup email unless the "
                "recipient is added under Audience, or verify a domain and use RESEND_FROM."
            )
            raise OtpEmailSendError(f"{rerr}.{hint}")
        print("[EMAIL] Trying SMTP fallback after Resend failure.")

    if not _smtp_configured():
        if not _missing_email_logged:
            print(
                "[EMAIL] Email not configured: set RESEND_API_KEY or SMTP_EMAIL/SMTP_USER + SMTP_PASSWORD."
            )
            _missing_email_logged = True
        return False

    try:
        smtp_email, _, _, _ = get_smtp_credentials()
        from_raw = smtp_from_address()
        display_addr = from_raw if from_raw else smtp_email
        if not display_addr or "@" not in display_addr:
            raise OtpEmailSendError("Invalid EMAIL_FROM / SMTP identity: need an address with @.")
        from_display = f"CDEaaS Security <{display_addr}>"
        _send_via_smtp(recipient_email, subject, text_body, html_body, from_display)
        transport = "SMTP (fallback after Resend)" if _resend_configured() else "SMTP"
        print(f"[EMAIL] OTP sent to {recipient_email} ({transport})")
        return True
    except OtpEmailSendError:
        raise
    except Exception as e:
        print(f"[EMAIL ERROR] Failed to send OTP to {recipient_email}: {e}")
        raise OtpEmailSendError(str(e)) from e
