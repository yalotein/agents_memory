# Resend key (mail)

Resend is one of the two mail backends (`MAIL_BACKEND=resend`; the other is `smtp`). It sends
team invites, password-reset links and magic sign-in links. With `MAIL_BACKEND=none` no email
is sent, and the operator prints a one-time link instead:
`am accounts link <email> --purpose reset --local`. Adapter: `extensions/memory/mail.py`;
links and rate limits: `extensions/memory/auth_links.py`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `MAIL_BACKEND` | `resend` | Not secret. `none` (the default) disables mail |
| `MAIL_FROM` | `"agents-memory <noreply@your-domain.example>"` | Not secret. Quote it: `<` and `>` are shell metacharacters. The domain must be verified in Resend |
| `RESEND_API_KEY` | The `re_...` key | Secret |
| `AM_PUBLIC_URL` | Public Workbench base URL (the gateway) | Not secret. Emailed links start with it |

## Steps

1. **Verify a sending domain.** In the Resend dashboard open Domains > Add domain, add the SPF
   and DKIM DNS records it shows, and wait for the status `Verified`. Without a verified domain
   Resend only delivers to the account owner's own address.
2. **Create the key.** Open API Keys > Create, choose the permission `Sending access`, and
   restrict it to that domain.
3. **Store it without echoing it:**

   ```bash
   read -rs K && printf 'RESEND_API_KEY=%s\n' "$K" >> secrets.env && unset K
   ```

   Then set `MAIL_BACKEND=resend` and `MAIL_FROM` in `secrets.env`.
4. **Check that it is set** with the shared snippet in [the keys index](../README.md), using
   `RESEND_API_KEY` as the variable list (the snippet reports any value with `<` as unset, so
   check `MAIL_FROM` by eye).
5. **Test send:**

   ```bash
   bash -c 'set -a; . ./secrets.env; .venv/bin/python -m extensions.memory.mail --test-send delivered@resend.dev'
   # expected: sent via resend
   ```

   The email appears under Emails in the dashboard as Delivered. `error: mail is not configured
   [MAIL_NOT_CONFIGURED]` with exit code 4 means `MAIL_BACKEND`, `MAIL_FROM` or the key is unset.
6. **Rotate:** create the new key, replace it in `secrets.env`, restart the platform, then delete
   the old key in the dashboard.

## Limits

Mail requests are counted in Postgres (`agents_memory.auth_mail_log`): 5 per address and 20 per
IP per hour, the same for unknown addresses, so the limit does not reveal who has an account.
