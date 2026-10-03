-- M2: team invites — team_invites + the partial unique index that keeps at
-- most ONE open invite per (team, invitee). Additive only; nothing from
-- 0001-0006 is altered or dropped.
--
-- Run as am_migrate (AGENTS_MEMORY_MIGRATE_DSN). Every object is explicitly
-- schema-qualified to agents_memory. Idempotent: IF NOT EXISTS everywhere,
-- so re-running is a no-op (matches the 0005/0006 precedent and migrate.py's
-- whole-file exec_driver_sql).
--
-- No trigger here, deliberately: the invite lifecycle is plain rows mutated
-- by teams.py inside one transaction per verb. The 0006 memberships_audit
-- trigger remains the ONLY writer to membership_events — an invite grants
-- nothing until the invitee accepts and the membership INSERT fires it
-- (unaccepted-invite-grants-nothing, design §4.3).
--
-- No per-table GRANT statements: ALTER DEFAULT PRIVILEGES for role am_migrate
-- in schema agents_memory already grants am_app DML on tables it creates
-- (same note as 0005/0006).

-- ---------------------------------------------------------------------------
-- 1. team_invites — one row per invite. `status` walks
--    pending → accepted | declined | revoked (responded_at stamps the hop).
--    tenant REFERENCES teams ON DELETE CASCADE: a deleted team takes its
--    invites with it, and invites can never dangle.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agents_memory.team_invites (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant       text NOT NULL REFERENCES agents_memory.teams(tenant) ON DELETE CASCADE,
    invitee_sub  text NOT NULL,               -- the invited user's sub (GoTrue id)
    role         text NOT NULL CHECK (role IN ('owner', 'member')),
    invited_by   text NOT NULL,               -- the inviting owner's sub
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'accepted', 'declined', 'revoked')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    responded_at timestamptz                 -- set on accept/decline/revoke
);

-- ---------------------------------------------------------------------------
-- 2. One OPEN invite per (team, invitee): the unique index is PARTIAL — only
--    'pending' rows collide — so a responded invite frees the pair for a
--    fresh pending invite without ever allowing two open ones.
-- ---------------------------------------------------------------------------
CREATE UNIQUE INDEX IF NOT EXISTS team_invites_pending_uidx
    ON agents_memory.team_invites (tenant, invitee_sub)
    WHERE status = 'pending';
