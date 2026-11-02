#!/usr/bin/env python3
"""Apply narrow compatibility migrations required by patched dependencies."""

from __future__ import annotations

from pathlib import Path


def patch_qianfan_cache(site_packages: Path) -> None:
    module = site_packages / "qianfan" / "utils" / "cache" / "base.py"
    source = module.read_text()
    old_import = "from diskcache import Cache\n"
    new_import = (
        "from diskcache_community import Cache, SafeDisk\n"
        "from qianfan.resources.typing import QfLLMInfo\n"
    )
    old_init = "super().__init__(directory=get_config().CACHE_DIR, **kwargs)"
    new_init = (
        "kwargs.setdefault(\"disk\", SafeDisk.with_types(QfLLMInfo))\n"
        "        super().__init__(directory=get_config().CACHE_DIR, **kwargs)"
    )
    if source.count(old_import) != 1 or source.count(old_init) != 1:
        raise RuntimeError("Unexpected qianfan cache source; refusing an unsafe patch")
    module.write_text(source.replace(old_import, new_import).replace(old_init, new_init))


def convert_xgboost_model(project_root: Path) -> None:
    source = project_root / "rag" / "res" / "deepdoc" / "updown_concat_xgb.model"
    target = project_root / "rag" / "res" / "deepdoc" / "updown_concat_xgb.ubj"
    if not source.is_file():
        raise RuntimeError(f"Expected bundled XGBoost model is missing: {source}")

    import xgboost

    booster = xgboost.Booster()
    booster.set_param({"device": "cpu"})
    booster.load_model(str(source))
    booster.save_model(str(target))

    verified = xgboost.Booster()
    verified.load_model(str(target))
    if len(booster.get_dump()) != len(verified.get_dump()):
        raise RuntimeError("Converted XGBoost model failed the tree-count check")


def main() -> None:
    project_root = Path.cwd()
    site_packages = project_root / ".venv" / "lib" / "python3.13" / "site-packages"
    patch_qianfan_cache(site_packages)
    convert_xgboost_model(project_root)


if __name__ == "__main__":
    main()
