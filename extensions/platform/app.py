"""Marker only, never imported: agents-debate's tier-2 gate runs only when this path exists.

The alias in ``extensions/__init__.py`` resolves every ``extensions.*`` module to
``agents_memory.*`` before this folder is searched. Delete both once agents-debate's gate
checks ``agents_memory/platform/app.py`` and calls ``agents_memory.*``.
"""
