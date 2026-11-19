-- Hand-run rollback for 0011 (owner DSN; never applied automatically).
-- Only forgets that 0011 ran. Re-activating the revoked keys would hand removed
-- members their team access back, so the data change is deliberately kept.
DELETE FROM agents_memory.schema_migrations
 WHERE filename = '0011_revoke_removed_member_keys.sql';
