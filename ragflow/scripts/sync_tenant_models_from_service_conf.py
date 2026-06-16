"""
标题: 将租户默认模型同步为 service_conf.yaml 的默认模型

Input:
  - 参数（命令行）:
      - --tenant-id (str, optional): 仅同步指定 tenant_id；不传则同步所有有效租户
      - --dry-run (flag, optional, default=false): 只打印将要更新的内容，不写入 DB
  - 上下文:
      - 运行环境需能连接到 RAGFlow 数据库（使用 `api.settings` 中的 DB 配置）
      - `api.settings.init_settings()` 会从 `conf/service_conf.yaml` 解析出默认模型配置并拼接 `@factory`

Output:
  - stdout:
      - 打印当前/目标模型配置，以及更新的 tenant 数
  - side effects:
      - db: 更新 `tenant` 表字段 `llm_id/embd_id/asr_id/img2txt_id/rerank_id/tts_id`
  - errors:
      - RuntimeError: 初始化 settings 或 DB 连接失败

Why:
  - 仅修改 `conf/service_conf.yaml` 不一定会自动覆盖已存在租户（tenant）的默认模型字段。
  - Chat assistant 创建时通常会读取 `tenant.llm_id`，因此需要把 tenant 默认模型同步为配置文件中的默认模型，确保新建 assistant 使用期望的模型。

References:
  - `ragflow/conf/service_conf.yaml`
  - `ragflow/api/settings.py#init_settings` / `_resolve_per_model_config`

Calls:
  - `api.settings.init_settings`: 解析 service_conf 并生成 `*_MDL`
  - `api.db.db_models.Tenant.update`: 批量更新 tenant 字段

Example:
  - 仅查看变更:
      - `conda run -n ragflow python scripts/sync_tenant_models_from_service_conf.py --dry-run`
  - 同步全部租户:
      - `conda run -n ragflow python scripts/sync_tenant_models_from_service_conf.py`
  - 同步指定租户:
      - `conda run -n ragflow python scripts/sync_tenant_models_from_service_conf.py --tenant-id <tenant_id>`
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure repo root is importable when running as a script:
# - Running `python scripts/foo.py` sets sys.path[0] to `scripts/`, not the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from api import settings  # noqa: E402
from api.db.db_models import Tenant, DB  # noqa: E402


def _target_models_from_settings() -> dict[str, str | None]:
    """
    标题: 从 settings 解析目标默认模型字符串

    Input:
      - 参数: 无
      - 上下文:
          - `settings.init_settings()` 已调用

    Output:
      - return (dict): 包含 tenant 表相关字段的目标值（可能为空字符串或 None）

    Why:
      - 统一从 settings 获取，避免重复解析 yaml/拼接 `@factory` 的实现细节。
    """

    # settings.*_MDL 在 init_settings() 后为最终 model string（通常形如 "<name>@<factory>"）
    return {
        "llm_id": settings.CHAT_MDL,
        "embd_id": settings.EMBEDDING_MDL,
        "asr_id": settings.ASR_MDL,
        "img2txt_id": settings.IMAGE2TEXT_MDL,
        "rerank_id": settings.RERANK_MDL,
        "tts_id": getattr(settings, "TTS_MDL", None),
    }


def main() -> int:
    """
    标题: 同步 tenant 默认模型字段

    Input:
      - 参数:
          - argv: 由 argparse 解析
      - 上下文:
          - 需要 DB 可连接

    Output:
      - return (int): 0 表示成功
      - side effects:
          - 可能更新 tenant 表
      - errors:
          - Exception: 初始化/查询/更新 DB 出错时抛出
    """

    ap = argparse.ArgumentParser(description="Sync tenant default models from conf/service_conf.yaml")
    ap.add_argument("--tenant-id", dest="tenant_id", default="", help="Only sync specified tenant_id")
    ap.add_argument("--dry-run", dest="dry_run", action="store_true", help="Do not write DB")
    args = ap.parse_args()

    settings.init_settings()
    targets = _target_models_from_settings()

    tenant_id = (args.tenant_id or "").strip()
    where = [Tenant.status == "1"]
    if tenant_id:
        where.append(Tenant.id == tenant_id)

    with DB.atomic():
        tenants = list(Tenant.select().where(*where))
        if not tenants:
            print("[sync] no tenants matched")
            return 0

        print("[sync] target models:", targets)
        changed = 0
        for t in tenants:
            current = {
                "llm_id": t.llm_id,
                "embd_id": t.embd_id,
                "asr_id": t.asr_id,
                "img2txt_id": t.img2txt_id,
                "rerank_id": t.rerank_id,
                "tts_id": t.tts_id,
            }
            updates: dict[str, str | None] = {}
            for k, v in targets.items():
                if v is None:
                    continue
                # Allow empty string to be set (fields are non-null for most).
                if current.get(k) != v:
                    updates[k] = v

            if not updates:
                continue

            changed += 1
            print(f"[sync] tenant={t.id} will_update={updates} (current={current})")
            if not args.dry_run:
                Tenant.update(updates).where(Tenant.id == t.id).execute()

        print(f"[sync] tenants_changed={changed} dry_run={bool(args.dry_run)}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

