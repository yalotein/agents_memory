# Supabase Stack

> **Status:** ⛔ decommissioned. The vendored self-hosted Supabase Docker stack (formerly
> `supabase-project/`) has been removed.

The app no longer ships or runs its own Supabase stack. It now uses the external **Pigsty** Supabase
via its Kong gateway, authenticating with **`SUPABASE_URL` + `SUPABASE_ANON_KEY`** only (the
publishable/anon key — no service-role key, no JWT secret). For the authoritative integration
write-up, see [`../SUPABASE_PIGSTY_INTEGRATION.md`](../SUPABASE_PIGSTY_INTEGRATION.md).
