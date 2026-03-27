"""
Email Service - Sends real OTP emails via Gmail SMTP

Credentials MUST be set in the backend environment (e.g. backend/.env):
  SMTP_EMAIL, SMTP_PASSWORD
Optional: SMTP_SERVER (default smtp.gmail.com), SMTP_PORT (default 587; use 465 with SMTP_SSL providers).
Never commit real passwords in source control.
"""

import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

_missing_smtp_logged = False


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


def is_smtp_configured():
    email, password, _, _ = get_smtp_credentials()
    return bool(email and password)


def send_otp_email(recipient_email, otp_code, filename, expires_minutes):
    global _missing_smtp_logged
    smtp_email, smtp_password, smtp_server, smtp_port = get_smtp_credentials()
    if not (smtp_email and smtp_password):
        if not _missing_smtp_logged:
            print(
                "[EMAIL] SMTP not configured: set SMTP_EMAIL and SMTP_PASSWORD "
                "(and SMTP_SERVER / SMTP_PORT if not using Gmail). "
                "OTP still available via simulated inbox in the app."
            )
            _missing_smtp_logged = True
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = "CDEaaS Security - Your Verification Code"
        msg["From"] = f"CDEaaS Security <{smtp_email}>"
        msg["To"] = recipient_email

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

        msg.attach(MIMEText(text_body, "plain"))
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

        print(f"[EMAIL] OTP sent to {recipient_email}")
        return True

    except Exception as e:
        print(f"[EMAIL ERROR] Failed to send to {recipient_email}: {e}")
        return False
