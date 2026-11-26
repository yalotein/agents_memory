-- 0025 (rescue Wave K row K.M3, I-055): a key's shape and its last use.
-- key_prefix and key_last4 hold the first characters and the last four of a key's plaintext,
-- written by keymint when a key is minted or rotated: enough to recognise a key on a page,
-- never enough to rebuild one (the CHECK bounds what the columns can hold).
-- last_used_at is stamped where a key is verified (KeyResolver.resolve), at most once every five
-- minutes for one key. A key minted before 0025 never shows a shape; its last_used_at is filled
-- the first time it is used.
-- GRANT: am_app may UPDATE only last_used_at (0018 keeps every other column to the lifecycle
-- ones); under RLS the row is visible only in its holder's own context, which the stamp enters.
-- Rollback: rollback/0025_key_shape.down.sql.
SET LOCAL lock_timeout = '5s';

ALTER TABLE agents_memory.api_keys
    ADD COLUMN IF NOT EXISTS key_prefix text
        CONSTRAINT api_keys_key_prefix_chk CHECK (key_prefix IS NULL OR length(key_prefix) <= 10),
    ADD COLUMN IF NOT EXISTS key_last4 text
        CONSTRAINT api_keys_key_last4_chk CHECK (key_last4 IS NULL OR length(key_last4) <= 4),
    ADD COLUMN IF NOT EXISTS last_used_at timestamptz;

GRANT UPDATE (last_used_at) ON agents_memory.api_keys TO am_app;
