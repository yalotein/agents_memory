"""Hardening modules: unified_cache, error_handlers, tracing, rate_limit.

Importing this package does not import submodules, so
``import extensions.custom_services.langchain_agent.unified_cache`` stays
stdlib-only and does not pull in fastapi/pydantic.
"""
