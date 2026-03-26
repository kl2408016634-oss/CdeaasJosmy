"""
Security Alert Model

Security Design Notes (for viva):
- Alerts are created automatically when suspicious patterns are detected
  (e.g., multiple OTP failures → possible brute-force)
- Alerts follow a mandatory lifecycle: NEW → SEEN → REVIEWED → RESOLVED
- Only admins can advance the lifecycle; alerts are NEVER auto-reviewed
- This ensures every security incident requires explicit human acknowledgment
- The status field prevents the auto-review bug where alerts disappeared
  immediately after creation

Why backend-persistent alerts matter:
- localStorage-based review tracking was lost on browser clear
- Multiple admins couldn't share alert state
- No audit trail for who reviewed which alert
"""

from sqlalchemy import Column, String, DateTime, Text
from sqlalchemy.sql import func
from app.database import Base


class SecurityAlertModel(Base):
    __tablename__ = "security_alerts"

    id = Column(String(36), primary_key=True)          # UUID
    alert_type = Column(String(50), nullable=False)     # BRUTE_FORCE_SUSPECTED, MULTIPLE_OTP_FAILURES, etc.
    severity = Column(String(10), nullable=False)       # HIGH, MEDIUM, LOW
    description = Column(Text, nullable=False)
    user_id = Column(String(36), nullable=True)         # The user who triggered the alert
    user_email = Column(String(255), nullable=True)
    ip_address = Column(String(45), nullable=True)

    # Lifecycle: NEW → SEEN → REVIEWED → RESOLVED
    # NEW:      Alert just created, admin has not opened alert list
    # SEEN:     Admin opened the alert list (badge clears)
    # REVIEWED: Admin explicitly clicked "Review" on this alert
    # RESOLVED: Admin marked the alert as resolved (incident closed)
    status = Column(String(20), nullable=False, default="NEW")

    # Audit fields for review/resolve actions
    reviewed_by = Column(String(255), nullable=True)    # Admin email who reviewed
    reviewed_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(255), nullable=True)    # Admin email who resolved
    resolved_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
