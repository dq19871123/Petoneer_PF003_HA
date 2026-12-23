"""涂鸦 IoT 云端纯异步认证与设备凭证拉取客户端。

用于首次添加设备时完成“从涂鸦登录开始”的全流程，自动获取 PF003 的：
- device_id (设备 ID)
- uuid      (16 位硬件 BLE UUID，用于 PAIR_REQ 握手)
- local_key (16 位本地 AES 通信密钥，前 6 字节作为 login_key)
- mac       (蓝牙 MAC 地址，用于与 ESPHome ESP32 代理扫描结果自动匹配)
- product_id (确认是否为 di4at0w2 / ceweigja)

凭证保存到 Home Assistant ConfigEntry 后，日常控制 100% 走 ESPHome 本地蓝牙，
不再依赖外网或涂鸦云端。
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp

from .const import SUPPORTED_PIDS

_LOGGER = logging.getLogger(__name__)

# 空请求体的标准 SHA-256 十六进制摘要（涂鸦 OpenAPI v2.0 签名规范）
EMPTY_BODY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class TuyaCloudError(Exception):
    """涂鸦云端 API 调用异常基类。"""

    def __init__(self, message: str, code: int | str | None = None) -> None:
        super().__init__(message)
        self.code = code


class TuyaCloudAuthError(TuyaCloudError):
    """涂鸦云端鉴权或登录失败异常（如 Access Secret 错误、账号密码错误、1106 权限拒绝）。"""


class TuyaCloudConnectionError(TuyaCloudError):
    """涂鸦云端网络连接或超时异常。"""


@dataclass(frozen=True)
class TuyaCloudDeviceInfo:
    """从涂鸦云端提取的单个 BLE 设备凭证结构。"""

    device_id: str
    name: str
    product_id: str
    uuid: str
    local_key: str
    mac: str  # 标准化大写冒号格式 "AA:BB:CC:DD:EE:FF"，若云端未返回则为空字符串
    category: str = ""

    @property
    def is_pf003(self) -> bool:
        """是否为 PF003 官方双 PID 之一。"""
        return self.product_id in SUPPORTED_PIDS


def normalize_mac(raw_mac: str | None) -> str:
    """将各种格式的 MAC 地址标准化为大写冒号格式 XX:XX:XX:XX:XX:XX。"""
    if not raw_mac:
        return ""
    cleaned = "".join(ch for ch in raw_mac.strip().upper() if ch in "0123456789ABCDEF")
    if len(cleaned) != 12:
        return ""
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def calculate_tuya_sign(
    access_id: str,
    access_secret: str,
    method: str,
    path_with_query: str,
    body_str: str,
    timestamp_ms: str,
    access_token: str = "",
    nonce: str = "",
) -> str:
    """计算涂鸦 OpenAPI v2.0 HMAC-SHA256 请求签名（返回大写十六进制）。

    涂鸦签名拼接规则：
        string_to_sign = f"{METHOD}\\n{SHA256(body)}\\n{headers}\\n{path_with_query}"
        sign_payload   = f"{access_id}{access_token}{timestamp_ms}{nonce}{string_to_sign}"
        sign           = HMAC-SHA256(access_secret, sign_payload).upper()
    """
    content_sha256 = (
        hashlib.sha256(body_str.encode("utf-8")).hexdigest()
        if body_str
        else EMPTY_BODY_SHA256
    )
    string_to_sign = f"{method.upper()}\n{content_sha256}\n\n{path_with_query}"
    sign_payload = f"{access_id}{access_token}{timestamp_ms}{nonce}{string_to_sign}"
    return (
        hmac.new(
            access_secret.encode("utf-8"),
            sign_payload.encode("utf-8"),
            hashlib.sha256,
        )
        .hexdigest()
        .upper()
    )


class TuyaCloudClient:
    """纯异步 aiohttp 涂鸦 IoT OpenAPI 客户端（不阻塞 Home Assistant 事件循环）。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        endpoint: str,
        access_id: str,
        access_secret: str,
    ) -> None:
        self._session = session
        self._endpoint = endpoint.rstrip("/")
        self._access_id = access_id.strip()
        self._access_secret = access_secret.strip()
        self._access_token: str = ""
        self._uid: str = ""

    @property
    def uid(self) -> str:
        """当前登录用户的涂鸦 UID。"""
        return self._uid

    @staticmethod
    def _build_path_with_query(path: str, params: dict[str, Any] | None = None) -> str:
        """按涂鸦签名规范对 Query 参数按字典序排序并编码。"""
        if not params:
            return path
        sorted_items = sorted((k, v) for k, v in params.items() if v is not None)
        query_str = urlencode(sorted_items)
        return f"{path}?{query_str}" if query_str else path

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        use_token: bool = True,
    ) -> dict[str, Any]:
        """发送带 HMAC-SHA256 签名的涂鸦 OpenAPI HTTP 请求。"""
        path_with_query = self._build_path_with_query(path, params)
        url = f"{self._endpoint}{path_with_query}"
        body_str = (
            json.dumps(body, separators=(",", ":"), ensure_ascii=False)
            if body is not None
            else ""
        )
        timestamp_ms = str(int(time.time() * 1000))
        token = self._access_token if use_token else ""

        sign = calculate_tuya_sign(
            access_id=self._access_id,
            access_secret=self._access_secret,
            method=method,
            path_with_query=path_with_query,
            body_str=body_str,
            timestamp_ms=timestamp_ms,
            access_token=token,
        )

        headers: dict[str, str] = {
            "client_id": self._access_id,
            "sign": sign,
            "sign_method": "HMAC-SHA256",
            "t": timestamp_ms,
            "mode": "cors",
            "Content-Type": "application/json",
        }
        if token:
            headers["access_token"] = token

        try:
            async with self._session.request(
                method.upper(),
                url,
                headers=headers,
                data=body_str.encode("utf-8") if body_str else None,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                resp.raise_for_status()
                payload: dict[str, Any] = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TuyaCloudConnectionError(f"无法连接涂鸦云服务器: {err}") from err

        if not payload.get("success"):
            code = payload.get("code")
            msg = payload.get("msg", "Unknown Tuya API error")
            _LOGGER.warning("涂鸦云 API 返回错误 [%s] %s (path=%s)", code, msg, path)
            # 常见认证/签名/权限错误码归类为 TuyaCloudAuthError
            if code in (1001, 1004, 1005, 1010, 1106, 1109, 2009, 2401, 2406):
                raise TuyaCloudAuthError(f"[{code}] {msg}", code=code)
            raise TuyaCloudError(f"[{code}] {msg}", code=code)

        return payload

    async def async_login_with_account(
        self,
        username: str,
        password: str,
        country_code: str = "86",
        app_schema: str = "smartlife",
    ) -> str:
        """方式一：使用涂鸦 App 账号密码执行授权登录，获取 access_token 与 uid。

        对应涂鸦 Smart Home 云端授权登录接口：
        POST /v1.0/iot-01/associated-users/actions/authorized-login
        """
        password_md5 = hashlib.md5(password.encode("utf-8")).hexdigest()
        body = {
            "username": username.strip(),
            "password": password_md5,
            "country_code": str(country_code).strip().lstrip("+"),
            "schema": app_schema.strip(),
        }
        resp = await self._request(
            "POST",
            "/v1.0/iot-01/associated-users/actions/authorized-login",
            body=body,
            use_token=False,
        )
        result = resp.get("result") or {}
        self._access_token = str(result.get("access_token", ""))
        self._uid = str(result.get("uid", ""))
        if not self._access_token or not self._uid:
            raise TuyaCloudAuthError("登录响应缺少 access_token 或 uid")
        _LOGGER.debug("涂鸦云端账号登录成功，uid=%s", self._uid)
        return self._uid

    async def async_fetch_client_token(self) -> str:
        """方式二：仅使用 Access ID / Access Secret 获取云端应用级令牌 (grant_type=1)。"""
        resp = await self._request(
            "GET",
            "/v1.0/token",
            params={"grant_type": 1},
            use_token=False,
        )
        result = resp.get("result") or {}
        self._access_token = str(result.get("access_token", ""))
        if not self._access_token:
            raise TuyaCloudAuthError("获取涂鸦云端 Token 失败")
        return self._access_token

    async def async_get_device_detail(self, device_id: str) -> dict[str, Any]:
        """获取单个设备的完整详情（包含 local_key、uuid、product_id、uid、mac 等）。"""
        resp = await self._request("GET", f"/v1.0/devices/{device_id.strip()}")
        return resp.get("result") or {}

    async def async_get_user_devices(self, uid: str | None = None) -> list[TuyaCloudDeviceInfo]:
        """拉取指定用户账号下的所有设备凭证列表，并尽量补齐蓝牙 MAC 地址。"""
        target_uid = (uid or self._uid).strip()
        raw_devices: list[dict[str, Any]] = []

        if target_uid:
            try:
                resp = await self._request("GET", f"/v1.0/users/{target_uid}/devices")
                result = resp.get("result")
                if isinstance(result, list):
                    raw_devices = result
            except TuyaCloudError as err:
                _LOGGER.debug(
                    "调用 /v1.0/users/%s/devices 失败 (%s)，尝试回退到 associated-users 接口",
                    target_uid,
                    err,
                )

        if not raw_devices:
            # 回退接口：部分 Smart Home 项目通过 associated-users 分页查询设备
            resp = await self._request(
                "GET",
                "/v1.0/iot-01/associated-users/devices",
                params={"size": 100},
            )
            result = resp.get("result") or {}
            if isinstance(result, dict) and isinstance(result.get("devices"), list):
                raw_devices = result["devices"]
            elif isinstance(result, list):
                raw_devices = result

        return await self._parse_and_enrich_devices(raw_devices)

    async def async_fetch_by_uid_or_device_id(
        self,
        *,
        uid: str = "",
        device_id: str = "",
    ) -> list[TuyaCloudDeviceInfo]:
        """使用应用级 Token，通过已知 UID 或单个 Device ID 拉取设备列表与密钥。

        如果用户仅填入了在 Petoneer App “关于设备”看到的单个 device_id，
        会先查询该设备详情拿到其所属 uid，再自动拉取同账号下的全部设备。
        """
        await self.async_fetch_client_token()

        resolved_uid = uid.strip()
        single_dev: dict[str, Any] | None = None

        if device_id.strip():
            single_dev = await self.async_get_device_detail(device_id.strip())
            if not resolved_uid and single_dev.get("uid"):
                resolved_uid = str(single_dev["uid"])

        if resolved_uid:
            try:
                devices = await self.async_get_user_devices(resolved_uid)
                if devices:
                    return devices
            except TuyaCloudError as err:
                _LOGGER.debug("通过 uid=%s 拉取设备列表失败: %s", resolved_uid, err)

        if single_dev and single_dev.get("id"):
            return await self._parse_and_enrich_devices([single_dev])

        return []

    async def _parse_and_enrich_devices(
        self, raw_devices: list[dict[str, Any]]
    ) -> list[TuyaCloudDeviceInfo]:
        """标准化设备字段，并对缺失 local_key 或 mac 的 PF003 设备补充查询详情。"""
        devices: list[TuyaCloudDeviceInfo] = []
        seen_ids: set[str] = set()

        for item in raw_devices:
            dev_id = str(item.get("id") or item.get("device_id") or "").strip()
            if not dev_id or dev_id in seen_ids:
                continue
            seen_ids.add(dev_id)

            product_id = str(item.get("product_id") or "").strip()
            uuid = str(item.get("uuid") or "").strip()
            local_key = str(item.get("local_key") or "").strip()
            mac = normalize_mac(item.get("mac"))
            name = str(item.get("name") or f"Petoneer {dev_id[-4:]}").strip()
            category = str(item.get("category") or "").strip()

            # 对 PF003 或缺少关键字段的蓝牙设备，补充查一次单设备详情
            if (not local_key or not uuid or not mac) and (
                product_id in SUPPORTED_PIDS or not product_id
            ):
                try:
                    detail = await self.async_get_device_detail(dev_id)
                    product_id = product_id or str(detail.get("product_id") or "").strip()
                    uuid = uuid or str(detail.get("uuid") or "").strip()
                    local_key = local_key or str(detail.get("local_key") or "").strip()
                    mac = mac or normalize_mac(detail.get("mac"))
                    name = name or str(detail.get("name") or "").strip()
                    category = category or str(detail.get("category") or "").strip()
                except TuyaCloudError as err:
                    _LOGGER.debug("补充查询设备 %s 详情失败: %s", dev_id, err)

            if not local_key or not uuid:
                continue

            devices.append(
                TuyaCloudDeviceInfo(
                    device_id=dev_id,
                    name=name,
                    product_id=product_id,
                    uuid=uuid,
                    local_key=local_key,
                    mac=mac,
                    category=category,
                )
            )

        # 将 PF003 (di4at0w2 / ceweigja) 排在最前面
        devices.sort(key=lambda d: (not d.is_pf003, d.name.lower()))
        return devices
