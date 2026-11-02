"""ASGI entry point for the private same-origin Web gateway."""

from .web_gateway import create_app

app = create_app()
