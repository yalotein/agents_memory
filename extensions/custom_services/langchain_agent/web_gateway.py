"""Same-origin gateway for RAGFlow UI; the implementation lives in the ``gateway`` package."""

from .gateway.app import create_app

__all__ = ["create_app"]
