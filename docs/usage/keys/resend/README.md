# Resend key (mail)

This guide is for whoever sets up email for agents-memory. It shows how to create a Resend
key, store it in `secrets.env` and send a test email.

agents-memory sends email for team invites, password-reset links and magic sign-in links.
A *magic sign-in link* is a one-time link that signs you in without a password. Resend is
one of two ways to send that email (`MAIL_BACKEND=resend`); the other is `smtp`.

You do not need email to get started. With `MAIL_BACKEND=none` no email is sent, and the
operator prints a one-time link instead and passes it on:
`am accounts link <email> --purpose reset`.

The mail code is in `agents_memory/memory/mail.py`. Links and rate limits are in
`agents_memory/memory/auth_links.py`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `MAIL_BACKEND` | `resend` | Not secret. `none` (the default) disables mail |
| `MAIL_FROM` | `"agents-memory <noreply@your-domain.example>"` | Not secret. Quote it: `<` and `>` are shell metacharacters. The domain must be verified in Resend |
| `RESEND_API_KEY` | The `re_...` key | Secret |
| `AM_PUBLIC_URL` | Public Workbench base URL (the gateway) | Not secret. Emailed links start with it |
| `AM_AUTH_LINK_BASE` | Optional: the origin of the app that answers the links (agents-debate) | Not secret. When set, emailed links start with it instead of `AM_PUBLIC_URL` |

## Set up Resend

1. **Verify a sending domain.** In the Resend dashboard, open Domains > Add domain. Add the SPF
   and DKIM DNS records it shows, and wait for the status `Verified`. Without a verified domain,
   Resend only delivers to the account owner's own address.
2. **Create the key.** Open API Keys > Create, choose the permission `Sending access`, and
   restrict it to that domain.
3. **Store it without showing it.** The command waits for you to paste the key, hides what
   you type, and appends it to `secrets.env`:

   ```bash
   read -rs K && printf 'RESEND_API_KEY=%s\n' "$K" >> secrets.env && unset K
   ```

   Then set `MAIL_BACKEND=resend` and `MAIL_FROM` in `secrets.env`.
4. **Check that it is set** with the shared snippet in [the keys index](../README.md), using
   `RESEND_API_KEY` as the variable list. The snippet reports any value that contains `<` as
   unset, so check `MAIL_FROM` by eye.
5. **Send a test email** from the repository root. `delivered@resend.dev` is Resend's test
   address, which always accepts mail:

   ```bash
   bash -c 'set -a; . ./secrets.env; .venv/bin/python -m agents_memory.memory.mail --test-send delivered@resend.dev'
   # expected: sent via resend
   ```

   The email then shows as Delivered under Emails in the dashboard. If you see
   `error: mail is not configured [MAIL_NOT_CONFIGURED]` with exit code 4, `MAIL_BACKEND`,
   `MAIL_FROM` or the key is unset.

## Rotate the key

Create a new key, replace it in `secrets.env`, and restart the platform. Then delete the old
key in the Resend dashboard.

## Limits

agents-memory counts mail requests in Postgres (`agents_memory.auth_mail_log`). It allows 5
per address and 20 per IP address per hour. Unknown addresses get the same limit, so the
limit does not reveal who has an account.
