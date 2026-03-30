from sqlalchemy.orm import Session

from app.models.system_setting import SystemSetting

DEFAULT_ALERT_THRESHOLD = 5
DEFAULT_AUTO_LOCK_THRESHOLD = 10

_ALERT_KEY = "security.alert_threshold"
_AUTO_LOCK_KEY = "security.auto_lock_threshold"


def _to_int(value: str, fallback: int) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return fallback


def get_security_policy(db: Session) -> dict:
    rows = (
        db.query(SystemSetting)
        .filter(SystemSetting.key.in_([_ALERT_KEY, _AUTO_LOCK_KEY]))
        .all()
    )
    kv = {r.key: r.value for r in rows}
    return {
        "alert_threshold": _to_int(kv.get(_ALERT_KEY, DEFAULT_ALERT_THRESHOLD), DEFAULT_ALERT_THRESHOLD),
        "auto_lock_threshold": _to_int(kv.get(_AUTO_LOCK_KEY, DEFAULT_AUTO_LOCK_THRESHOLD), DEFAULT_AUTO_LOCK_THRESHOLD),
    }


def set_security_policy(db: Session, alert_threshold: int, auto_lock_threshold: int) -> dict:
    data = {
        _ALERT_KEY: str(int(alert_threshold)),
        _AUTO_LOCK_KEY: str(int(auto_lock_threshold)),
    }
    for key, value in data.items():
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = value
        else:
            db.add(SystemSetting(key=key, value=value))
    db.commit()
    return {
        "alert_threshold": int(alert_threshold),
        "auto_lock_threshold": int(auto_lock_threshold),
    }
