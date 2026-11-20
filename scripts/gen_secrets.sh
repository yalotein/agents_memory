#!/bin/sh
# =============================================================================
# scripts/gen_secrets.sh — mint strong random values into secrets.env.
#
#     ./scripts/gen_secrets.sh
#
# - Creates <repo-root>/secrets.env from secrets.env.example if it doesn't exist.
# - Backs up any existing secrets.env to secrets.env.bak first.
# - Fills every AUTO-GENERATABLE secret IN PLACE with a fresh strong random,
#   ONLY where the current value is still a CHANGEME/placeholder (so re-running
#   never clobbers values you've already set or filled by hand).
# - Provider secrets (RAGFLOW_LLM_API_KEY, OPENAI_API_KEY) are LEFT as
#   placeholders — only you have them. Identity is native (accounts live in
#   Postgres), so no auth-provider key is generated here.
# - NEVER echoes a secret value; prints only WHICH vars were set vs left.
#
# Safe to run repeatedly. Requires openssl (and python3 for the strong tokens).
# =============================================================================
set -eu

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "${ROOT}" ]; then
    ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
fi

EXAMPLE="${ROOT}/secrets.env.example"
TARGET="${ROOT}/secrets.env"

if ! command -v openssl >/dev/null 2>&1; then
    echo "ERROR: openssl is required but not found." >&2
    exit 1
fi

# --- create / back up secrets.env --------------------------------------------
if [ -f "${TARGET}" ]; then
    cp -f "${TARGET}" "${TARGET}.bak"
    echo "Backed up existing secrets.env -> secrets.env.bak"
else
    if [ ! -f "${EXAMPLE}" ]; then
        echo "ERROR: ${EXAMPLE} not found; cannot bootstrap secrets.env." >&2
        exit 1
    fi
    cp -f "${EXAMPLE}" "${TARGET}"
    echo "Created secrets.env from secrets.env.example"
fi

# Add keys that the example gained after this secrets.env was created.
# Existing values are left as they are. Only the new line is appended.
while IFS= read -r _line || [ -n "${_line}" ]; do
    case "${_line}" in
        ''|\#*) continue ;;
    esac
    _key="${_line%%=*}"
    if ! grep -q "^${_key}=" "${TARGET}"; then
        printf '\n%s\n' "${_line}" >> "${TARGET}"
        echo "Added missing key from example: ${_key}"
    fi
done < "${EXAMPLE}"

# --- helpers -----------------------------------------------------------------
# Is the CURRENT value of $1 in secrets.env still a placeholder we may fill?
# Matches scan_secrets.py markers (changeme / your- / < / example / placeholder)
# or an empty value. Returns 0 (true) when fillable.
_current_is_placeholder() {
    # $1 = var name
    _line="$(grep -E "^$1=" "${TARGET}" 2>/dev/null | head -n1 || true)"
    [ -z "${_line}" ] && return 1            # var not present -> don't touch
    _val="${_line#*=}"
    [ -z "${_val}" ] && return 0
    _lc="$(printf '%s' "${_val}" | tr '[:upper:]' '[:lower:]')"
    case "${_lc}" in
        *changeme*|*your-*|*'<'*|*example*|*placeholder*) return 0 ;;
        *) return 1 ;;
    esac
}

# Replace VALUE for KEY in secrets.env without echoing the value.
# $1 = var name, $2 = value. Uses '|' delimiter (safe: base64/base64url/hex
# never contain '|'). Escapes '&' and '\' on the replacement side for sed.
_set_var() {
    _k="$1"
    _v="$2"
    _esc="$(printf '%s' "${_v}" | sed -e 's/[\\&|]/\\&/g')"
    # portable in-place edit (BSD/GNU): write to temp then move
    _tmp="${TARGET}.sed.$$"
    sed -e "s|^${_k}=.*\$|${_k}=${_esc}|" "${TARGET}" > "${_tmp}"
    mv -f "${_tmp}" "${TARGET}"
}

SET_LIST=""
SKIP_LIST=""

_maybe_set() {
    # $1 = var name, $2 = value
    if _current_is_placeholder "$1"; then
        _set_var "$1" "$2"
        SET_LIST="${SET_LIST} $1"
    else
        SKIP_LIST="${SKIP_LIST} $1"
    fi
}

# Strong URL-safe token (>=32 chars). Prefer python3's secrets.token_urlsafe(48);
# fall back to openssl base64url if python3 is unavailable.
_gen_token() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
    else
        openssl rand -base64 48 | tr '+/' '-_' | tr -d '=\n'
    fi
}

_gen_hex() {
    openssl rand -hex "$1"
}

# --- A2A keys (sk_a2a_<hex>) -------------------------------------------------
for _ak in A2A_ALPHA_KEY A2A_BETA_KEY A2A_GAMMA_KEY A2A_WEB_KEY A2A_API_KEY; do
    _maybe_set "${_ak}" "sk_a2a_$(_gen_hex 24)"
done

# --- Acceptance suite: RAGFlow service-user password -------------------------
_maybe_set AM_RAGFLOW_SERVICE_PASSWORD "$(_gen_token)"

# --- Per-workspace RAGFlow tenants: token key ring and email salt -----------
# Filled only when empty; the salt must never change once tenants exist.
_maybe_set AM_RAGFLOW_TOKEN_KEYS "k1:$(openssl rand -base64 32)"
_maybe_set AM_RAGFLOW_TENANT_SALT "$(openssl rand -base64 32)"

# --- A2A test-fleet Postgres password -----------------------------------------
# Consumed by docker-compose.test.yml (POSTGRES_PASSWORD + each agent's
# DATABASE_URL). Hex like the service passwords below.
_maybe_set A2A_FLEET_PG_PASSWORD "$(_gen_hex 24)"

# --- RAGFlow store passwords + secret key ------------------------------------
_maybe_set RAGFLOW_SECRET_KEY "$(_gen_token)"
_maybe_set MYSQL_PASSWORD "$(_gen_hex 24)"
_maybe_set MINIO_PASSWORD "$(_gen_hex 24)"
_maybe_set ELASTIC_PASSWORD "$(_gen_hex 24)"
_maybe_set OPENSEARCH_PASSWORD "$(_gen_hex 24)"
_maybe_set REDIS_PASSWORD "$(_gen_hex 24)"

# --- summary (names only) ----------------------------------------------------
echo ""
echo "Secrets written into secrets.env (values not shown):"
for _v in ${SET_LIST}; do echo "  + ${_v}"; done
[ -z "${SET_LIST}" ] && echo "  (none — all were already set)"

echo ""
echo "Left untouched (already set, or you must supply):"
echo "  Provider/hosted (you must fill): RAGFLOW_LLM_API_KEY OPENROUTER_CHAT_MODEL DASHSCOPE_API_KEY RUSTFS_ACCESS_KEY RUSTFS_SECRET_KEY OPENAI_API_KEY AM_RAGFLOW_SERVICE_EMAIL"
for _v in ${SKIP_LIST}; do echo "  . ${_v} (already set)"; done

echo ""
echo "Next:"
echo "  1. Fill the provider/hosted placeholders in secrets.env."
echo "  2. source scripts/secrets.sh   # exports + renders RAGFlow local config"
