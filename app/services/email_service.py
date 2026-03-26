"""
Email Service - Sends real OTP emails via Gmail SMTP

Credentials MUST be set in the backend environment (e.g. backend/.env):
  SMTP_EMAIL, SMTP_PASSWORD
Optional: SMTP_SERVER (default smtp.gmail.com), SMTP_PORT (default 587).
Never commit real passwords in source control.
"""

import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

SMTP_EMAIL = os.environ.get("SMTP_EMAIL", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com").strip() or "smtp.gmail.com"
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or "587")


def is_smtp_configured():
    return bool(SMTP_EMAIL and SMTP_PASSWORD)


def send_otp_email(recipient_email, otp_code, filename, expires_minutes):
    if not is_smtp_configured():
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = "CDEaaS Security - Your Verification Code"
        msg["From"] = f"CDEaaS Security <{SMTP_EMAIL}>"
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

        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_EMAIL, SMTP_PASSWORD)
            server.sendmail(SMTP_EMAIL, recipient_email, msg.as_string())

        print(f"[EMAIL] OTP sent to {recipient_email}")
        return True

    except Exception as e:
        print(f"[EMAIL ERROR] Failed to send to {recipient_email}: {e}")
        return False
