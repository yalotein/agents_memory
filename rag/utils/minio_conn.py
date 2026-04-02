#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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

import logging
import time
from io import BytesIO
from typing import Tuple
from urllib.parse import urlparse

from minio import Minio
from minio.commonconfig import CopySource
from minio.error import InvalidResponseError, S3Error

from rag import settings
from rag.utils import singleton


@singleton
class RAGFlowMinio:
    def __init__(self):
        self.conn = None
        self._forced_secure: bool | None = None
        self._cert_check: bool = self._resolve_cert_check()
        self.__open__()

    def __open__(self, force_secure: bool | None = None):
        try:
            if self.conn:
                self.__close__()
        except Exception:
            pass

        if force_secure is not None:
            self._forced_secure = force_secure

        try:
            endpoint, secure = self._resolve_endpoint(self._forced_secure)
            self.conn = Minio(
                endpoint,
                access_key=settings.MINIO["user"],
                secret_key=settings.MINIO["password"],
                secure=secure,
                cert_check=self._cert_check,
            )
        except Exception:
            logging.exception(
                "Fail to connect %s " % settings.MINIO.get("host"))

    def _resolve_cert_check(self) -> bool:
        """
        标题: 解析 MinIO 证书校验策略

        Input:
          - 参数:
              - skip_cert_verify (bool|str|None, optional): 读取自 settings.MINIO["skip_cert_verify"]。
        Output:
          - 返回:
              - bool: True 表示启用证书校验，False 表示跳过。
          - 副作用:
              - 无
          - 错误:
              - 无
        Why:
          - 在开发环境中常使用自签证书，允许通过配置跳过校验；生产默认启用校验以保证安全。
        References:
          - MinIO Python Client `cert_check` 参数说明。
        Calls:
          - 无
        Example:
          - 输入: skip_cert_verify="true" -> 输出 False（跳过校验）
          - 输入: skip_cert_verify=None -> 输出 True（校验）
        """
        config = settings.MINIO or {}
        raw_flag = config.get("skip_cert_verify")
        if raw_flag is None:
            return True
        if isinstance(raw_flag, bool):
            skip_verify = raw_flag
        else:
            skip_verify = str(raw_flag).strip().lower() in {"1", "true", "yes", "on"}
        return not skip_verify

    def _resolve_endpoint(self, override_secure: bool | None = None) -> Tuple[str, bool]:
        """
        标题: 解析 MinIO Endpoint 与协议

        Input:
          - 参数:
              - override_secure (bool|None, optional, default=None): 若提供则强制使用对应协议。
          - 上下文:
              - settings.MINIO (dict): 自 `service_conf` 解析的对象存储配置。
        Output:
          - 返回:
              - Tuple[str, bool]: (endpoint, secure)，endpoint 不包含 scheme。
          - 副作用:
              - 无
          - 错误:
              - ValueError: 缺少 host 配置时抛出。
        Why:
          - 支持 `https://host:port` 与 `host:port` 两种写法，并允许运行时覆盖，从而兼顾各种部署需求。
        References:
          - MinIO Python Client - https://min.io/docs/minio/linux/developers/python/API.html#Python-Client-API-Reference
        Calls:
          - urlparse (urllib.parse#urlparse): 解析带 scheme 的 host。
        Example:
          - 输入: host="https://minio.acme.io:9000", override_secure=None -> 输出 ("minio.acme.io:9000", True)
          - 边界/错误: host 为空 -> ValueError。
        """
        config = settings.MINIO or {}
        raw_host = config.get("host")
        if not raw_host:
            raise ValueError("MINIO host is not configured")

        if override_secure is not None:
            return self._strip_scheme(raw_host), override_secure

        secure_config = config.get("secure")
        parsed_host = self._strip_scheme(raw_host)
        inferred_secure = False

        if isinstance(raw_host, str) and "://" in raw_host:
            parsed = urlparse(raw_host)
            inferred_secure = parsed.scheme.lower() == "https"
            parsed_host = parsed.netloc or parsed.path

        if secure_config is None:
            secure = inferred_secure
        else:
            if isinstance(secure_config, bool):
                secure = secure_config
            else:
                secure = str(secure_config).strip().lower() in {"1", "true", "yes", "on"}

        return parsed_host, secure

    def _strip_scheme(self, host: str) -> str:
        """
        标题: 去除 MinIO host 中的 scheme

        Input:
          - 参数:
              - host (str, required): 可能包含 scheme 的 host，如 "https://minio:9000"。
        Output:
          - 返回:
              - str: 去除 scheme 之后的 host:port。
          - 副作用:
              - 无
          - 错误:
              - 无
        Why:
          - MinIO SDK 期望传入不带 scheme 的 endpoint。本方法统一处理配置差异。
        References:
          - MinIO Python Client endpoint 参数说明。
        Calls:
          - urlparse (urllib.parse#urlparse): 当包含 scheme 时解析 host。
        Example:
          - 输入: "https://minio.example.com:9000"
          - 输出: "minio.example.com:9000"
        """
        if "://" not in host:
            return host
        parsed = urlparse(host)
        return parsed.netloc or parsed.path

    def _handle_https_mismatch(self, exc: Exception) -> bool:
        """
        标题: 自动修复 MinIO HTTP/HTTPS 不匹配

        Input:
          - 参数:
              - exc (Exception, required): 捕获到的 MinIO 调用异常。
        Output:
          - 返回:
              - bool: True 表示检测到 HTTP→HTTPS 不匹配并已触发重连。
          - 副作用:
              - 调用 self.__open__(force_secure=True) 重建连接。
          - 错误:
              - 无
        Why:
          - 某些部署默认启用 HTTPS，但配置遗失导致客户端仍用 HTTP。动态侦测并切换协议，可避免接口长时间阻塞。
        References:
          - MinIO InvalidResponseError: https://min.io/docs/minio/linux/developers/python/API.html#exceptions
        Calls:
          - self.__open__ (rag/utils/minio_conn.py#RAGFlowMinio.__open__): 重建连接。
        Example:
          - 输入: exc message 包含 "Client sent an HTTP request to an HTTPS server"
          - 输出: True，并在下次调用中使用 HTTPS。
        """
        mismatch_text = "Client sent an HTTP request to an HTTPS server"
        if isinstance(exc, InvalidResponseError) and mismatch_text in str(exc):
            if self._forced_secure is True:
                return False
            logging.warning("Detected HTTP/HTTPS mismatch for MinIO, reopening with secure=True")
            self.__open__(force_secure=True)
            return True
        return False

    def __close__(self):
        del self.conn
        self.conn = None

    def health(self):
        bucket, fnm, binary = "txtxtxtxt1", "txtxtxtxt1", b"_t@@@1"
        try:
            if not self.conn.bucket_exists(bucket):
                self.conn.make_bucket(bucket)
            r = self.conn.put_object(bucket, fnm,
                                     BytesIO(binary),
                                     len(binary)
                                     )
            return r
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.health()
            logging.exception("MinIO health check failed")
            raise

    def put(self, bucket, fnm, binary, tenant_id=None):
        for _ in range(3):
            try:
                if not self.conn.bucket_exists(bucket):
                    self.conn.make_bucket(bucket)

                r = self.conn.put_object(bucket, fnm,
                                         BytesIO(binary),
                                         len(binary)
                                         )
                return r
            except Exception as exc:
                if self._handle_https_mismatch(exc):
                    continue
                logging.exception(f"Fail to put {bucket}/{fnm}:")
                self.__open__()
                time.sleep(1)

    def rm(self, bucket, fnm, tenant_id=None):
        try:
            self.conn.remove_object(bucket, fnm)
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.rm(bucket, fnm, tenant_id)
            logging.exception(f"Fail to remove {bucket}/{fnm}:")

    def get(self, bucket, filename, tenant_id=None):
        for _ in range(1):
            try:
                r = self.conn.get_object(bucket, filename)
                return r.read()
            except Exception as exc:
                if self._handle_https_mismatch(exc):
                    continue
                logging.exception(f"Fail to get {bucket}/{filename}")
                self.__open__()
                time.sleep(1)
        return

    def obj_exist(self, bucket, filename, tenant_id=None):
        try:
            if not self.conn.bucket_exists(bucket):
                return False
            if self.conn.stat_object(bucket, filename):
                return True
            else:
                return False
        except S3Error as e:
            if e.code in ["NoSuchKey", "NoSuchBucket", "ResourceNotFound"]:
                return False
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.obj_exist(bucket, filename, tenant_id)
            logging.exception(f"obj_exist {bucket}/{filename} got exception")
            return False

    def bucket_exists(self, bucket):
        try:
            if not self.conn.bucket_exists(bucket):
                return False
            else:
                return True
        except S3Error as e:
            if e.code in ["NoSuchKey", "NoSuchBucket", "ResourceNotFound"]:
                return False
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.bucket_exists(bucket)
            logging.exception(f"bucket_exist {bucket} got exception")
            return False

    def get_presigned_url(self, bucket, fnm, expires, tenant_id=None):
        for _ in range(10):
            try:
                return self.conn.get_presigned_url("GET", bucket, fnm, expires)
            except Exception as exc:
                if self._handle_https_mismatch(exc):
                    continue
                logging.exception(f"Fail to get_presigned {bucket}/{fnm}:")
                self.__open__()
                time.sleep(1)
        return

    def remove_bucket(self, bucket):
        try:
            if self.conn.bucket_exists(bucket):
                objects_to_delete = self.conn.list_objects(bucket, recursive=True)
                for obj in objects_to_delete:
                    self.conn.remove_object(bucket, obj.object_name)
                self.conn.remove_bucket(bucket)
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.remove_bucket(bucket)
            logging.exception(f"Fail to remove bucket {bucket}")

    def copy(self, src_bucket, src_path, dest_bucket, dest_path):
        try:
            if not self.conn.bucket_exists(dest_bucket):
                self.conn.make_bucket(dest_bucket)

            try:
                self.conn.stat_object(src_bucket, src_path)
            except Exception as e:
                logging.exception(f"Source object not found: {src_bucket}/{src_path}, {e}")
                return False

            self.conn.copy_object(
                dest_bucket,
                dest_path,
                CopySource(src_bucket, src_path),
            )
            return True

        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.copy(src_bucket, src_path, dest_bucket, dest_path)
            logging.exception(f"Fail to copy {src_bucket}/{src_path} -> {dest_bucket}/{dest_path}")
            return False

    def move(self, src_bucket, src_path, dest_bucket, dest_path):
        try:
            if self.copy(src_bucket, src_path, dest_bucket, dest_path):
                self.rm(src_bucket, src_path)
                return True
            else:
                logging.error(f"Copy failed, move aborted: {src_bucket}/{src_path}")
                return False
        except Exception as exc:
            if self._handle_https_mismatch(exc):
                return self.move(src_bucket, src_path, dest_bucket, dest_path)
            logging.exception(f"Fail to move {src_bucket}/{src_path} -> {dest_bucket}/{dest_path}")
            return False
