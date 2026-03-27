"""
One-time migration: add OTP step-up columns (action_type, login_token, nullable file_id).
Run from backend dir: python migrate_otp_stepup.py
Uses DATABASE_URL or default SQLite cdeaas.db.
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.getenv("DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'cdeaas.db')}")
if db_path.startswith("sqlite:///"):
    db_path = db_path.replace("sqlite:///", "")

if not os.path.isfile(db_path):
    print("No database file found. Run the app to create tables (create_tables.sql or ORM).")
    exit(0)

conn = sqlite3.connect(db_path)
cur = conn.cursor()

# Check current schema
cur.execute("PRAGMA table_info(otp_verifications)")
rows = cur.fetchall()
cols = [r[1] for r in rows]
file_id_notnull = None
for r in rows:
    if r[1] == "file_id":
        file_id_notnull = r[3]  # 0 = NOT NULL, 1 = nullable
        break

# Add new columns if missing
if "action_type" not in cols:
    cur.execute("ALTER TABLE otp_verifications ADD COLUMN action_type VARCHAR(32) DEFAULT 'decrypt'")
    print("Added action_type.")
if "login_token" not in cols:
    cur.execute("ALTER TABLE otp_verifications ADD COLUMN login_token VARCHAR(64)")
    print("Added login_token.")
conn.commit()

# SQLite cannot ALTER column to NULL; recreate table if file_id is still NOT NULL (notnull=1)
if file_id_notnull == 1:

    # Recreate table with nullable file_id
    cur.execute("""
        CREATE TABLE otp_verifications_new (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            file_id VARCHAR(36),
            action_type VARCHAR(32) DEFAULT 'decrypt',
            otp_hash VARCHAR(64) NOT NULL,
            login_token VARCHAR(64) UNIQUE,
            created_at DATETIME,
            expires_at DATETIME NOT NULL,
            is_used BOOLEAN DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (file_id) REFERENCES encrypted_files(id)
        )
    """)
    cur.execute("""
        INSERT INTO otp_verifications_new
        (id, user_id, file_id, action_type, otp_hash, login_token, created_at, expires_at, is_used)
        SELECT id, user_id, file_id, COALESCE(action_type, 'decrypt'), otp_hash, login_token,
               created_at, expires_at, is_used
        FROM otp_verifications
    """)
    cur.execute("DROP TABLE otp_verifications")
    cur.execute("ALTER TABLE otp_verifications_new RENAME TO otp_verifications")
    print("Recreated otp_verifications with nullable file_id.")
    conn.commit()
else:
    print("file_id already nullable. No table recreate needed.")
conn.close()
print("Migration completed.")
