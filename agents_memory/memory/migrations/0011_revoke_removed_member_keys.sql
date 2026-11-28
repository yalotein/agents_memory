-- Data-only backfill (IX-DOMA-02): before 0.1.1, removing a team member left
-- their team keys active. Revoke every active team key whose holder no longer
-- has a membership row. Idempotent: a second run matches zero rows.
UPDATE agents_memory.api_keys k
   SET status = 'revoked', revoked_at = now()
 WHERE k.status = 'active' AND k.tenant ~ '^team_' AND k.tenant <> k.user_id
   AND NOT EXISTS (SELECT 1 FROM agents_memory.memberships m WHERE m.tenant = k.tenant AND m.user_id = k.user_id);
