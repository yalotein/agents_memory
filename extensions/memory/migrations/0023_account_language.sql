-- 0023 (rescue Wave 10 row 10.4, NEW-059, design 40 section 7, ruling F6): the language a person
-- chose, set by PATCH /am/v1/me and read by mail before the request language. NULL means the
-- person never chose. No GRANT: the app role already has DML on accounts.
-- Rollback: rollback/0023_account_language.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.accounts ADD COLUMN IF NOT EXISTS language text
    CONSTRAINT accounts_language_chk CHECK (language IN ('en', 'zh'));
