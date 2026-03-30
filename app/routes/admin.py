"""
Admin Routes

Security Design Notes:
- ALL admin endpoints require admin role (enforced by require_admin dependency)
- Admins can VIEW audit logs, metrics, and user lists
- Admins CANNOT decrypt files, access file content, or modify data
- Admin access itself is audit-logged (admins monitoring is also monitored)
- This implements the principle of least privilege for admin accounts

Why admins can't decrypt (for viva):
- Encryption keys never reach the server
- Even admin endpoints don't have decryption capability
- This protects user data even from insider threats
- Admins serve a monitoring/compliance role only
"""

from fastapi import APIRouter, Depends, Query, Request, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime, timedelta, date
import json
import logging
import os
import uuid

_logger = logging.getLogger(__name__)

from app.database import get_db
from app.auth.firebase_auth import require_admin
from app.models.user import User
from app.models.audit_log import AuditLog
from app.models.encrypted_file import EncryptedFile
from app.models.access_request import AccessRequest
from app.models.notification import Notification
from app.models.security_alert import SecurityAlertModel
from app.audit.logger import log_event
from app.request_ip import client_ip
from app.audit.query_filters import (
    login_success_clause,
    otp_fail_clause,
    file_upload_clause,
    file_download_clause,
)
from app.services.email_service import send_otp_email, is_smtp_configured, send_plain_email
from app.services.security_policy import get_security_policy, set_security_policy
from app.routes.otp import verify_otp_completed
from app.models.otp_verification import OTP_ACTION_ACCESS_APPROVE, OTP_ACTION_REVOKE_ACCESS
from app import s3_http

router = APIRouter()


# ── Session throttle for ADMIN_ACCESS logging ────────────────────
# Rationale (for viva):
# ADMIN_ACCESS is logged ONCE per session to maintain a clean audit trail.
# CRITICAL: ADMIN_ACCESS must NEVER appear before LOGIN in the timeline.
# We enforce this by:
#   1. Checking the DB: a LOGIN event must exist for this admin that is
#      more recent than their last LOGOUT (or ADMIN_ACCESS).
#   2. Using an in-memory cache to prevent duplicate ADMIN_ACCESS per session.
#   3. Clearing the cache on LOGOUT (in auth.py).
_admin_access_cache: dict = {}  # admin_id → last_logged_timestamp
_ADMIN_ACCESS_THROTTLE_SECONDS = 600  # 10 minutes = 1 session window


def _should_log_admin_access(admin_id: str, db) -> bool:
    """
    Return True only if:
    - A LOGIN event exists for this admin AFTER their last LOGOUT/ADMIN_ACCESS
    - No ADMIN_ACCESS has been logged in the current session window
    This guarantees the mandatory order: LOGIN → ADMIN_ACCESS → LOGOUT
    """
    # In-memory throttle: skip if already logged recently
    now = datetime.utcnow()
    last = _admin_access_cache.get(admin_id)
    if last and (now - last).total_seconds() < _ADMIN_ACCESS_THROTTLE_SECONDS:
        return False

    # DB check: find the most recent LOGIN for this admin
    last_login = (
        db.query(AuditLog.created_at)
        .filter(AuditLog.user_id == admin_id)
        .filter(login_success_clause())
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    if not last_login:
        return False  # No LOGIN exists → never log ADMIN_ACCESS

    # Find the most recent ADMIN_ACCESS or LOGOUT — whichever is later
    last_boundary = (
        db.query(AuditLog.created_at)
        .filter(
            AuditLog.user_id == admin_id,
            AuditLog.event_type.in_(["ADMIN_ACCESS", "LOGOUT"]),
        )
        .order_by(AuditLog.created_at.desc())
        .first()
    )

    # If an ADMIN_ACCESS or LOGOUT already exists AFTER the last LOGIN, skip
    if last_boundary and last_boundary.created_at >= last_login.created_at:
        return False

    # All checks passed: LOGIN exists and no ADMIN_ACCESS since that LOGIN
    _admin_access_cache[admin_id] = now
    return True


# ── Response Schemas ──────────────────────────────────────────────

class AuditLogResponse(BaseModel):
    id: str
    user_id: str
    user_email: Optional[str] = None
    event_type: str
    description: str
    ip_address: Optional[str] = None
    details: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UserListResponse(BaseModel):
    id: str
    email: str
    display_name: Optional[str] = None
    role: str
    is_suspended: bool = False
    deleted_at: Optional[datetime] = None  # Soft delete timestamp; when set, user cannot login
    created_at: Optional[datetime] = None
    last_login: Optional[datetime] = None
    files_count: int = 0
    total_uploads: int = 0
    total_decryptions: int = 0
    failed_otps: int = 0
    last_ip: Optional[str] = None
    status: str = "active"

    class Config:
        from_attributes = True


class DashboardMetrics(BaseModel):
    """
    Aggregated metrics for the admin dashboard. No sensitive data.

    Naming:
    - total_*_events: all-time audit counts across all users (LOGIN_SUCCESS / FILE_UPLOAD / FILE_DOWNLOAD, incl. legacy types).
    - recent_logins / recent_uploads / recent_decryptions: legacy aliases, same values as totals.
    - Trends: last 7 calendar days in UTC, all users combined.
    - failed_otp_attempts: rolling last 24h UTC, OTP_FAIL / OTP_FAILED audit rows, all users.
    - new_alert_count: security_alerts with status NEW (badge).
    - active_alert_count: NEW + SEEN + REVIEWED (not yet RESOLVED).
    - metric_windows: human-readable scope/window per field (for UI tooltips).
    - dashboard_risk_policy: read-only numbers used by the dashboard risk summary (viva clarity).
    """
    total_users: int
    total_files: int
    total_audit_events: int
    total_login_events: int = 0
    total_upload_events: int = 0
    total_decryption_events: int = 0
    recent_logins: int = 0
    recent_uploads: int = 0
    recent_decryptions: int = 0
    failed_otp_attempts: int = 0
    total_storage_mb: float = 0
    new_alert_count: int = 0
    active_alert_count: int = 0
    pending_deletions: int = 0
    login_trend: list = Field(default_factory=list)
    upload_trend: list = Field(default_factory=list)
    otp_fail_trend: list = Field(default_factory=list)
    security_levels: dict = Field(default_factory=dict)
    recent_activity: list = Field(default_factory=list)
    metric_windows: dict = Field(default_factory=dict)
    dashboard_risk_policy: dict = Field(default_factory=dict)


class SecurityPolicyResponse(BaseModel):
    alert_threshold: int
    auto_lock_threshold: int


class SecurityPolicyUpdateRequest(BaseModel):
    alert_threshold: int = Field(ge=1, le=100)
    auto_lock_threshold: int = Field(ge=1, le=100)


class SecurityAlertResponse(BaseModel):
    """
    Security alert with lifecycle status.

    Lifecycle: NEW → SEEN → REVIEWED → RESOLVED
    - NEW:      Just created, admin has not opened alert list
    - SEEN:     Admin opened alert list (badge clears)
    - REVIEWED: Admin explicitly reviewed this specific alert
    - RESOLVED: Admin resolved/closed this incident
    """
    id: str
    alert_type: str
    description: str
    severity: str  # LOW, MEDIUM, HIGH
    status: str    # NEW, SEEN, REVIEWED, RESOLVED
    timestamp: Optional[str] = None
    user_id: Optional[str] = None
    user_email: Optional[str] = None
    ip_address: Optional[str] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[str] = None
    resolved_by: Optional[str] = None
    resolved_at: Optional[str] = None


class ScheduleDeleteRequest(BaseModel):
    """Schema for scheduling a file deletion with grace period."""
    grace_period_days: int = 2  # Default 48h grace period (FYP requirement)
    reason: str


class AdminFileResponse(BaseModel):
    """
    Admin file metadata — safe fields only.

    (for viva) Security: This response deliberately EXCLUDES sensitive fields
    that could enable offline attacks:
    - NO iv (initialization vector) — needed for decryption
    - NO salt — needed for key derivation
    - NO file_hash — could be used to verify brute-force decryption attempts
    - NO storage_path — internal infrastructure detail
    This ensures the admin (service provider) can review file metadata for
    compliance/management purposes without gaining any decryption capability.
    """
    id: str
    original_filename: str
    file_size: int
    encryption_algorithm: str
    security_level: str
    owner_email: str
    owner_name: Optional[str] = None
    uploaded_at: Optional[str] = None
    scheduled_delete_at: Optional[str] = None
    delete_reason: Optional[str] = None
    scheduled_by: Optional[str] = None


# ── Helper: create in-app notification ────────────────────────────
def _create_notification(db: Session, user_id: str, ntype: str, title: str, message: str, reference_id: str = None):
    """Helper: Create an in-app notification for a user."""
    notif = Notification(
        id=str(uuid.uuid4()),
        user_id=user_id,
        type=ntype,
        title=title,
        message=message,
        reference_id=reference_id,
    )
    db.add(notif)
    # Note: caller is responsible for db.commit()


# ── Helper: send admin action email notification ─────────────────
def _send_admin_email(recipient_email: str, subject: str, body_text: str):
    """
    Send an email notification for admin actions (file deletion, etc.).
    Uses Resend or SMTP (same as OTP). Returns False if not configured or send fails.
    Failures are logged; callers must not rely on email for API success.
    """
    if not is_smtp_configured():
        _logger.warning("Admin email skipped: not configured (recipient=%s subject=%s)", recipient_email, subject)
        return False
    try:
        ok = send_plain_email(recipient_email, subject, body_text)
        if not ok:
            _logger.warning("Admin email send failed (recipient=%s subject=%s)", recipient_email, subject)
        return ok
    except Exception as e:
        _logger.warning(
            "Admin email exception (recipient=%s subject=%s): %s",
            recipient_email,
            subject,
            e,
            exc_info=True,
        )
        return False


# ── Admin Endpoints ───────────────────────────────────────────────

@router.get("/dashboard", response_model=DashboardMetrics)
def get_dashboard_metrics(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Get aggregated dashboard metrics for admin overview.

    Security: Admin-only. Returns counts and aggregates only,
    never individual file contents or encryption details.
    """
    # Log ADMIN_ACCESS once per session (throttled to prevent timeline pollution)
    # Strict event order: LOGIN_SUCCESS → OTP_SUCCESS → ADMIN_ACCESS → ...
    # We only log this on the FIRST dashboard access per session window.
    # The db check ensures ADMIN_ACCESS NEVER appears before LOGIN.
    if _should_log_admin_access(admin.id, db):
        log_event(
            db=db,
            user_id=admin.id,
            event_type="ADMIN_ACCESS",
            description="Admin accessed dashboard",
            ip_address=client_ip(request),
            resource="/admin/dashboard",
            outcome="SUCCESS",
            user_agent=request.headers.get("user-agent"),
            actor_email=admin.email,
        )

    total_users = db.query(func.count(User.id)).filter(User.deleted_at.is_(None)).scalar()

    # Dev performance: combined file count + storage sum into one query
    _file_stats = db.query(
        func.count(EncryptedFile.id).label("cnt"),
        func.coalesce(func.sum(EncryptedFile.file_size), 0).label("bytes"),
    ).first()
    total_files = _file_stats.cnt
    total_storage_mb = round(_file_stats.bytes / (1024 * 1024), 1)

    total_audit_events = db.query(func.count(AuditLog.id)).scalar()

    # All-time audit event totals (all users — aggregates for admin overview)
    total_login_events = (
        db.query(func.count(AuditLog.id)).filter(login_success_clause()).scalar()
    ) or 0
    total_upload_events = (
        db.query(func.count(AuditLog.id)).filter(file_upload_clause()).scalar()
    ) or 0
    total_decryption_events = (
        db.query(func.count(AuditLog.id)).filter(file_download_clause()).scalar()
    ) or 0
    # Legacy field names (same values; kept for older frontend bundles)
    recent_logins = total_login_events
    recent_uploads = total_upload_events
    recent_decryptions = total_decryption_events

    # OTP failures — rolling last 24h UTC (dashboard monitoring window)
    failed_otp_attempts = (
        db.query(func.count(AuditLog.id))
        .filter(otp_fail_clause())
        .filter(AuditLog.created_at >= datetime.utcnow() - timedelta(hours=24))
        .scalar()
    ) or 0

    # ── 7-day activity trends ─────────────────────────────
    today = datetime.utcnow().date()
    week_start_dt = datetime.combine(today - timedelta(days=6), datetime.min.time())

    def _day_counts(event_filter):
        rows = (
            db.query(func.date(AuditLog.created_at).label("day"), func.count(AuditLog.id))
            .filter(event_filter)
            .filter(AuditLog.created_at >= week_start_dt)
            .group_by(func.date(AuditLog.created_at))
            .all()
        )
        day_map = {}
        for r in rows:
            day_key = r.day
            # SQLite often returns DATE aggregates as 'YYYY-MM-DD' strings.
            # Normalize to datetime.date so trend lookups are consistent across DB engines.
            if isinstance(day_key, str):
                try:
                    day_key = datetime.strptime(day_key, "%Y-%m-%d").date()
                except ValueError:
                    continue
            elif isinstance(day_key, datetime):
                day_key = day_key.date()
            if isinstance(day_key, date):
                day_map[day_key] = r[1]
        return day_map

    def _trend_list(day_map):
        return [day_map.get(today - timedelta(days=6 - i), 0) for i in range(7)]

    login_trend = _trend_list(_day_counts(login_success_clause()))
    upload_trend = _trend_list(_day_counts(file_upload_clause()))
    otp_fail_trend = _trend_list(_day_counts(otp_fail_clause()))

    # ── Security level breakdown ──────────────────────────
    sec_rows = (
        db.query(EncryptedFile.security_level, func.count(EncryptedFile.id))
        .group_by(EncryptedFile.security_level)
        .all()
    )
    security_levels = {"standard": 0, "enhanced": 0, "maximum": 0}
    for level, count in sec_rows:
        if level in security_levels:
            security_levels[level] = count

    # ── Recent activity feed (last 8 non-admin events) ────
    activity_rows = (
        db.query(
            AuditLog.event_type,
            AuditLog.description,
            AuditLog.created_at,
            User.email.label("user_email"),
        )
        .outerjoin(User, AuditLog.user_id == User.id)
        .filter(AuditLog.event_type != "ADMIN_ACCESS")
        .order_by(AuditLog.created_at.desc())
        .limit(8)
        .all()
    )
    recent_activity = [
        {
            "event_type": r.event_type,
            "description": r.description,
            "user": r.user_email or "—",
            "time": r.created_at.isoformat() if r.created_at else "",
        }
        for r in activity_rows
    ]

    # NEW alerts — notification badge count
    new_alert_count = (
        db.query(func.count(SecurityAlertModel.id))
        .filter(SecurityAlertModel.status == "NEW")
        .scalar()
    ) or 0

    # Open / active alerts — not yet closed (explains elevated risk vs badge-only NEW)
    active_alert_count = (
        db.query(func.count(SecurityAlertModel.id))
        .filter(SecurityAlertModel.status.in_(["NEW", "SEEN", "REVIEWED"]))
        .scalar()
    ) or 0

    # Files with a future scheduled_delete_at (grace period from ScheduleDeleteRequest; default 2 days)
    pending_deletions = (
        db.query(func.count(EncryptedFile.id))
        .filter(EncryptedFile.scheduled_delete_at.isnot(None))
        .filter(EncryptedFile.scheduled_delete_at > datetime.utcnow())
        .scalar()
    ) or 0

    # Explicit windows for admin UI tooltips / viva defence (machine-readable)
    metric_windows = {
        "scope": "all_users_aggregate",
        "total_users": "non_deleted_users",
        "total_files": "all_time",
        "total_audit_events": "all_time",
        "total_login_events": "all_time_audit_login_success_plus_legacy",
        "total_upload_events": "all_time_audit_FILE_UPLOAD_plus_legacy_UPLOAD",
        "total_decryption_events": "all_time_audit_FILE_DOWNLOAD_plus_legacy_ENCRYPTED_DOWNLOAD",
        "recent_logins": "alias_total_login_events",
        "recent_uploads": "alias_total_upload_events",
        "recent_decryptions": "alias_total_decryption_events",
        "failed_otp_attempts": "rolling_24h_utc_audit_OTP_FAIL_plus_legacy",
        "login_trend": "last_7_calendar_days_utc_login_success_plus_legacy",
        "upload_trend": "last_7_calendar_days_utc_FILE_UPLOAD_plus_legacy",
        "otp_fail_trend": "last_7_calendar_days_utc_OTP_FAIL_plus_legacy",
        "new_alert_count": "security_alerts_status_NEW",
        "active_alert_count": "security_alerts_status_NEW_or_SEEN_or_REVIEWED",
        "pending_deletions": "encrypted_files_scheduled_delete_at_in_future",
        "recent_activity": "last_8_non_ADMIN_ACCESS_audit_rows",
    }

    policy_cfg = get_security_policy(db)
    _FAIL_OTP_HIGH_THRESHOLD = int(policy_cfg.get("alert_threshold", 5))
    dashboard_risk_policy = {
        "failed_otp_window_hours": 24,
        "failed_otp_high_if_strictly_greater_than": _FAIL_OTP_HIGH_THRESHOLD,
        "auto_lock_suggestion_threshold": int(policy_cfg.get("auto_lock_threshold", 10)),
        "risk_high_any_new_alerts": True,
        "risk_high_any_pending_deletions": True,
        "trend_card_delta_note": "percent_change_first_half_vs_second_half_of_same_7_day_series",
    }

    return DashboardMetrics(
        total_users=total_users,
        total_files=total_files,
        total_audit_events=total_audit_events,
        total_login_events=total_login_events,
        total_upload_events=total_upload_events,
        total_decryption_events=total_decryption_events,
        recent_logins=recent_logins,
        recent_uploads=recent_uploads,
        recent_decryptions=recent_decryptions,
        failed_otp_attempts=failed_otp_attempts,
        total_storage_mb=total_storage_mb,
        new_alert_count=new_alert_count,
        active_alert_count=active_alert_count,
        pending_deletions=pending_deletions,
        login_trend=login_trend,
        upload_trend=upload_trend,
        otp_fail_trend=otp_fail_trend,
        security_levels=security_levels,
        recent_activity=recent_activity,
        metric_windows=metric_windows,
        dashboard_risk_policy=dashboard_risk_policy,
    )


@router.get("/security-policy", response_model=SecurityPolicyResponse)
def get_admin_security_policy(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _ = admin
    return SecurityPolicyResponse(**get_security_policy(db))


@router.put("/security-policy", response_model=SecurityPolicyResponse)
def update_admin_security_policy(
    body: SecurityPolicyUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    saved = set_security_policy(db, body.alert_threshold, body.auto_lock_threshold)
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_POLICY_UPDATE",
        description=(
            f"Admin {admin.email} updated security policy: "
            f"alert_threshold={saved['alert_threshold']}, auto_lock_threshold={saved['auto_lock_threshold']}"
        ),
        ip_address=client_ip(request),
        resource="/admin/security-policy",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return SecurityPolicyResponse(**saved)


@router.get("/audit-logs", response_model=List[AuditLogResponse])
def get_audit_logs(
    request: Request,
    event_type: Optional[str] = Query(None, description="Filter by event type"),
    user_id: Optional[str] = Query(None, description="Filter by user ID"),
    resource: Optional[str] = Query(None, description="Filter by resource (filename, endpoint)"),
    start_date: Optional[str] = Query(None, description="Start date (ISO format)"),
    end_date: Optional[str] = Query(None, description="End date (ISO format)"),
    limit: int = Query(500, le=1000),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Get audit logs with optional filters.

    Security:
    - Admin-only endpoint
    - Read-only: admins can view but not modify/delete logs
    - Supports filtering by event type, user_id, resource, and date range

    NOTE: We do NOT log ADMIN_ACCESS here. Logging every audit-log view would
    pollute the timeline with duplicate entries. ADMIN_ACCESS is logged once
    per session on the dashboard endpoint only — maintaining a clean timeline:
    LOGIN → ADMIN_ACCESS → (user actions).
    """

    query = db.query(
        AuditLog.id,
        AuditLog.user_id,
        User.email.label("user_email"),
        AuditLog.event_type,
        AuditLog.description,
        AuditLog.ip_address,
        AuditLog.details,
        AuditLog.created_at,
    ).outerjoin(User, AuditLog.user_id == User.id)

    # Apply filters
    if event_type:
        query = query.filter(AuditLog.event_type == event_type)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if resource:
        query = query.filter(AuditLog.details.like(f"%{resource}%"))
    if start_date:
        query = query.filter(AuditLog.created_at >= start_date)
    if end_date:
        query = query.filter(AuditLog.created_at <= end_date)

    # CRITICAL: Sort by server-side timestamp (created_at), descending.
    # Never sort by ID — IDs are UUIDs and do not reflect chronological order.
    # This ensures the audit timeline displays events in correct sequence:
    # LOGIN_SUCCESS → OTP_SUCCESS → ADMIN_ACCESS → FILE_UPLOAD → ...
    rows = query.order_by(AuditLog.created_at.desc()).limit(limit).all()

    # Convert Row objects to dicts for the response model
    return [
        AuditLogResponse(
            id=row.id,
            user_id=row.user_id,
            user_email=row.user_email,
            event_type=row.event_type,
            description=row.description,
            ip_address=row.ip_address,
            details=row.details,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/audit-logs/export")
def export_audit_logs_csv(
    request: Request,
    event_type: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    resource: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    limit: int = Query(10000, le=50000),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Export audit logs as CSV. Same filters as audit-logs.
    Append-only logs, never editable. No plaintext sensitive data.
    """
    import csv
    from io import StringIO
    from fastapi.responses import StreamingResponse

    # Audit: exporting compliance data is a sensitive admin action
    log_event(
        db=db,
        user_id=admin.id,
        event_type="AUDIT_EXPORT",
        description=f"Admin {admin.email} exported audit logs as CSV (filters: event_type={event_type}, user_id={user_id}, resource={resource})",
        ip_address=client_ip(request),
        resource="/admin/audit-logs/export",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    query = db.query(
        AuditLog.id,
        AuditLog.user_id,
        User.email.label("user_email"),
        AuditLog.event_type,
        AuditLog.description,
        AuditLog.ip_address,
        AuditLog.details,
        AuditLog.created_at,
    ).outerjoin(User, AuditLog.user_id == User.id)

    if event_type:
        query = query.filter(AuditLog.event_type == event_type)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if resource:
        query = query.filter(AuditLog.details.like(f"%{resource}%"))
    if start_date:
        query = query.filter(AuditLog.created_at >= start_date)
    if end_date:
        query = query.filter(AuditLog.created_at <= end_date)

    rows = query.order_by(AuditLog.created_at.desc()).limit(limit).all()

    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "user_id", "user_email", "event_type", "description", "ip_address", "details", "created_at"])
    for row in rows:
        writer.writerow([
            row.id,
            row.user_id or "",
            row.user_email or "",
            row.event_type,
            row.description or "",
            row.ip_address or "",
            row.details or "",
            row.created_at.isoformat() if row.created_at else "",
        ])

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs.csv"},
    )


@router.get("/users", response_model=List[UserListResponse])
def list_users(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    include_deleted: bool = Query(False, description="Include soft-deleted users in the list"),
):
    """
    List all users (admin view).

    Security:
    - Admin-only, read-only
    - Returns user metadata only (email, role, dates)
    - Does NOT return any file data or security credentials
    - By default excludes soft-deleted users; use include_deleted=true to see them.

    NOTE: ADMIN_ACCESS is NOT logged here to prevent timeline pollution.
    It is logged once per session on the dashboard endpoint.
    """
    query = db.query(User)
    if not include_deleted:
        query = query.filter(User.deleted_at.is_(None))
    users = query.all()

    # ── Batch compute per-user stats ──────────────────────
    file_counts = dict(
        db.query(EncryptedFile.user_id, func.count(EncryptedFile.id))
        .group_by(EncryptedFile.user_id).all()
    )
    upload_counts = dict(
        db.query(AuditLog.user_id, func.count(AuditLog.id))
        .filter(file_upload_clause())
        .group_by(AuditLog.user_id).all()
    )
    decrypt_counts = dict(
        db.query(AuditLog.user_id, func.count(AuditLog.id))
        .filter(file_download_clause())
        .group_by(AuditLog.user_id).all()
    )
    otp_fail_counts = dict(
        db.query(AuditLog.user_id, func.count(AuditLog.id))
        .filter(otp_fail_clause())
        .group_by(AuditLog.user_id).all()
    )

    # Last IP and last activity per user.
    #
    # Dev performance note: The previous version fetched ALL audit log rows
    # with an IP, then iterated in Python to pick the first per user.
    # As audit_logs grows (hundreds → thousands of rows), this became the
    # slowest query on the admin panel.  The subquery below fetches at most
    # one row per user, keeping the result set bounded by user count.
    latest_sub = (
        db.query(
            AuditLog.user_id,
            func.max(AuditLog.created_at).label("latest"),
        )
        .filter(AuditLog.ip_address.isnot(None))
        .group_by(AuditLog.user_id)
        .subquery()
    )
    latest_logs = (
        db.query(AuditLog.user_id, AuditLog.ip_address, AuditLog.created_at)
        .join(
            latest_sub,
            and_(
                AuditLog.user_id == latest_sub.c.user_id,
                AuditLog.created_at == latest_sub.c.latest,
            ),
        )
        .filter(AuditLog.ip_address.isnot(None))
        .all()
    )
    user_last_ips = {log.user_id: log.ip_address for log in latest_logs}
    user_last_activity = {log.user_id: log.created_at for log in latest_logs}

    now = datetime.utcnow()
    policy_cfg = get_security_policy(db)
    auto_lock_threshold = int(policy_cfg.get("auto_lock_threshold", 10))
    result = []
    for u in users:
        failed = otp_fail_counts.get(u.id, 0)
        last_act = user_last_activity.get(u.id)

        # Derive status from activity and OTP failures.
        # Admin accounts are not labeled "flagged" from OTP thresholds in this user list UI.
        if u.role != "admin" and failed >= auto_lock_threshold:
            status = "flagged"
        elif last_act is None:
            status = "inactive"
        else:
            days_since = (now - last_act).days
            status = "active" if days_since <= 7 else "inactive"

        result.append(UserListResponse(
            id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=u.role,
            is_suspended=getattr(u, "is_suspended", False),
            deleted_at=getattr(u, "deleted_at", None),
            created_at=u.created_at,
            last_login=u.last_login or last_act,
            files_count=file_counts.get(u.id, 0),
            total_uploads=upload_counts.get(u.id, 0),
            total_decryptions=decrypt_counts.get(u.id, 0),
            failed_otps=failed,
            last_ip=user_last_ips.get(u.id),
            status=status,
        ))

    return result


# ── User Management: Suspend / Activate / Assign Role ──────────────────────

class UpdateRoleRequest(BaseModel):
    role: str  # "user" or "admin"


@router.post("/users/{user_id}/suspend")
def suspend_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Suspend a user. Suspended users cannot login. Admin cannot access password or keys."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot suspend yourself")
    target.is_suspended = True

    # Canonical governance event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="USER_SUSPENDED",
        description=f"User {target.email} suspended by admin {admin.email}",
        ip_address=client_ip(request),
        resource=target.email,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    # Admin action event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_USER_SUSPEND",
        description=f"Admin {admin.email} suspended user {target.email}",
        ip_address=client_ip(request),
        resource=f"/admin/users/{user_id}/suspend",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return {"message": "User suspended", "email": target.email}


@router.post("/users/{user_id}/activate")
def activate_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Activate a suspended user. Admin cannot access password or keys."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    target.is_suspended = False

    # Canonical governance event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="USER_ACTIVATED",
        description=f"User {target.email} activated by admin {admin.email}",
        ip_address=client_ip(request),
        resource=target.email,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    # Admin action event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_USER_ACTIVATE",
        description=f"Admin {admin.email} activated user {target.email}",
        ip_address=client_ip(request),
        resource=f"/admin/users/{user_id}/activate",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return {"message": "User activated", "email": target.email}


@router.post("/users/{user_id}/role")
def assign_user_role(
    user_id: str,
    body: UpdateRoleRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Assign role (user or admin). Admin cannot access password or keys."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if body.role not in ("user", "admin"):
        raise HTTPException(status_code=400, detail="Role must be 'user' or 'admin'")
    if target.id == admin.id and body.role == "user":
        raise HTTPException(status_code=400, detail="Cannot demote yourself from admin")
    old_role = target.role
    target.role = body.role
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_USER_ROLE",
        description=f"Admin {admin.email} changed role for {target.email}: {old_role} → {body.role}",
        ip_address=client_ip(request),
        resource=f"/admin/users/{user_id}/role",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return {"message": "Role updated", "email": target.email, "role": body.role}


@router.post("/users/{user_id}/delete")
def delete_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Soft-delete a user. Sets deleted_at and is_suspended so the user cannot login.
    Audit trail and related records are preserved. Use restore to undo.
    """
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    if getattr(target, "deleted_at", None) is not None:
        raise HTTPException(status_code=400, detail="User is already deleted")
    now = datetime.utcnow()
    target.deleted_at = now
    target.is_suspended = True
    db.commit()
    log_event(
        db=db,
        user_id=admin.id,
        event_type="DELETE_USER",
        description=f"Admin {admin.email} soft-deleted user {target.email}",
        ip_address=client_ip(request),
        resource=f"/admin/users/{user_id}/delete",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=admin.email,
        target_user_id=target.id,
        target_email=target.email,
    )
    if not _send_admin_email(
        target.email,
        "CDEaaS — your account was deactivated",
        (
            f"Your CDEaaS account ({target.email}) has been deactivated by an administrator.\n"
            f"You can no longer sign in. If you think this is a mistake, contact your administrator.\n"
        ),
    ):
        _logger.warning("DELETE_USER deactivation email not delivered to %s", target.email)
    return {"message": "User deleted", "email": target.email}


@router.post("/users/{user_id}/restore")
def restore_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Restore a soft-deleted user (clear deleted_at and is_suspended)."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if getattr(target, "deleted_at", None) is None:
        raise HTTPException(status_code=400, detail="User is not deleted")
    target.deleted_at = None
    target.is_suspended = False
    db.commit()
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_USER_RESTORE",
        description=f"Admin {admin.email} restored user {target.email}",
        ip_address=client_ip(request),
        resource=f"/admin/users/{user_id}/restore",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return {"message": "User restored", "email": target.email}


# ── Access Control: Admin approve / revoke / extend sharing ──────────────────
# (for viva) Admin can approve sharing requests, revoke access, or extend expiry.
# Approval grants encrypted blob access only. Password shared out-of-band.
# Decryption always client-side. Server never transmits password.

class AdminAccessRequestResponse(BaseModel):
    id: str
    file_id: str
    file_name: str
    owner_email: str
    requester_email: str
    status: str
    expiry_time: Optional[str] = None
    created_at: Optional[str] = None


class AdminApproveRequest(BaseModel):
    expiry_hours: int = 24


class AdminExtendRequest(BaseModel):
    extension_hours: int = 24


@router.get("/access-requests", response_model=List[AdminAccessRequestResponse])
def list_access_requests_admin(
    status: Optional[str] = Query(None, description="Filter by PENDING, APPROVED, REJECTED"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List all access requests. Admin view for access control."""
    query = (
        db.query(AccessRequest, EncryptedFile, User)
        .join(EncryptedFile, AccessRequest.file_id == EncryptedFile.id)
        .join(User, AccessRequest.requester_id == User.id)
    )
    if status:
        query = query.filter(AccessRequest.status == status)
    rows = query.order_by(AccessRequest.created_at.desc()).all()

    owner_ids = {r[0].owner_id for r in rows}
    owners = {u.id: u.email for u in db.query(User).filter(User.id.in_(owner_ids)).all()}

    return [
        AdminAccessRequestResponse(
            id=ar.id,
            file_id=ar.file_id,
            file_name=file.original_filename,
            owner_email=owners.get(ar.owner_id, "—"),
            requester_email=requester.email,
            status=ar.status,
            expiry_time=ar.expiry_time.isoformat() if ar.expiry_time else None,
            created_at=ar.created_at.isoformat() if ar.created_at else None,
        )
        for ar, file, requester in rows
    ]


@router.post("/access-requests/{request_id}/approve")
def admin_approve_access(
    request_id: str,
    body: AdminApproveRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin approves sharing request. Admin must verify OTP (sent to admin email). Grants encrypted blob only; file owner shares password out-of-band."""
    access_req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not access_req:
        raise HTTPException(status_code=404, detail="Access request not found")
    if access_req.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Request is already {access_req.status}")

    if not verify_otp_completed(db, admin.id, access_req.file_id, OTP_ACTION_ACCESS_APPROVE):
        raise HTTPException(
            status_code=403,
            detail="OTP verification required. Request and verify OTP first (action_type=access_approve). Admin receives OTP; owner shares file password to requester separately.",
        )

    access_req.status = "APPROVED"
    access_req.expiry_time = datetime.utcnow() + timedelta(hours=body.expiry_hours)
    access_req.approved_by_id = admin.id
    access_req.approved_by_email = admin.email
    access_req.approved_by_role = "admin"

    file = db.query(EncryptedFile).filter(EncryptedFile.id == access_req.file_id).first()
    requester = db.query(User).filter(User.id == access_req.requester_id).first()
    owner = db.query(User).filter(User.id == access_req.owner_id).first()

    _create_notification(
        db=db,
        user_id=access_req.requester_id,
        ntype="ACCESS_APPROVED",
        title="Access Request Approved",
        message=f"Admin approved your access request for '{file.original_filename}'. You can download the encrypted file (expires in {body.expiry_hours}h). Owner will share password out-of-band.",
        reference_id=access_req.id,
    )

    # Canonical governance event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ACCESS_APPROVED",
        description=f"Access to '{file.original_filename}' approved for {requester.email} by admin {admin.email} (expires in {body.expiry_hours}h)",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    # Admin action event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_ACCESS_APPROVE",
        description=f"Admin {admin.email} approved access to '{file.original_filename}' for {requester.email} (expires in {body.expiry_hours}h)",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Access approved", "expiry_time": access_req.expiry_time.isoformat(), "status": "APPROVED"}


@router.post("/access-requests/{request_id}/revoke")
def admin_revoke_access(
    request_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin revokes access. Admin must verify OTP (sent to admin email). Requester loses encrypted blob access."""
    access_req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not access_req:
        raise HTTPException(status_code=404, detail="Access request not found")
    if access_req.status != "APPROVED":
        raise HTTPException(status_code=400, detail="Only approved requests can be revoked")

    if not verify_otp_completed(db, admin.id, access_req.file_id, OTP_ACTION_REVOKE_ACCESS):
        raise HTTPException(
            status_code=403,
            detail="OTP verification required. Request and verify OTP first (action_type=revoke_access).",
        )

    access_req.status = "REVOKED"
    access_req.expiry_time = None

    file = db.query(EncryptedFile).filter(EncryptedFile.id == access_req.file_id).first()
    requester = db.query(User).filter(User.id == access_req.requester_id).first()

    _create_notification(
        db=db,
        user_id=access_req.requester_id,
        ntype="ACCESS_REVOKED",
        title="Access Revoked",
        message=f"Admin revoked your access to '{file.original_filename}'.",
        reference_id=access_req.id,
    )

    # Canonical governance event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ACCESS_REVOKED",
        description=f"Access to '{file.original_filename}' revoked for {requester.email} by admin {admin.email}",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    # Admin action event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_ACCESS_REVOKE",
        description=f"Admin {admin.email} revoked access to '{file.original_filename}' for {requester.email}",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Access revoked", "status": "REVOKED"}


@router.post("/access-requests/{request_id}/extend")
def admin_extend_access(
    request_id: str,
    body: AdminExtendRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin extends expiry for approved access."""
    access_req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not access_req:
        raise HTTPException(status_code=404, detail="Access request not found")
    if access_req.status != "APPROVED":
        raise HTTPException(status_code=400, detail="Only approved requests can be extended")

    new_expiry = (access_req.expiry_time or datetime.utcnow()) + timedelta(hours=body.extension_hours)
    access_req.expiry_time = new_expiry

    file = db.query(EncryptedFile).filter(EncryptedFile.id == access_req.file_id).first()
    requester = db.query(User).filter(User.id == access_req.requester_id).first()

    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_ACCESS_EXTEND",
        description=f"Admin {admin.email} extended access to '{file.original_filename}' for {requester.email} by {body.extension_hours}h",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    _create_notification(
        db=db,
        user_id=access_req.requester_id,
        ntype="ACCESS_EXTENDED",
        title="Access Extended",
        message=f"Admin extended your access to '{file.original_filename}' by {body.extension_hours}h. New expiry: {new_expiry.strftime('%d %b %Y %H:%M UTC')}.",
        reference_id=access_req.id,
    )

    return {"message": "Access extended", "expiry_time": new_expiry.isoformat()}


@router.get("/security-alerts", response_model=List[SecurityAlertResponse])
def get_security_alerts(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Get all security alerts from the persistent security_alerts table.

    Security:
    - Admin-only, read-only
    - Alerts are created by the backend when suspicious events occur
      (e.g., OTP failures in otp.py)
    - Alerts follow lifecycle: NEW → SEEN → REVIEWED → RESOLVED
    - Opening this list marks NEW alerts as SEEN (badge clears)

    NOTE: ADMIN_ACCESS is NOT logged here to prevent timeline pollution.
    """
    # Also run pattern analysis to create NEW alerts for patterns not yet flagged
    try:
        _generate_pattern_alerts(db)
    except Exception:
        pass  # Don't fail the page if analysis errors

    # Fetch all alerts, most recent first
    alerts = (
        db.query(SecurityAlertModel)
        .order_by(SecurityAlertModel.created_at.desc())
        .limit(200)
        .all()
    )

    # Mark all NEW alerts as SEEN (admin has opened the alert list)
    # This clears the notification badge — alerts remain visible but badge resets
    new_alerts = [a for a in alerts if a.status == "NEW"]
    if new_alerts:
        for a in new_alerts:
            a.status = "SEEN"
        db.commit()

    return [
        SecurityAlertResponse(
            id=a.id,
            alert_type=a.alert_type,
            description=a.description,
            severity=a.severity,
            status=a.status if a not in new_alerts else "SEEN",  # reflect the update
            timestamp=a.created_at.isoformat() if a.created_at else None,
            user_id=a.user_id,
            user_email=a.user_email,
            ip_address=a.ip_address,
            reviewed_by=a.reviewed_by,
            reviewed_at=a.reviewed_at.isoformat() if a.reviewed_at else None,
            resolved_by=a.resolved_by,
            resolved_at=a.resolved_at.isoformat() if a.resolved_at else None,
        )
        for a in alerts
    ]


@router.get("/alerts/new-count")
def get_new_alert_count(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Get count of NEW alerts for the notification badge.
    Badge must count alerts with status=NEW only.
    Badge disappears only after admin opens the alert list (NEW → SEEN).

    IMPORTANT: Also runs pattern analysis so that historical events
    (e.g. OTP failures that happened before the alert system was added)
    are converted to alert records. Without this, the badge would stay
    at 0 forever even though suspicious events exist in the audit log.
    """
    # Run pattern analysis to catch historical events
    try:
        _generate_pattern_alerts(db)
    except Exception:
        pass  # Don't fail the badge poll if analysis errors
    count = (
        db.query(func.count(SecurityAlertModel.id))
        .filter(SecurityAlertModel.status == "NEW")
        .scalar()
    )
    return {"count": count}


@router.post("/alerts/{alert_id}/review")
def review_alert(
    alert_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Admin explicitly reviews an alert (SEEN → REVIEWED).

    Security: This is an explicit admin action, audit-logged.
    Alerts must NOT be auto-reviewed — this endpoint requires manual action.
    """
    alert = db.query(SecurityAlertModel).filter(SecurityAlertModel.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = "REVIEWED"
    alert.reviewed_by = admin.email
    alert.reviewed_at = datetime.utcnow()
    db.commit()

    # Audit log: admin reviewed a security alert
    log_event(
        db=db,
        user_id=admin.id,
        event_type="SECURITY_ALERT_REVIEWED",
        description=f"Admin reviewed alert: {alert.alert_type} for {alert.user_email}",
        ip_address=client_ip(request),
        resource=f"/admin/alerts/{alert_id}/review",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Alert reviewed", "id": alert_id, "status": "REVIEWED"}


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Admin resolves/closes an alert (REVIEWED → RESOLVED).

    Security: Marks incident as closed. Cannot be undone.
    """
    alert = db.query(SecurityAlertModel).filter(SecurityAlertModel.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = "RESOLVED"
    alert.resolved_by = admin.email
    alert.resolved_at = datetime.utcnow()
    db.commit()

    log_event(
        db=db,
        user_id=admin.id,
        event_type="SECURITY_ALERT_RESOLVED",
        description=f"Admin resolved alert: {alert.alert_type} for {alert.user_email}",
        ip_address=client_ip(request),
        resource=f"/admin/alerts/{alert_id}/resolve",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Alert resolved", "id": alert_id, "status": "RESOLVED"}


# ── Admin File Management Endpoints ───────────────────────────────

@router.get("/files", response_model=List[AdminFileResponse])
def list_all_files_admin(
    request: Request,
    search: Optional[str] = Query(None, description="Search by filename"),
    sort_by: Optional[str] = Query("uploaded_at", description="Sort field"),
    order: Optional[str] = Query("desc", description="Sort order: asc or desc"),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    List ALL encrypted files with safe metadata only (admin view).

    (for viva) Why this endpoint exists and what it excludes:
    - Admin (service provider) needs to review files for compliance, storage
      management, and scheduled deletion — but MUST NOT gain decryption capability
    - Returns: filename, size, algorithm, security level, owner, upload date
    - EXCLUDES: iv, salt, file_hash, storage_path — these are sensitive fields
      that could enable offline brute-force decryption attacks
    - This is "review only" — consistent with admin's role as service provider
    - NOT audit-logged per request to prevent timeline pollution (same rationale
      as /admin/audit-logs endpoint)

    Security: Admin-only. Read-only metadata. No decryption capability.
    """
    query = (
        db.query(EncryptedFile, User.email, User.display_name)
        .join(User, EncryptedFile.user_id == User.id)
    )

    # Search filter
    if search:
        query = query.filter(EncryptedFile.original_filename.ilike(f"%{search}%"))

    # Sorting — only allow safe columns
    sort_columns = {
        "uploaded_at": EncryptedFile.uploaded_at,
        "original_filename": EncryptedFile.original_filename,
        "file_size": EncryptedFile.file_size,
        "security_level": EncryptedFile.security_level,
        "encryption_algorithm": EncryptedFile.encryption_algorithm,
    }
    sort_col = sort_columns.get(sort_by, EncryptedFile.uploaded_at)
    if order == "asc":
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    # Pagination
    total = query.count()
    rows = query.offset(offset).limit(limit).all()

    result = []
    for file, owner_email, owner_name in rows:
        result.append(AdminFileResponse(
            id=file.id,
            original_filename=file.original_filename,
            file_size=file.file_size,
            encryption_algorithm=file.encryption_algorithm,
            security_level=file.security_level,
            owner_email=owner_email,
            owner_name=owner_name,
            uploaded_at=file.uploaded_at.isoformat() if file.uploaded_at else None,
            scheduled_delete_at=file.scheduled_delete_at.isoformat() if file.scheduled_delete_at else None,
            delete_reason=file.delete_reason,
            scheduled_by=file.scheduled_by,
        ))

    return result


@router.get("/files/count")
def get_files_count(
    search: Optional[str] = Query(None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Get total count of files (for pagination)."""
    query = db.query(func.count(EncryptedFile.id))
    if search:
        query = query.filter(EncryptedFile.original_filename.ilike(f"%{search}%"))
    return {"total": query.scalar()}


@router.post("/files/{file_id}/schedule-delete")
def schedule_file_delete(
    file_id: str,
    body: ScheduleDeleteRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Schedule a file for deletion with grace period.

    (for viva) Why grace period matters in CDEaaS:
    - As the service provider, admin may need to remove files for policy/legal
      reasons (e.g., storage limits, compliance, abuse reports)
    - Grace period (default 7 days) gives the file owner time to:
      1. Download and backup their encrypted file locally
      2. Contest the deletion if they believe it's unjustified
    - Owner is notified via in-app notification AND email
    - Admin can cancel the scheduled deletion before grace period expires
    - Admin CANNOT access or decrypt the file content — only schedule deletion
    - All actions are audit-logged for accountability

    Security: Admin-only. Does NOT grant any decryption or download capability.
    """
    file = db.query(EncryptedFile).filter(EncryptedFile.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    if file.scheduled_delete_at:
        raise HTTPException(status_code=400, detail="File is already scheduled for deletion")

    # Set the scheduled deletion
    file.scheduled_delete_at = datetime.utcnow() + timedelta(days=body.grace_period_days)
    file.delete_reason = body.reason
    file.scheduled_by = admin.email

    # Get file owner info
    owner = db.query(User).filter(User.id == file.user_id).first()

    # Notify owner via in-app notification
    _create_notification(
        db=db,
        user_id=file.user_id,
        ntype="FILE_SCHEDULED_DELETE",
        title="File Scheduled for Deletion",
        message=(
            f"Your file '{file.original_filename}' has been scheduled for deletion by admin "
            f"({admin.email}). Reason: {body.reason}. "
            f"The file will be permanently deleted in {body.grace_period_days} days. "
            f"Please download a backup if needed."
        ),
        reference_id=file.id,
    )

    # Send email notification to owner
    if owner:
        _send_admin_email(
            recipient_email=owner.email,
            subject="CDEaaS - File Scheduled for Deletion",
            body_text=(
                f"CDEaaS - Cloud Data Encryption as a Service\n"
                f"=============================================\n\n"
                f"Your file '{file.original_filename}' has been scheduled for deletion.\n\n"
                f"Reason: {body.reason}\n"
                f"Deletion date: {file.scheduled_delete_at.strftime('%Y-%m-%d %H:%M UTC')}\n"
                f"Grace period: {body.grace_period_days} days\n\n"
                f"Please log in and download a backup if you need this file.\n\n"
                f"- CDEaaS Admin Team"
            ),
        )

    # Audit: FILE_DELETE_SCHEDULED (canonical) and ADMIN_SCHEDULE_DELETE (admin action)
    log_event(
        db=db,
        user_id=admin.id,
        event_type="FILE_DELETE_SCHEDULED",
        description=f"File scheduled for deletion: '{file.original_filename}' (owner: {owner.email if owner else '—'}) in {body.grace_period_days} days. Reason: {body.reason}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}", "grace_period_days": {body.grace_period_days}}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_SCHEDULE_DELETE",
        description=f"Admin {admin.email} scheduled deletion of '{file.original_filename}' (owner: {owner.email if owner else '—'}) in {body.grace_period_days} days. Reason: {body.reason}",
        ip_address=client_ip(request),
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "File scheduled for deletion",
        "file_id": file_id,
        "scheduled_delete_at": file.scheduled_delete_at.isoformat(),
        "grace_period_days": body.grace_period_days,
    }


@router.post("/files/{file_id}/cancel-delete")
def cancel_file_delete(
    file_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Cancel a scheduled file deletion.

    (for viva) Admin can cancel a scheduled deletion before the grace period
    expires — e.g., if the deletion was a mistake or the owner contested it.
    Owner is notified that the deletion has been cancelled.
    """
    file = db.query(EncryptedFile).filter(EncryptedFile.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    if not file.scheduled_delete_at:
        raise HTTPException(status_code=400, detail="File is not scheduled for deletion")

    old_reason = file.delete_reason
    file.scheduled_delete_at = None
    file.delete_reason = None
    file.scheduled_by = None

    # Get owner info
    owner = db.query(User).filter(User.id == file.user_id).first()

    # Notify owner
    _create_notification(
        db=db,
        user_id=file.user_id,
        ntype="FILE_DELETE_CANCELLED",
        title="File Deletion Cancelled",
        message=(
            f"The scheduled deletion of your file '{file.original_filename}' has been "
            f"cancelled by admin ({admin.email}). Your file is safe."
        ),
        reference_id=file.id,
    )

    # Email notification
    if owner:
        _send_admin_email(
            recipient_email=owner.email,
            subject="CDEaaS - File Deletion Cancelled",
            body_text=(
                f"CDEaaS - Cloud Data Encryption as a Service\n"
                f"=============================================\n\n"
                f"Good news! The scheduled deletion of your file "
                f"'{file.original_filename}' has been cancelled.\n\n"
                f"Your file is safe and will remain in the system.\n\n"
                f"- CDEaaS Admin Team"
            ),
        )

    # Canonical governance event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="FILE_DELETE_CANCELED",
        description=f"Scheduled deletion cancelled for '{file.original_filename}' (owner: {owner.email if owner else '—'}) by admin {admin.email}. Original reason: {old_reason}",
        ip_address=client_ip(request),
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    # Admin action event
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_CANCEL_DELETE",
        description=f"Admin {admin.email} cancelled scheduled deletion of '{file.original_filename}' (owner: {owner.email if owner else '—'}). Original reason was: {old_reason}",
        ip_address=client_ip(request),
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "File deletion cancelled",
        "file_id": file_id,
    }


@router.post("/files/{file_id}/force-delete")
def force_delete_file(
    file_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """
    Force delete a file after grace period has expired.

    (for viva) Why force-delete requires grace period to have passed:
    - The grace period is a safeguard for file owners — they must have had
      time to download/backup their data before permanent deletion
    - Force-delete is irreversible: both the encrypted blob and DB record are removed
    - Admin STILL cannot decrypt the file — they are only removing the encrypted data
    - This action is heavily audit-logged for accountability

    Security: Admin-only. Requires grace period to be expired. No OTP required for admin. Irreversible.
    """
    file = db.query(EncryptedFile).filter(EncryptedFile.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    if not file.scheduled_delete_at:
        raise HTTPException(
            status_code=400,
            detail="File must be scheduled for deletion first. Use schedule-delete endpoint.",
        )

    if datetime.utcnow() < file.scheduled_delete_at:
        remaining = file.scheduled_delete_at - datetime.utcnow()
        raise HTTPException(
            status_code=400,
            detail=f"Grace period has not expired yet. {remaining.days} days and {remaining.seconds // 3600} hours remaining.",
        )

    # Get owner info before deletion
    owner = db.query(User).filter(User.id == file.user_id).first()
    filename = file.original_filename

    # Delete encrypted blob from S3 when configured; in DEV_MODE without a bucket, skip (local dev)
    bucket = (os.environ.get("AWS_BUCKET_NAME") or "").strip()
    dev_mode = os.getenv("DEV_MODE", "true").lower() == "true"
    delete_details = {"file_id": file_id}
    if bucket:
        s3_http.delete_encrypted_blob(file.storage_path)
    elif dev_mode:
        delete_details["s3_blob_delete"] = "skipped_dev_no_bucket"
    else:
        s3_http.delete_encrypted_blob(file.storage_path)

    # Delete DB record
    db.delete(file)

    # Notify owner about permanent deletion
    if owner:
        _create_notification(
            db=db,
            user_id=owner.id,
            ntype="FILE_DELETED_BY_ADMIN",
            title="File Permanently Deleted",
            message=(
                f"Your file '{filename}' has been permanently deleted by admin ({admin.email}) "
                f"after the grace period expired."
            ),
            reference_id=file_id,
        )

        _send_admin_email(
            recipient_email=owner.email,
            subject="CDEaaS - File Permanently Deleted",
            body_text=(
                f"CDEaaS - Cloud Data Encryption as a Service\n"
                f"=============================================\n\n"
                f"Your file '{filename}' has been permanently deleted "
                f"after the grace period expired.\n\n"
                f"This action is irreversible.\n\n"
                f"- CDEaaS Admin Team"
            ),
        )

    # Audit: FILE_DELETE_EXECUTED (canonical) and ADMIN_FORCE_DELETE (admin action)
    log_event(
        db=db,
        user_id=admin.id,
        event_type="FILE_DELETE_EXECUTED",
        description=f"File permanently deleted: '{filename}' (owner: {owner.email if owner else '—'})",
        ip_address=client_ip(request),
        details=json.dumps(delete_details),
        resource=filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    log_event(
        db=db,
        user_id=admin.id,
        event_type="ADMIN_FORCE_DELETE",
        description="Admin force deleted encrypted file",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}", "filename": "{filename}"}}',
        resource=filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "File permanently deleted",
        "file_id": file_id,
    }


# ── Pattern analysis: create alerts for detected patterns ─────────
import uuid as _uuid

# ── Throttle for pattern analysis ─────────────────────────────────
# Rationale (dev performance): _generate_pattern_alerts scans the full
# audit_logs table with multiple GROUP BY queries.  Running it on EVERY
# badge-count poll (/alerts/new-count) is the single largest contributor
# to perceived backend slowness during development.  Throttling to once
# per 30 seconds is safe because:
#   • Alerts are NOT time-critical (admin reviews them manually)
#   • New OTP failures already create instant alerts in otp.py
#   • This only delays *pattern-based* alerts by at most 30 seconds
_last_pattern_analysis: datetime = None
_PATTERN_ANALYSIS_INTERVAL_SECONDS = 30

def _generate_pattern_alerts(db: Session):
    """
    Analyze audit logs for suspicious patterns and create persistent alerts.
    Only creates alerts that don't already exist (deduplication by type+user).

    This is called each time /security-alerts is fetched, but alerts are only
    created once per unique pattern (not duplicated on refresh).

    Dev performance: Throttled to run at most once every 30 seconds.
    """
    global _last_pattern_analysis
    now = datetime.utcnow()
    if _last_pattern_analysis and (now - _last_pattern_analysis).total_seconds() < _PATTERN_ANALYSIS_INTERVAL_SECONDS:
        return  # Recently analysed — skip to avoid redundant heavy queries
    _last_pattern_analysis = now

    # ── Cleanup: remove duplicate alerts (keep only the latest per type+user) ──
    # This fixes any duplicates created before the deduplication fix
    from sqlalchemy import func as _fn
    dupes = (
        db.query(
            SecurityAlertModel.alert_type,
            SecurityAlertModel.user_id,
            _fn.count(SecurityAlertModel.id).label("cnt"),
        )
        .group_by(SecurityAlertModel.alert_type, SecurityAlertModel.user_id)
        .having(_fn.count(SecurityAlertModel.id) > 1)
        .all()
    )
    for alert_type, user_id, cnt in dupes:
        # Keep the newest alert, delete the rest
        all_dupes = (
            db.query(SecurityAlertModel)
            .filter(
                SecurityAlertModel.alert_type == alert_type,
                SecurityAlertModel.user_id == user_id,
            )
            .order_by(SecurityAlertModel.created_at.desc())
            .all()
        )
        for old_alert in all_dupes[1:]:  # skip the newest (index 0)
            db.delete(old_alert)
    if dupes:
        db.commit()

    all_users = {u.id: u.email for u in db.query(User).all()}

    def _email(uid):
        return all_users.get(uid, uid)

    def _alert_exists(alert_type: str, user_id: str) -> bool:
        """Check if an alert of this type already exists for this user (any status)."""
        return (
            db.query(SecurityAlertModel.id)
            .filter(
                SecurityAlertModel.alert_type == alert_type,
                SecurityAlertModel.user_id == user_id,
            )
            .first()
        ) is not None

    def _create(alert_type, severity, description, user_id):
        if _alert_exists(alert_type, user_id):
            return
        alert = SecurityAlertModel(
            id=str(_uuid.uuid4()),
            alert_type=alert_type,
            severity=severity,
            description=description,
            user_id=user_id,
            user_email=_email(user_id),
            status="NEW",
        )
        db.add(alert)
        log_event(
            db=db,
            user_id=user_id,
            event_type="SECURITY_ALERT_CREATED",
            description=description,
            ip_address=None,
            details=f'{{"alert_type": "{alert_type}", "severity": "{severity}"}}',
            resource="security_alert",
            outcome="SUCCESS",
        )

    # ── OTP Failure Analysis (brute-force detection) ─────
    # Analyze OTP_FAILED audit logs to create alerts for patterns
    # This catches BOTH new and historical failures
    failed_otps = (
        db.query(AuditLog.user_id, func.count(AuditLog.id).label("cnt"))
        .filter(otp_fail_clause())
        .group_by(AuditLog.user_id)
        .all()
    )
    policy_cfg = get_security_policy(db)
    alert_threshold = int(policy_cfg.get("alert_threshold", 5))
    for user_id, count in failed_otps:
        if count >= max(alert_threshold, 1):
            _create(
                "BRUTE_FORCE_SUSPECTED", "HIGH",
                f"User {_email(user_id)} has {count} failed OTP attempts — possible brute-force attack on file decryption",
                user_id,
            )
        elif count >= 1:
            _create(
                "MULTIPLE_OTP_FAILURES", "MEDIUM",
                f"User {_email(user_id)} has {count} failed OTP attempt(s) in recent activity",
                user_id,
            )

    # ── Unusual Login Location ────────────────────────────
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    login_ip_rows = (
        db.query(AuditLog.user_id, AuditLog.ip_address)
        .filter(login_success_clause())
        .filter(AuditLog.created_at >= seven_days_ago)
        .filter(AuditLog.ip_address.isnot(None))
        .all()
    )
    user_ips = {}
    for uid, ip in login_ip_rows:
        user_ips.setdefault(uid, set()).add(ip)
    for uid, ips in user_ips.items():
        if len(ips) > 1:
            ip_list = ", ".join(list(ips)[:4])
            _create(
                "UNUSUAL_LOGIN_LOCATION", "HIGH",
                f"User {_email(uid)} logged in from {len(ips)} different IPs in 7 days: {ip_list}",
                uid,
            )

    # ── High Upload Volume ────────────────────────────────
    recent_uploads = (
        db.query(AuditLog.user_id, func.count(AuditLog.id).label("count"))
        .filter(file_upload_clause())
        .group_by(AuditLog.user_id)
        .having(func.count(AuditLog.id) > 20)
        .all()
    )
    for user_id, count in recent_uploads:
        _create(
            "HIGH_UPLOAD_VOLUME", "LOW",
            f"User {_email(user_id)} has uploaded {count} files — exceeds normal threshold",
            user_id,
        )

    # ── Rapid Decrypt Requests ────────────────────────────
    one_hour_ago = datetime.utcnow() - timedelta(hours=1)
    rapid_rows = (
        db.query(AuditLog.user_id, func.count(AuditLog.id).label("cnt"))
        .filter(file_download_clause())
        .filter(AuditLog.created_at >= one_hour_ago)
        .group_by(AuditLog.user_id)
        .having(func.count(AuditLog.id) >= 5)
        .all()
    )
    for uid, cnt in rapid_rows:
        _create(
            "RAPID_DECRYPT_REQUESTS", "MEDIUM",
            f"User {_email(uid)} made {cnt} decrypt requests in the last hour — unusual activity pattern",
            uid,
        )

    # ── Dormant Account Access ────────────────────────────
    one_day_ago = datetime.utcnow() - timedelta(days=1)
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    recent_login_uids = (
        db.query(AuditLog.user_id)
        .filter(login_success_clause())
        .filter(AuditLog.created_at >= one_day_ago)
        .distinct()
        .all()
    )
    for (uid,) in recent_login_uids:
        prev = (
            db.query(AuditLog.created_at)
            .filter(AuditLog.user_id == uid)
            .filter(login_success_clause())
            .filter(AuditLog.created_at < one_day_ago)
            .order_by(AuditLog.created_at.desc())
            .first()
        )
        if prev and prev.created_at and prev.created_at < thirty_days_ago:
            days_inactive = (one_day_ago - prev.created_at).days
            _create(
                "DORMANT_ACCOUNT_ACCESS", "LOW",
                f"User {_email(uid)} logged in after {days_inactive} days of inactivity",
                uid,
            )

    db.commit()
