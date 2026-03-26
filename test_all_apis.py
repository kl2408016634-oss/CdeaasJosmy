"""
CDEaaS — Comprehensive API Test Suite
Tests ALL backend endpoints sequentially.
Run with: python test_all_apis.py
"""

import requests
import json
import hashlib
import os
import time
import sys

BASE = "http://127.0.0.1:8000"
PASS = 0
FAIL = 0
ERRORS = []

# ── Helpers ───────────────────────────────────────────────────────
def header(token):
    return {"Authorization": f"Bearer {token}"}

def report(name, ok, detail=""):
    global PASS, FAIL
    status = "✅ PASS" if ok else "❌ FAIL"
    if ok:
        PASS += 1
    else:
        FAIL += 1
        ERRORS.append(f"{name}: {detail}")
    print(f"  {status}  {name}" + (f"  — {detail}" if detail and not ok else ""))

def section(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ══════════════════════════════════════════════════════════════════
#  1. HEALTH CHECK
# ══════════════════════════════════════════════════════════════════
section("1. HEALTH CHECK")
r = requests.get(f"{BASE}/")
report("GET /", r.status_code == 200 and r.json().get("status") == "running",
       f"{r.status_code} {r.text[:80]}")


# ══════════════════════════════════════════════════════════════════
#  2. AUTHENTICATION
# ══════════════════════════════════════════════════════════════════
section("2. AUTHENTICATION")

# 2a. Register a test user
test_email = f"testuser_{int(time.time())}@test.com"
test_password = "TestPass123!"
r = requests.post(f"{BASE}/auth/register", json={
    "email": test_email,
    "password": test_password,
    "display_name": "Test User"
})
report("POST /auth/register (new user)", r.status_code == 200 and "token" in r.json(),
       f"{r.status_code}")
user_token = r.json().get("token", "")
user_data = r.json().get("user", {})
user_id = user_data.get("id", "")

# 2b. Register duplicate should fail
r = requests.post(f"{BASE}/auth/register", json={
    "email": test_email,
    "password": test_password,
    "display_name": "Dup"
})
report("POST /auth/register (duplicate → 409)", r.status_code == 409,
       f"{r.status_code}")

# 2c. Register with weak password
r = requests.post(f"{BASE}/auth/register", json={
    "email": "weakpass@test.com",
    "password": "12",
    "display_name": "Weak"
})
report("POST /auth/register (weak password → 400)", r.status_code == 400,
       f"{r.status_code}")

# 2d. Login (step 1 — password → OTP required)
r = requests.post(f"{BASE}/auth/login", json={
    "email": test_email,
    "password": test_password,
})
report("POST /auth/login (step 1 → otp_required)", 
       r.status_code == 200 and r.json().get("step") == "otp_required",
       f"{r.status_code} step={r.json().get('step')}")
login_token = r.json().get("login_token", "")

# 2e. Login with wrong password
r = requests.post(f"{BASE}/auth/login", json={
    "email": test_email,
    "password": "WrongPass999!",
})
report("POST /auth/login (wrong password → 401)", r.status_code == 401,
       f"{r.status_code}")

# 2f. Login with non-existent account
r = requests.post(f"{BASE}/auth/login", json={
    "email": "doesnotexist@fake.com",
    "password": "anything",
})
report("POST /auth/login (unknown account → 401)", r.status_code == 401,
       f"{r.status_code}")

# 2g. Verify-login with wrong OTP
r = requests.post(f"{BASE}/auth/verify-login", json={
    "login_token": login_token,
    "otp_code": "000000",
})
report("POST /auth/verify-login (wrong OTP → 400)", r.status_code == 400,
       f"{r.status_code}")

# 2h. Get current user (/auth/me)
r = requests.get(f"{BASE}/auth/me", headers=header(user_token))
report("GET /auth/me", r.status_code == 200 and r.json().get("email") == test_email,
       f"{r.status_code}")

# 2i. /auth/me without token
r = requests.get(f"{BASE}/auth/me")
report("GET /auth/me (no token → 401)", r.status_code == 401,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  3. FILE OPERATIONS
# ══════════════════════════════════════════════════════════════════
section("3. FILE OPERATIONS")

# 3a. Upload an encrypted file
fake_encrypted = b"ENCRYPTED_CONTENT_FOR_TESTING_" + os.urandom(32)
file_hash = hashlib.sha256(fake_encrypted).hexdigest()
files_payload = {"file": ("encrypted.bin", fake_encrypted, "application/octet-stream")}
data_payload = {
    "original_filename": "test_document.pdf",
    "iv": "aabbccdd11223344aabbccdd",
    "file_hash": file_hash,
    "security_level": "enhanced",
    "encryption_algorithm": "AES-256-GCM",
    "pbkdf2_iterations": "100000",
    "salt": "1122334455667788aabbccddeeff0011",
}
r = requests.post(f"{BASE}/files/upload", headers=header(user_token),
                   files=files_payload, data=data_payload)
report("POST /files/upload", r.status_code == 200 and "file_id" in r.json(),
       f"{r.status_code}")
file_id = r.json().get("file_id", "")

# 3b. Upload with wrong hash
bad_files = {"file": ("bad.bin", b"test", "application/octet-stream")}
bad_data = {**data_payload, "file_hash": "0000000000000000000000000000000000000000000000000000000000000000"}
r = requests.post(f"{BASE}/files/upload", headers=header(user_token),
                   files=bad_files, data=bad_data)
report("POST /files/upload (hash mismatch → 400)", r.status_code == 400,
       f"{r.status_code}")

# 3c. List files
r = requests.get(f"{BASE}/files/list", headers=header(user_token))
report("GET /files/list", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 3d. Get file metadata
r = requests.get(f"{BASE}/files/{file_id}", headers=header(user_token))
report(f"GET /files/{{file_id}}", r.status_code == 200 and r.json().get("id") == file_id,
       f"{r.status_code}")

# 3e. Get non-existent file
r = requests.get(f"{BASE}/files/nonexistent-id", headers=header(user_token))
report("GET /files/{{bad_id}} (→ 404)", r.status_code == 404,
       f"{r.status_code}")

# 3f. Download without OTP (should be 403)
r = requests.get(f"{BASE}/files/{file_id}/download", headers=header(user_token))
report("GET /files/{{file_id}}/download (no OTP → 403)", r.status_code == 403,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  4. OTP VERIFICATION
# ══════════════════════════════════════════════════════════════════
section("4. OTP VERIFICATION")

# 4a. Request OTP for decrypt
r = requests.post(f"{BASE}/otp/request", headers=header(user_token),
                   json={"file_id": file_id, "action_type": "decrypt"})
report("POST /otp/request (decrypt)", r.status_code == 200,
       f"{r.status_code} {r.json().get('message','')[:60]}")

# 4b. Request OTP for non-existent file
r = requests.post(f"{BASE}/otp/request", headers=header(user_token),
                   json={"file_id": "fake-file-id", "action_type": "decrypt"})
report("POST /otp/request (bad file → 404)", r.status_code == 404,
       f"{r.status_code}")

# 4c. Request OTP with invalid action
r = requests.post(f"{BASE}/otp/request", headers=header(user_token),
                   json={"file_id": file_id, "action_type": "invalid_action"})
report("POST /otp/request (bad action → 400)", r.status_code == 400,
       f"{r.status_code}")

# 4d. Verify OTP with wrong code
r = requests.post(f"{BASE}/otp/verify", headers=header(user_token),
                   json={"file_id": file_id, "otp_code": "000000", "action_type": "decrypt"})
report("POST /otp/verify (wrong code → 400)", r.status_code == 400,
       f"{r.status_code}")

# 4e. Get OTP from simulated email inbox and verify it
r_inbox = requests.get(f"{BASE}/email/inbox", headers=header(user_token))
otp_code = None
if r_inbox.status_code == 200 and len(r_inbox.json()) > 0:
    latest_email = r_inbox.json()[0]
    body = latest_email.get("body", "")
    # Extract 6-digit OTP from email body
    import re
    otp_match = re.search(r'\b(\d{6})\b', body)
    if otp_match:
        otp_code = otp_match.group(1)

if otp_code:
    r = requests.post(f"{BASE}/otp/verify", headers=header(user_token),
                       json={"file_id": file_id, "otp_code": otp_code, "action_type": "decrypt"})
    report("POST /otp/verify (correct OTP)", r.status_code == 200 and r.json().get("verified") == True,
           f"{r.status_code} verified={r.json().get('verified')}")
    
    # 4f. Now download should succeed (OTP verified)
    r = requests.get(f"{BASE}/files/{file_id}/download", headers=header(user_token))
    report("GET /files/{{file_id}}/download (after OTP)", r.status_code == 200,
           f"{r.status_code} size={len(r.content)}")
else:
    report("POST /otp/verify (correct OTP)", False, "Could not extract OTP from inbox")
    report("GET /files/{{file_id}}/download (after OTP)", False, "Skipped — no OTP")


# ══════════════════════════════════════════════════════════════════
#  5. EMAIL INBOX
# ══════════════════════════════════════════════════════════════════
section("5. EMAIL INBOX")

r = requests.get(f"{BASE}/email/inbox", headers=header(user_token))
report("GET /email/inbox", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

r = requests.get(f"{BASE}/email/unread-count", headers=header(user_token))
report("GET /email/unread-count", r.status_code == 200 and "count" in r.json(),
       f"{r.status_code} count={r.json().get('count')}")

# Mark first email as read
if r_inbox.status_code == 200 and len(r_inbox.json()) > 0:
    eid = r_inbox.json()[0]["id"]
    r = requests.post(f"{BASE}/email/{eid}/read", headers=header(user_token))
    report(f"POST /email/{{id}}/read", r.status_code == 200,
           f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  6. USER ACTIVITY
# ══════════════════════════════════════════════════════════════════
section("6. USER ACTIVITY")

r = requests.get(f"{BASE}/activity/recent", headers=header(user_token))
report("GET /activity/recent", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

r = requests.get(f"{BASE}/activity/stats", headers=header(user_token))
report("GET /activity/stats", r.status_code == 200 and "total_files" in r.json(),
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  7. ACCESS REQUESTS
# ══════════════════════════════════════════════════════════════════
section("7. ACCESS REQUESTS")

# 7a. List all files (public metadata)
r = requests.get(f"{BASE}/access/files", headers=header(user_token))
report("GET /access/files", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 7b. Request access to own file (should fail)
r = requests.post(f"{BASE}/access/request", headers=header(user_token),
                   json={"file_id": file_id, "reason": "testing"})
report("POST /access/request (own file → 400)", r.status_code == 400,
       f"{r.status_code}")

# 7c. Get access requests
r = requests.get(f"{BASE}/access/requests", headers=header(user_token))
report("GET /access/requests", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 7d. Get pending access count
r = requests.get(f"{BASE}/access/pending-count", headers=header(user_token))
report("GET /access/pending-count", r.status_code == 200 and "count" in r.json(),
       f"{r.status_code} count={r.json().get('count')}")

# 7e. Get my approved files
r = requests.get(f"{BASE}/access/my-approved", headers=header(user_token))
report("GET /access/my-approved", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code}")

# 7f. Approve without OTP (should fail — test with a second user later)
# 7g. Access file metadata without approval (should fail)
r = requests.get(f"{BASE}/access/file-metadata/{file_id}", headers=header(user_token))
# Owner shouldn't get approved-access metadata through this endpoint
# (it checks for AccessRequest records; owner uses /files/{id} instead)
# This can be 403 since there's no AccessRequest for owner
report("GET /access/file-metadata (no approval → 403)", r.status_code == 403,
       f"{r.status_code}")

# 7h. Download approved file without approval (should fail)
r = requests.get(f"{BASE}/access/download/{file_id}", headers=header(user_token))
report("GET /access/download (no approval → 403)", r.status_code == 403,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  8. NOTIFICATIONS
# ══════════════════════════════════════════════════════════════════
section("8. NOTIFICATIONS")

r = requests.get(f"{BASE}/notifications/list", headers=header(user_token))
report("GET /notifications/list", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

r = requests.get(f"{BASE}/notifications/unread-count", headers=header(user_token))
report("GET /notifications/unread-count", r.status_code == 200 and "count" in r.json(),
       f"{r.status_code} count={r.json().get('count')}")

r = requests.post(f"{BASE}/notifications/mark-all-read", headers=header(user_token))
report("POST /notifications/mark-all-read", r.status_code == 200,
       f"{r.status_code}")

r = requests.post(f"{BASE}/notifications/clear-all", headers=header(user_token))
report("POST /notifications/clear-all", r.status_code == 200,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  9. ADMIN ENDPOINTS (using admin token)
# ══════════════════════════════════════════════════════════════════
section("9. ADMIN ENDPOINTS")

admin_email = "cdeaasmin@gmail.com"
admin_password = "Admin@2026"

# Login as admin (step 1)
r = requests.post(f"{BASE}/auth/login", json={
    "email": admin_email,
    "password": admin_password,
})
admin_login_ok = r.status_code == 200 and r.json().get("step") == "otp_required"
report("POST /auth/login (admin step 1)", admin_login_ok,
       f"{r.status_code} step={r.json().get('step','?')}")
admin_login_token = r.json().get("login_token", "")

# Get admin OTP from inbox — use a fresh mock token that the email endpoint will accept
admin_mock_token = f"mock-firebase-token-{admin_email}-{int(time.time())}"
time.sleep(0.3)  # allow server to flush email
r_admin_inbox = requests.get(f"{BASE}/email/inbox", headers=header(admin_mock_token))
admin_otp = None
if r_admin_inbox.status_code == 200:
    # Search all emails for the most recent OTP (login OTP)
    for email_item in r_admin_inbox.json():
        body = email_item.get("body", "")
        if "login" in body.lower() or "otp" in body.lower() or "verification" in body.lower():
            m = re.search(r'\b(\d{6})\b', body)
            if m:
                admin_otp = m.group(1)
                break
    # Fallback: first email with a 6-digit code
    if not admin_otp:
        for email_item in r_admin_inbox.json():
            m = re.search(r'\b(\d{6})\b', email_item.get("body", ""))
            if m:
                admin_otp = m.group(1)
                break

# Complete admin login
if admin_otp and admin_login_token:
    r = requests.post(f"{BASE}/auth/verify-login", json={
        "login_token": admin_login_token,
        "otp_code": admin_otp,
    })
    report("POST /auth/verify-login (admin)", r.status_code == 200 and "token" in r.json(),
           f"{r.status_code}")
    admin_token = r.json().get("token", admin_mock_token)
else:
    report("POST /auth/verify-login (admin)", False, "Could not get admin OTP")
    admin_token = admin_mock_token

# 9a. Dashboard metrics
r = requests.get(f"{BASE}/admin/dashboard", headers=header(admin_token))
report("GET /admin/dashboard", r.status_code == 200 and "total_users" in r.json(),
       f"{r.status_code}")

# 9b. Audit logs
r = requests.get(f"{BASE}/admin/audit-logs", headers=header(admin_token))
report("GET /admin/audit-logs", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 9c. Audit logs with filters
r = requests.get(f"{BASE}/admin/audit-logs?event_type=LOGIN", headers=header(admin_token))
report("GET /admin/audit-logs?event_type=LOGIN", r.status_code == 200,
       f"{r.status_code} count={len(r.json())}")

# 9d. Export audit logs CSV
r = requests.get(f"{BASE}/admin/audit-logs/export", headers=header(admin_token))
report("GET /admin/audit-logs/export (CSV)", r.status_code == 200 and "text/csv" in r.headers.get("content-type",""),
       f"{r.status_code} type={r.headers.get('content-type','?')}")

# 9e. Users list
r = requests.get(f"{BASE}/admin/users", headers=header(admin_token))
report("GET /admin/users", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 9f. Security alerts
r = requests.get(f"{BASE}/admin/security-alerts", headers=header(admin_token))
report("GET /admin/security-alerts", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 9g. Alert count (NEW)
r = requests.get(f"{BASE}/admin/alerts/new-count", headers=header(admin_token))
report("GET /admin/alerts/new-count", r.status_code == 200 and "count" in r.json(),
       f"{r.status_code} count={r.json().get('count')}")

# 9h. Admin files list
r = requests.get(f"{BASE}/admin/files", headers=header(admin_token))
report("GET /admin/files", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code} count={len(r.json())}")

# 9i. Admin files count
r = requests.get(f"{BASE}/admin/files/count", headers=header(admin_token))
report("GET /admin/files/count", r.status_code == 200 and "total" in r.json(),
       f"{r.status_code} total={r.json().get('total')}")

# 9j. Admin access requests
r = requests.get(f"{BASE}/admin/access-requests", headers=header(admin_token))
report("GET /admin/access-requests", r.status_code == 200 and isinstance(r.json(), list),
       f"{r.status_code}")

# 9k. Non-admin accessing admin endpoint (should fail)
r = requests.get(f"{BASE}/admin/dashboard", headers=header(user_token))
report("GET /admin/dashboard (non-admin → 403)", r.status_code == 403,
       f"{r.status_code}")

# 9l. Schedule delete (need OTP first)
# Request OTP for schedule_delete
r = requests.post(f"{BASE}/otp/request", headers=header(admin_token),
                   json={"file_id": file_id, "action_type": "schedule_delete"})
report("POST /otp/request (schedule_delete)", r.status_code == 200,
       f"{r.status_code}")

# Get OTP from admin inbox
r_admin_inbox2 = requests.get(f"{BASE}/email/inbox", headers=header(admin_token))
schedule_otp = None
if r_admin_inbox2.status_code == 200 and len(r_admin_inbox2.json()) > 0:
    body2 = r_admin_inbox2.json()[0].get("body", "")
    m2 = re.search(r'\b(\d{6})\b', body2)
    if m2:
        schedule_otp = m2.group(1)

if schedule_otp:
    r = requests.post(f"{BASE}/otp/verify", headers=header(admin_token),
                       json={"file_id": file_id, "otp_code": schedule_otp, "action_type": "schedule_delete"})
    report("POST /otp/verify (schedule_delete)", r.status_code == 200,
           f"{r.status_code}")

    # Schedule the file for deletion
    r = requests.post(f"{BASE}/admin/files/{file_id}/schedule-delete", headers=header(admin_token),
                       json={"reason": "API test cleanup", "grace_period_days": 2})
    report("POST /admin/files/{{file_id}}/schedule-delete", r.status_code == 200,
           f"{r.status_code}")

    # Cancel the scheduled deletion
    r = requests.post(f"{BASE}/admin/files/{file_id}/cancel-delete", headers=header(admin_token))
    report("POST /admin/files/{{file_id}}/cancel-delete", r.status_code == 200,
           f"{r.status_code}")
else:
    report("POST /otp/verify (schedule_delete)", False, "No OTP from inbox")
    report("POST /admin/files/{{file_id}}/schedule-delete", False, "Skipped")
    report("POST /admin/files/{{file_id}}/cancel-delete", False, "Skipped")

# 9m. Force delete without schedule (should fail)
r = requests.post(f"{BASE}/admin/files/{file_id}/force-delete", headers=header(admin_token))
report("POST /admin/files/{{file_id}}/force-delete (no schedule → 400/403)", 
       r.status_code in (400, 403),
       f"{r.status_code}")

# 9n. Suspend test user
r = requests.post(f"{BASE}/admin/users/{user_id}/suspend", headers=header(admin_token))
report("POST /admin/users/{{id}}/suspend", r.status_code == 200,
       f"{r.status_code}")

# 9o. Login as suspended user should fail
r = requests.post(f"{BASE}/auth/login", json={
    "email": test_email,
    "password": test_password,
})
report("POST /auth/login (suspended → 401)", r.status_code == 401,
       f"{r.status_code}")

# 9p. Activate user
r = requests.post(f"{BASE}/admin/users/{user_id}/activate", headers=header(admin_token))
report("POST /admin/users.{{id}}/activate", r.status_code == 200,
       f"{r.status_code}")

# 9q. Assign role
r = requests.post(f"{BASE}/admin/users/{user_id}/role", headers=header(admin_token),
                   json={"role": "user"})
report("POST /admin/users/{{id}}/role", r.status_code == 200,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  10. ACCESS REQUEST FLOW (multi-user)
# ══════════════════════════════════════════════════════════════════
section("10. ACCESS REQUEST FLOW (multi-user)")

# Register a second user
user2_email = f"testuser2_{int(time.time())}@test.com"
r = requests.post(f"{BASE}/auth/register", json={
    "email": user2_email,
    "password": "SecondUser123!",
    "display_name": "Second User"
})
report("Register second user", r.status_code == 200,
       f"{r.status_code}")
user2_token = r.json().get("token", "")
user2_id = r.json().get("user", {}).get("id", "")

# User2 requests access to User1's file
r = requests.post(f"{BASE}/access/request", headers=header(user2_token),
                   json={"file_id": file_id, "reason": "Need for project"})
report("POST /access/request (user2 → user1's file)", r.status_code == 200,
       f"{r.status_code}")
access_request_id = r.json().get("id", "") if r.status_code == 200 else ""

# Duplicate request should fail
if access_request_id:
    r = requests.post(f"{BASE}/access/request", headers=header(user2_token),
                       json={"file_id": file_id, "reason": "duplicate"})
    report("POST /access/request (duplicate → 409)", r.status_code == 409,
           f"{r.status_code}")

# User1 sees pending requests
r = requests.get(f"{BASE}/access/requests", headers=header(user_token))
has_pending = any(ar.get("status") == "PENDING" for ar in r.json()) if r.status_code == 200 else False
report("GET /access/requests (user1 sees pending)", r.status_code == 200 and has_pending,
       f"{r.status_code}")

# User1 tries to approve without OTP (should fail 403)
if access_request_id:
    r = requests.post(f"{BASE}/access/approve", headers=header(user_token),
                       json={"request_id": access_request_id, "expiry_hours": 24})
    report("POST /access/approve (no OTP → 403)", r.status_code == 403,
           f"{r.status_code}")

    # User1 requests OTP for access_approve
    r = requests.post(f"{BASE}/otp/request", headers=header(user_token),
                       json={"file_id": file_id, "action_type": "access_approve"})
    report("POST /otp/request (access_approve)", r.status_code == 200,
           f"{r.status_code}")
    
    # Get OTP
    r_inbox2 = requests.get(f"{BASE}/email/inbox", headers=header(user_token))
    approve_otp = None
    if r_inbox2.status_code == 200 and len(r_inbox2.json()) > 0:
        body3 = r_inbox2.json()[0].get("body", "")
        m3 = re.search(r'\b(\d{6})\b', body3)
        if m3:
            approve_otp = m3.group(1)
    
    if approve_otp:
        r = requests.post(f"{BASE}/otp/verify", headers=header(user_token),
                           json={"file_id": file_id, "otp_code": approve_otp, "action_type": "access_approve"})
        report("POST /otp/verify (access_approve)", r.status_code == 200,
               f"{r.status_code}")
        
        # Now approve
        r = requests.post(f"{BASE}/access/approve", headers=header(user_token),
                           json={"request_id": access_request_id, "expiry_hours": 24})
        report("POST /access/approve (with OTP)", r.status_code == 200,
               f"{r.status_code}")
    else:
        report("POST /otp/verify (access_approve)", False, "No OTP")
        report("POST /access/approve (with OTP)", False, "Skipped")

    # Reject endpoint test with a fresh request from user2
    # (can't reject the one we just approved; we'd need a new file or new request)


# ══════════════════════════════════════════════════════════════════
#  11. FILE DELETION (user)
# ══════════════════════════════════════════════════════════════════
section("11. FILE DELETION")

# Upload a second file to delete
fake2 = b"SECOND_ENCRYPTED_FILE_" + os.urandom(32)
hash2 = hashlib.sha256(fake2).hexdigest()
r = requests.post(f"{BASE}/files/upload", headers=header(user_token),
                   files={"file": ("enc2.bin", fake2, "application/octet-stream")},
                   data={
                       "original_filename": "deleteme.txt",
                       "iv": "aabbccdd11223344aabbccdd",
                       "file_hash": hash2,
                       "security_level": "standard",
                   })
del_file_id = r.json().get("file_id", "") if r.status_code == 200 else ""
report("Upload file for deletion test", r.status_code == 200, f"{r.status_code}")

if del_file_id:
    r = requests.delete(f"{BASE}/files/{del_file_id}", headers=header(user_token))
    report("DELETE /files/{{file_id}} (owner)", r.status_code == 200,
           f"{r.status_code}")

    # Confirm it's gone
    r = requests.get(f"{BASE}/files/{del_file_id}", headers=header(user_token))
    report("GET /files/{{deleted_id}} (→ 404)", r.status_code == 404,
           f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  12. CANCEL OWN SCHEDULED DELETE
# ══════════════════════════════════════════════════════════════════
section("12. CANCEL OWN SCHEDULED DELETE")

# First admin schedules the file
# Request OTP
r = requests.post(f"{BASE}/otp/request", headers=header(admin_token),
                   json={"file_id": file_id, "action_type": "schedule_delete"})
if r.status_code == 200:
    r_ai = requests.get(f"{BASE}/email/inbox", headers=header(admin_token))
    sd_otp = None
    if r_ai.status_code == 200 and len(r_ai.json()) > 0:
        m = re.search(r'\b(\d{6})\b', r_ai.json()[0].get("body",""))
        if m: sd_otp = m.group(1)
    if sd_otp:
        requests.post(f"{BASE}/otp/verify", headers=header(admin_token),
                       json={"file_id": file_id, "otp_code": sd_otp, "action_type": "schedule_delete"})
        r = requests.post(f"{BASE}/admin/files/{file_id}/schedule-delete", headers=header(admin_token),
                           json={"reason": "Test cancel", "grace_period_days": 2})
        if r.status_code == 200:
            # User cancels own scheduled delete
            r = requests.post(f"{BASE}/files/{file_id}/cancel-scheduled-delete", headers=header(user_token))
            report("POST /files/{{id}}/cancel-scheduled-delete (owner)", r.status_code == 200,
                   f"{r.status_code}")
        else:
            report("POST /files/{{id}}/cancel-scheduled-delete", False, f"Schedule failed: {r.status_code}")
    else:
        report("POST /files/{{id}}/cancel-scheduled-delete", False, "No OTP")
else:
    report("POST /files.{{id}}/cancel-scheduled-delete", False, "OTP request failed")


# ══════════════════════════════════════════════════════════════════
#  13. LOGOUT
# ══════════════════════════════════════════════════════════════════
section("13. LOGOUT")

r = requests.post(f"{BASE}/auth/logout", headers=header(user_token))
report("POST /auth/logout (user)", r.status_code == 200,
       f"{r.status_code}")

r = requests.post(f"{BASE}/auth/logout", headers=header(admin_token))
report("POST /auth/logout (admin)", r.status_code == 200,
       f"{r.status_code}")


# ══════════════════════════════════════════════════════════════════
#  SUMMARY
# ══════════════════════════════════════════════════════════════════
print(f"\n{'='*60}")
print(f"  TEST RESULTS")
print(f"{'='*60}")
print(f"  Total:  {PASS + FAIL}")
print(f"  Passed: {PASS}")
print(f"  Failed: {FAIL}")
if ERRORS:
    print(f"\n  Failed tests:")
    for e in ERRORS:
        print(f"    ❌ {e}")
print(f"{'='*60}")

sys.exit(0 if FAIL == 0 else 1)
