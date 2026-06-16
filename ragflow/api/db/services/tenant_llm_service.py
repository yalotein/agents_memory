#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
import os
import json
import logging
from langfuse import Langfuse
from api import settings
from api.db import LLMType
from api.db.db_models import DB, LLMFactories, TenantLLM
from api.db.services.common_service import CommonService
from api.db.services.langfuse_service import TenantLangfuseService
from api.db.services.user_service import TenantService
from rag.llm import ChatModel, CvModel, EmbeddingModel, RerankModel, Seq2txtModel, TTSModel


class LLMFactoriesService(CommonService):
    model = LLMFactories


def _extract_plain_api_key(raw_key: str) -> str:
    """
    OpenRouter 等 provider 的配置里通常存的是 {"api_key": "..."} JSON。
    某些回退逻辑（例如 embedding 默认走 OpenAI 客户端）需要提取出裸 key。
    """
    if not raw_key:
        return raw_key
    raw_key = raw_key.strip()
    if not (raw_key.startswith("{") and raw_key.endswith("}")):
        return raw_key
    try:
        return json.loads(raw_key).get("api_key", raw_key)
    except json.JSONDecodeError:
        return raw_key


def _normalize_openai_model_name(raw_name: str) -> str:
    """
    OpenRouter 配置里的模型名通常形如 openai/foo@OpenRouter，需要为官方 OpenAI SDK 剥离前后缀。
    """
    if not raw_name:
        return raw_name
    name = raw_name.strip()
    if "/" in name:
        vendor, candidate = name.split("/", 1)
        if vendor.lower() == "openai":
            name = candidate
    if "@" in name:
        candidate, vendor = name.rsplit("@", 1)
        if vendor.lower() == "openrouter":
            name = candidate
    return name


class TenantLLMService(CommonService):
    model = TenantLLM

    @staticmethod
    def _client_friendly_model_name(model_name: str | None, factory: str | None) -> str | None:
        """
        标题: 生成客户端可用模型名

        Input:
          - 参数:
              - model_name (str | None, optional): 原始模型名，可含 `@Factory` 后缀
              - factory (str | None, optional): 模型所属工厂，如 `OpenAI`
        Output:
          - 返回:
              - str | None: 去除内部后缀后的模型名，供 SDK 调用
          - 副作用:
              - 无
          - 错误:
              - 无
        Why:
          - SDK 不识别内部 `@Factory` 后缀，需在调用前统一剥离，OpenAI 还需处理 vendor 前缀
        References:
          - OpenAI API reference - https://platform.openai.com/docs/api-reference/embeddings
        Calls:
          - _normalize_openai_model_name (api/db/services/tenant_llm_service.py#49): 归一化 OpenAI 模型名
        Example:
          - 输入: model_name="openai/text-embedding-3-large@OpenRouter", factory="OpenAI"
          - 输出: "text-embedding-3-large"
        """
        if not model_name:
            return model_name
        stripped_name, _ = TenantLLMService.split_model_name_and_factory(model_name)
        if not stripped_name:
            stripped_name = model_name
        if factory == "OpenAI":
            stripped_name = _normalize_openai_model_name(stripped_name)
        return stripped_name

    @staticmethod
    def _client_ready_api_key(factory: str | None, api_key: str | None) -> str | None:
        """
        标题: 生成客户端可用 API Key

        Input:
          - 参数:
              - factory (str | None, optional): 当前模型工厂
              - api_key (str | None, optional): 存储层保存的密钥，可为 JSON
        Output:
          - 返回:
              - str | None: 供 SDK 使用的密钥字符串
          - 副作用:
              - 无
          - 错误:
              - 无
        Why:
          - 不同工厂对密钥格式要求不同，OpenAI 只接受裸 Key，其它工厂仍可能需要 JSON
        References:
          - OpenAI Authentication - https://platform.openai.com/docs/api-reference/authentication
        Calls:
          - _extract_plain_api_key (api/db/services/tenant_llm_service.py#33): 从 JSON 中提取裸 Key
        Example:
          - 输入: factory="OpenAI", api_key='{"api_key":"sk-xxx"}'
          - 输出: "sk-xxx"
        """
        if not api_key:
            return api_key
        if factory == "OpenAI":
            return _extract_plain_api_key(api_key)
        return api_key

    @classmethod
    @DB.connection_context()
    def get_api_key(cls, tenant_id, model_name):
        mdlnm, fid = TenantLLMService.split_model_name_and_factory(model_name)
        if not fid:
            objs = cls.query(tenant_id=tenant_id, llm_name=mdlnm)
        else:
            objs = cls.query(tenant_id=tenant_id, llm_name=mdlnm, llm_factory=fid)

        if (not objs) and fid:
            if fid == "LocalAI":
                mdlnm += "___LocalAI"
            elif fid == "HuggingFace":
                mdlnm += "___HuggingFace"
            elif fid == "OpenAI-API-Compatible":
                mdlnm += "___OpenAI-API"
            elif fid == "VLLM":
                mdlnm += "___VLLM"
            objs = cls.query(tenant_id=tenant_id, llm_name=mdlnm, llm_factory=fid)
        if not objs:
            return
        return objs[0]

    @classmethod
    @DB.connection_context()
    def get_my_llms(cls, tenant_id):
        fields = [cls.model.llm_factory, LLMFactories.logo, LLMFactories.tags, cls.model.model_type, cls.model.llm_name,
                  cls.model.used_tokens]
        objs = cls.model.select(*fields).join(LLMFactories, on=(cls.model.llm_factory == LLMFactories.name)).where(
            cls.model.tenant_id == tenant_id, ~cls.model.api_key.is_null()).dicts()

        return list(objs)

    @staticmethod
    def split_model_name_and_factory(model_name):
        arr = model_name.split("@")
        if len(arr) < 2:
            return model_name, None
        if len(arr) > 2:
            return "@".join(arr[0:-1]), arr[-1]

        # model name must be xxx@yyy
        try:
            model_factories = settings.FACTORY_LLM_INFOS
            model_providers = set([f["name"] for f in model_factories])
            if arr[-1] not in model_providers:
                return model_name, None
            return arr[0], arr[-1]
        except Exception as e:
            logging.exception(f"TenantLLMService.split_model_name_and_factory got exception: {e}")
        return model_name, None

    @classmethod
    @DB.connection_context()
    def get_model_config(cls, tenant_id, llm_type, llm_name=None):
        from api.db.services.llm_service import LLMService
        e, tenant = TenantService.get_by_id(tenant_id)
        if not e:
            raise LookupError("Tenant not found")

        if llm_type == LLMType.EMBEDDING.value:
            mdlnm = tenant.embd_id if not llm_name else llm_name
        elif llm_type == LLMType.SPEECH2TEXT.value:
            mdlnm = tenant.asr_id
        elif llm_type == LLMType.IMAGE2TEXT.value:
            mdlnm = tenant.img2txt_id if not llm_name else llm_name
        elif llm_type == LLMType.CHAT.value:
            mdlnm = tenant.llm_id if not llm_name else llm_name
        elif llm_type == LLMType.RERANK:
            mdlnm = tenant.rerank_id if not llm_name else llm_name
        elif llm_type == LLMType.TTS:
            mdlnm = tenant.tts_id if not llm_name else llm_name
        else:
            assert False, "LLM type error"

        llm_type_name = {
            LLMType.EMBEDDING.value: "embedding",
            LLMType.SPEECH2TEXT.value: "speech2text",
            LLMType.IMAGE2TEXT.value: "image2text",
            LLMType.CHAT.value: "chat",
            LLMType.RERANK: "rerank",
            LLMType.TTS: "tts"
        }.get(llm_type, "unknown")
        model_missing = not mdlnm or (isinstance(mdlnm, str) and mdlnm.strip() == "")

        if model_missing:
            logging.debug(
                "TenantLLMService.get_model_config missing %s model for tenant=%s (requested=%s)",
                llm_type_name,
                tenant_id,
                llm_name or "<auto>"
            )
            default_cfg = cls._get_default_model_from_settings(llm_type)
            if default_cfg:
                return default_cfg
            if llm_name:
                raise LookupError(f"Model({llm_name}) not configured for {llm_type_name} type. Please set a model in dialog settings.")
            else:
                raise LookupError(f"Model not configured for {llm_type_name} type. Please set a default model in tenant settings or dialog settings.")
        else:
            logging.debug(
                "TenantLLMService.get_model_config resolved %s model '%s' for tenant=%s (requested=%s)",
                llm_type_name,
                mdlnm,
                tenant_id,
                llm_name or "<auto>"
            )

        model_config = cls.get_api_key(tenant_id, mdlnm)
        original_mdlnm = mdlnm
        mdlnm, fid = TenantLLMService.split_model_name_and_factory(mdlnm)
        if not model_config and original_mdlnm != mdlnm:
            # 某些租户配置里 factory 被写入 vendor 名称，尝试使用剥离后的模型名再查一次
            model_config = cls.get_api_key(tenant_id, mdlnm)
        if not model_config:
            default_cfg = cls._get_default_model_from_settings(llm_type)
            if default_cfg:
                return default_cfg
        if model_config:
            model_config = model_config.to_dict()
            if llm_type == LLMType.EMBEDDING.value and model_config.get("llm_factory") == "OpenAI":
                model_config["llm_name"] = _normalize_openai_model_name(model_config.get("llm_name") or "")
        elif llm_type == LLMType.EMBEDDING and fid == 'Builtin' and "tei-" in os.getenv("COMPOSE_PROFILES", "") and mdlnm == os.getenv('TEI_MODEL', ''):
            embedding_cfg = settings.EMBEDDING_CFG
            model_config = {"llm_factory": 'Builtin', "api_key": embedding_cfg["api_key"], "llm_name": mdlnm, "api_base": embedding_cfg["base_url"]}
        else:
            raise LookupError(f"Model({mdlnm}@{fid}) not authorized")

        llm = LLMService.query(llm_name=mdlnm) if not fid else LLMService.query(llm_name=mdlnm, fid=fid)
        if not llm and fid:  # for some cases seems fid mismatch
            llm = LLMService.query(llm_name=mdlnm)
        if llm:
            model_config["is_tools"] = llm[0].is_tools
        return model_config

    @staticmethod
    def _get_default_model_from_settings(llm_type):
        key = llm_type.value if isinstance(llm_type, LLMType) else str(llm_type).lower()
        fallback_mapping = {
            LLMType.CHAT.value: getattr(settings, "CHAT_CFG", None),
            "chat": getattr(settings, "CHAT_CFG", None),
            LLMType.EMBEDDING.value: getattr(settings, "EMBEDDING_CFG", None),
            "embedding": getattr(settings, "EMBEDDING_CFG", None),
            LLMType.RERANK: getattr(settings, "RERANK_CFG", None),
            "rerank": getattr(settings, "RERANK_CFG", None),
            LLMType.SPEECH2TEXT.value: getattr(settings, "ASR_CFG", None),
            "speech2text": getattr(settings, "ASR_CFG", None),
            LLMType.IMAGE2TEXT.value: getattr(settings, "IMAGE2TEXT_CFG", None),
            "image2text": getattr(settings, "IMAGE2TEXT_CFG", None),
        }
        cfg = fallback_mapping.get(key)
        if not cfg:
            return None
        model = (cfg.get("model") or "").strip()
        factory = cfg.get("factory") or ""
        api_key = cfg.get("api_key") or ""
        if key == LLMType.EMBEDDING.value and factory == "OpenRouter":
            # Embedding 默认走 OpenAI 客户端，因此需要转成 OpenAI factory 并提供裸 key
            factory = "OpenAI"
            model = _normalize_openai_model_name(model)
            api_key = _extract_plain_api_key(api_key)
        base_url = cfg.get("base_url") or ""
        if not model or not factory or not api_key:
            return None
        return {
            "llm_factory": factory,
            "api_key": api_key,
            "llm_name": model,
            "api_base": base_url,
            "is_tools": False,
        }

    @classmethod
    @DB.connection_context()
    def model_instance(cls, tenant_id, llm_type, llm_name=None, lang="Chinese", **kwargs):
        model_config = TenantLLMService.get_model_config(tenant_id, llm_type, llm_name)
        kwargs.update({"provider": model_config["llm_factory"]})
        client_model_name = cls._client_friendly_model_name(model_config.get("llm_name"), model_config.get("llm_factory"))

        client_api_key = cls._client_ready_api_key(model_config["llm_factory"], model_config.get("api_key"))

        if llm_type == LLMType.EMBEDDING.value:
            if model_config["llm_factory"] not in EmbeddingModel:
                return
            return EmbeddingModel[model_config["llm_factory"]](client_api_key, client_model_name,
                                                               base_url=model_config["api_base"])

        if llm_type == LLMType.RERANK:
            if model_config["llm_factory"] not in RerankModel:
                return
            return RerankModel[model_config["llm_factory"]](client_api_key, client_model_name,
                                                            base_url=model_config["api_base"])

        if llm_type == LLMType.IMAGE2TEXT.value:
            if model_config["llm_factory"] not in CvModel:
                return
            return CvModel[model_config["llm_factory"]](client_api_key, client_model_name, lang,
                                                        base_url=model_config["api_base"], **kwargs)

        if llm_type == LLMType.CHAT.value:
            if model_config["llm_factory"] not in ChatModel:
                return
            return ChatModel[model_config["llm_factory"]](client_api_key, client_model_name,
                                                          base_url=model_config["api_base"], **kwargs)

        if llm_type == LLMType.SPEECH2TEXT:
            if model_config["llm_factory"] not in Seq2txtModel:
                return
            return Seq2txtModel[model_config["llm_factory"]](key=client_api_key,
                                                             model_name=client_model_name, lang=lang,
                                                             base_url=model_config["api_base"])
        if llm_type == LLMType.TTS:
            if model_config["llm_factory"] not in TTSModel:
                return
            return TTSModel[model_config["llm_factory"]](
                client_api_key,
                client_model_name,
                base_url=model_config["api_base"],
            )

    @classmethod
    @DB.connection_context()
    def increase_usage(cls, tenant_id, llm_type, used_tokens, llm_name=None):
        e, tenant = TenantService.get_by_id(tenant_id)
        if not e:
            logging.error(f"Tenant not found: {tenant_id}")
            return 0

        llm_map = {
            LLMType.EMBEDDING.value: tenant.embd_id if not llm_name else llm_name,
            LLMType.SPEECH2TEXT.value: tenant.asr_id,
            LLMType.IMAGE2TEXT.value: tenant.img2txt_id,
            LLMType.CHAT.value: tenant.llm_id if not llm_name else llm_name,
            LLMType.RERANK.value: tenant.rerank_id if not llm_name else llm_name,
            LLMType.TTS.value: tenant.tts_id if not llm_name else llm_name,
        }

        mdlnm = llm_map.get(llm_type)
        if mdlnm is None:
            logging.error(f"LLM type error: {llm_type}")
            return 0

        llm_name, llm_factory = TenantLLMService.split_model_name_and_factory(mdlnm)

        try:
            num = (
                cls.model.update(used_tokens=cls.model.used_tokens + used_tokens)
                .where(cls.model.tenant_id == tenant_id, cls.model.llm_name == llm_name,
                       cls.model.llm_factory == llm_factory if llm_factory else True)
                .execute()
            )
        except Exception:
            logging.exception(
                "TenantLLMService.increase_usage got exception,Failed to update used_tokens for tenant_id=%s, llm_name=%s",
                tenant_id, llm_name)
            return 0

        return num

    @classmethod
    @DB.connection_context()
    def get_openai_models(cls):
        objs = cls.model.select().where((cls.model.llm_factory == "OpenAI"),
                                        ~(cls.model.llm_name == "text-embedding-3-small"),
                                        ~(cls.model.llm_name == "text-embedding-3-large")).dicts()
        return list(objs)

    @classmethod
    @DB.connection_context()
    def delete_by_tenant_id(cls, tenant_id):
        return cls.model.delete().where(cls.model.tenant_id == tenant_id).execute()

    @staticmethod
    def llm_id2llm_type(llm_id: str) -> str | None:
        from api.db.services.llm_service import LLMService
        llm_id, *_ = TenantLLMService.split_model_name_and_factory(llm_id)
        llm_factories = settings.FACTORY_LLM_INFOS
        for llm_factory in llm_factories:
            for llm in llm_factory["llm"]:
                if llm_id == llm["llm_name"]:
                    return llm["model_type"].split(",")[-1]

        for llm in LLMService.query(llm_name=llm_id):
            return llm.model_type

        llm = TenantLLMService.get_or_none(llm_name=llm_id)
        if llm:
            return llm.model_type
        for llm in TenantLLMService.query(llm_name=llm_id):
            return llm.model_type


class LLM4Tenant:
    def __init__(self, tenant_id, llm_type, llm_name=None, lang="Chinese", **kwargs):
        self.tenant_id = tenant_id
        self.llm_type = llm_type
        self.llm_name = llm_name
        self.mdl = TenantLLMService.model_instance(tenant_id, llm_type, llm_name, lang=lang, **kwargs)
        assert self.mdl, "Can't find model for {}/{}/{}".format(tenant_id, llm_type, llm_name)
        model_config = TenantLLMService.get_model_config(tenant_id, llm_type, llm_name)
        self.max_length = model_config.get("max_tokens", 8192)

        self.is_tools = model_config.get("is_tools", False)
        self.verbose_tool_use = kwargs.get("verbose_tool_use")

        langfuse_keys = TenantLangfuseService.filter_by_tenant(tenant_id=tenant_id)
        self.langfuse = None
        if langfuse_keys:
            langfuse = Langfuse(public_key=langfuse_keys.public_key, secret_key=langfuse_keys.secret_key,
                                host=langfuse_keys.host)
            if langfuse.auth_check():
                self.langfuse = langfuse
                trace_id = self.langfuse.create_trace_id()
                self.trace_context = {"trace_id": trace_id}
