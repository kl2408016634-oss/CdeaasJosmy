-- Migration: OTP step-up authentication (action_type, nullable file_id, login_token)
-- Run this if you have an existing otp_verifications table without these columns.
-- SQLite: run the block that matches your DB (see comments).

-- For MySQL / MariaDB:
-- ALTER TABLE otp_verifications ADD COLUMN action_type VARCHAR(32) DEFAULT 'decrypt' NOT NULL;
-- ALTER TABLE otp_verifications ADD COLUMN login_token VARCHAR(64) UNIQUE NULL;
-- ALTER TABLE otp_verifications MODIFY file_id VARCHAR(36) NULL;

-- For SQLite (run each statement separately if needed):
-- 1) Add new columns to existing table (SQLite 3.35+)
ALTER TABLE otp_verifications ADD COLUMN action_type VARCHAR(32) DEFAULT 'decrypt';
ALTER TABLE otp_verifications ADD COLUMN login_token VARCHAR(64);
-- 2) SQLite cannot change NOT NULL to NULL in place; recreate table if file_id is NOT NULL
-- If you get "NOT NULL constraint" on login OTP, run the migration below (create new table, copy, drop, rename).
