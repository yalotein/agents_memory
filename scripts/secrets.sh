# shellcheck shell=sh
# =============================================================================
# scripts/secrets.sh — SOURCE this (don't execute it).
#
#     source scripts/secrets.sh        # bash
#     . scripts/secrets.sh             # POSIX sh
#
# It does three things:
#   1. Exports every KEY=VALUE in <repo-root>/secrets.env into the environment.
#   2. Renders <repo-root>/ragflow/conf/local.service_conf.yaml from the RAGFlow
#      vars (only sections whose vars are set and not a CHANGEME placeholder),
#      wrapping the LLM key into the JSON form RAGFlow expects.
#   3. Prints a WARNING listing any var still left as a CHANGEME / placeholder
#      (names only — never values).
#
# Plus one derivation: OPENAI_API_KEY falls back to RAGFLOW_LLM_API_KEY when it
# is unset or still a placeholder, so hosts without their own OpenAI key do not
# need a duplicate line in secrets.env (rotate them together). A real
# OPENAI_API_KEY always wins. A derived key also takes RAGFLOW_LLM_BASE_URL as
# OPENAI_BASE_URL. AM_ACCEPT_LLM_MODEL defaults to OPENROUTER_CHAT_MODEL and
# RAGFLOW_BASE_URL to the loopback http://127.0.0.1:9380.
#
# Idempotent: safe to re-source. Safe under both bash and sh. On error it
# `return`s a nonzero status (it never `exit`s, so it won't kill your shell).
# =============================================================================

# --- resolve repo root (git first, then this script's directory) -------------
_secrets_root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "${_secrets_root}" ]; then
    # Fallback: derive from this script's location. ${BASH_SOURCE} exists under
    # bash; $0 is the best we can do under a plain POSIX shell when sourced.
    _secrets_self="${BASH_SOURCE:-$0}"
    case "${_secrets_self}" in
        */*) _secrets_dir="$(CDPATH= cd -- "$(dirname -- "${_secrets_self}")" && pwd)" ;;
        *)   _secrets_dir="$(pwd)" ;;
    esac
    # scripts/secrets.sh -> repo root is the parent of scripts/
    _secrets_root="$(CDPATH= cd -- "${_secrets_dir}/.." && pwd 2>/dev/null || echo "${_secrets_dir}")"
fi

# SECRETS_ENV overrides the file path (tests point it at a scratch copy).
_secrets_file="${SECRETS_ENV:-${_secrets_root}/secrets.env}"

if [ ! -f "${_secrets_file}" ]; then
    echo "ERROR: ${_secrets_file} not found." >&2
    echo "       Create it from the tracked template, then re-source this script:" >&2
    echo "         ./scripts/gen_secrets.sh   # copies config/secrets.env.example" >&2
    echo "         source scripts/secrets.sh" >&2
    unset _secrets_self _secrets_dir
    return 1 2>/dev/null || exit 1
fi

# --- export everything in secrets.env ----------------------------------------
set -a
# shellcheck disable=SC1090
. "${_secrets_file}"
set +a

# --- helper: is a value still a placeholder / empty? -------------------------
# Mirrors scripts/security/scan_secrets.py markers: changeme, your-, <,
# example, placeholder (case-insensitive). Empty also counts as unset.
_secrets_is_placeholder() {
    # $1 = value
    [ -z "$1" ] && return 0
    # lowercase via tr for portability
    _sv="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
    case "${_sv}" in
        *changeme*|*your-*|*'<'*|*example*|*placeholder*) return 0 ;;
        *) return 1 ;;
    esac
}

# --- render ragflow/conf/local.service_conf.yaml -----------------------------
# Delegated to scripts/render_ragflow_conf.py: RAGFlow shallow-merges the local
# override (global_config.update), so each emitted section MUST be COMPLETE
# (copied from the base conf/service_conf.yaml with only the secret leaf
# overridden) — a sh here-doc that emitted just the leaf would drop name/user/
# host/port and crash RAGFlow at startup. The Python renderer reads the exported
# env, inherits whole base sections, and never prints secret values.
_secrets_render_ragflow() {
    [ -d "${_secrets_root}/ragflow/conf" ] || return 0
    if command -v python3 >/dev/null 2>&1; then
        python3 "${_secrets_root}/scripts/render_ragflow_conf.py"
    elif command -v python >/dev/null 2>&1; then
        python "${_secrets_root}/scripts/render_ragflow_conf.py"
    else
        echo "secrets.sh: python not found; skipping RAGFlow render" >&2
    fi
}

# --- derive OPENAI_API_KEY from RAGFLOW_LLM_API_KEY when unset/placeholder --
# Hosts without a dedicated OpenAI key share the OpenRouter key instead of
# duplicating the line. A real OPENAI_API_KEY always wins.
# The key and its base URL travel as a pair: a derived key also takes
# RAGFLOW_LLM_BASE_URL (an OpenRouter key against the OpenAI URL answers 401).
if _secrets_is_placeholder "${OPENAI_API_KEY:-}" && ! _secrets_is_placeholder "${RAGFLOW_LLM_API_KEY:-}"; then
    OPENAI_API_KEY="${RAGFLOW_LLM_API_KEY}"
    export OPENAI_API_KEY
    if [ -n "${RAGFLOW_LLM_BASE_URL:-}" ]; then
        OPENAI_BASE_URL="${RAGFLOW_LLM_BASE_URL}"
        export OPENAI_BASE_URL
    fi
fi

# --- acceptance-suite defaults (scripts/acceptance/stack.py:derive mirrors these)
if [ -z "${AM_ACCEPT_LLM_MODEL:-}" ] && ! _secrets_is_placeholder "${OPENROUTER_CHAT_MODEL:-}"; then
    AM_ACCEPT_LLM_MODEL="${OPENROUTER_CHAT_MODEL}"
    export AM_ACCEPT_LLM_MODEL
fi
if [ -z "${RAGFLOW_BASE_URL:-}" ]; then
    RAGFLOW_BASE_URL="http://127.0.0.1:9380"
    export RAGFLOW_BASE_URL
fi

# --- agents_debate flow-control model (moderator early-stop + judge summary) --
# MODERATOR_LLM_* knobs: unset provider/model default to the OpenRouter chat
# choice, and the key falls back to RAGFLOW_LLM_API_KEY, so sourcing this file
# configures a model-backed moderator without duplicating any secret. Explicit
# values in secrets.env always win; a set but blank MODERATOR_LLM_PROVIDER means
# off, so no model or key is derived for it.
if [ -z "${MODERATOR_LLM_PROVIDER+x}" ]; then
    MODERATOR_LLM_PROVIDER="openrouter"
    export MODERATOR_LLM_PROVIDER
fi
if [ -n "${MODERATOR_LLM_PROVIDER}" ] && [ -z "${MODERATOR_LLM_MODEL:-}" ] && ! _secrets_is_placeholder "${OPENROUTER_CHAT_MODEL:-}"; then
    MODERATOR_LLM_MODEL="${OPENROUTER_CHAT_MODEL}"
    export MODERATOR_LLM_MODEL
fi
if [ -n "${MODERATOR_LLM_PROVIDER}" ] && _secrets_is_placeholder "${MODERATOR_LLM_API_KEY:-}" && ! _secrets_is_placeholder "${RAGFLOW_LLM_API_KEY:-}"; then
    MODERATOR_LLM_API_KEY="${RAGFLOW_LLM_API_KEY}"
    export MODERATOR_LLM_API_KEY
fi

_secrets_render_ragflow

# --- warn about any var still left as a placeholder --------------------------
_secrets_warn_placeholders() {
    _missing=""
    # The set of vars we care about (secrets + provider keys). Non-secret knobs
    # like A2A_AGENT_ID / AGENT_URL are intentionally omitted.
    for _v in \
        A2A_ALPHA_KEY A2A_BETA_KEY A2A_GAMMA_KEY A2A_API_KEY A2A_FLEET_PG_PASSWORD \
        RAGFLOW_SECRET_KEY MYSQL_PASSWORD RAGFLOW_PG_PASSWORD MINIO_PASSWORD ELASTIC_PASSWORD \
        OPENSEARCH_PASSWORD REDIS_PASSWORD RAGFLOW_LLM_API_KEY \
        OPENROUTER_CHAT_MODEL DASHSCOPE_API_KEY DASHSCOPE_BASE_URL \
        RUSTFS_ACCESS_KEY RUSTFS_SECRET_KEY \
        DOCMIND_ACCESS_KEY_ID DOCMIND_ACCESS_KEY_SECRET \
        OPENAI_API_KEY
    do
        # Indirect expansion that works in both bash and POSIX sh.
        eval "_val=\${${_v}:-}"
        if _secrets_is_placeholder "${_val}"; then
            _missing="${_missing} ${_v}"
        fi
    done

    if [ -n "${_missing}" ]; then
        echo "WARNING: the following secrets are still placeholders (fill them in secrets.env):" >&2
        for _v in ${_missing}; do
            echo "         - ${_v}" >&2
        done
    else
        echo "secrets.sh: all tracked secrets are set." >&2
    fi
    unset _val
}

_secrets_warn_placeholders

# --- cleanup internal vars (don't leak them into the caller's env) -----------
unset _secrets_self _secrets_dir _secrets_file _rf_out _rf_dir _rf_tmp \
      _missing _v _sv 2>/dev/null
unset -f _secrets_is_placeholder _secrets_render_ragflow _secrets_warn_placeholders 2>/dev/null

# Keep _secrets_root exported? No — unset to avoid polluting the caller.
unset _secrets_root 2>/dev/null
return 0 2>/dev/null || true
