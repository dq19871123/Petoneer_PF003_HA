"""Petoneer PF003 Home Assistant 图形化配置流 (ConfigFlow & OptionsFlow)。

支持从“涂鸦登录”开始的全套接入流程，并与已接入 HA 的 ESPHome ESP32 蓝牙代理无缝衔接：
1. 方式一（推荐）：涂鸦 App 账号登录 -> 自动拉取全量设备 -> 自动筛选 PF003 (di4at0w2/ceweigja)
   -> 自动匹配 ESPHome 蓝牙代理扫描到的 MAC -> 一键保存，日常 100% 纯本地控制。
2. 方式二（免 App 密码）：涂鸦云 Access ID/Secret + UID 或 Device ID 拉取密钥
   （适用于微信/验证码注册无密码或 1106 权限受限的新建云项目）。
3. 方式三（纯离线手动）：直接从 ESPHome 蓝牙代理扫描列表挑选设备 MAC 并手动填写密钥。
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .cloud_auth import (
    TuyaCloudAuthError,
    TuyaCloudClient,
    TuyaCloudConnectionError,
    TuyaCloudDeviceInfo,
    TuyaCloudError,
    normalize_mac,
)
from .const import (
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_APP_SCHEMA,
    CONF_AUTO_ENABLE_ON_TIME_CHANGE,
    CONF_COUNTRY_CODE,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_ENDPOINT,
    CONF_IDLE_DISCONNECT_SECONDS,
    CONF_LOCAL_KEY,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_POLL_INTERVAL_MINUTES,
    CONF_PRODUCT_ID,
    CONF_USER_UID,
    CONF_USERNAME,
    CONF_UUID,
    DEFAULT_AUTO_ENABLE_ON_TIME_CHANGE,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DEFAULT_PID,
    DEFAULT_POLL_INTERVAL_MINUTES,
    DOMAIN,
    SUPPORTED_PIDS,
    TUYA_APP_SCHEMAS,
    TUYA_BLE_V3_SERVICE_UUID,
    TUYA_BLE_V4_SERVICE_UUID,
    TUYA_CLOUD_ENDPOINTS,
    TUYA_MANUFACTURER_ID,
)
from .tuya_ble_protocol import (
    extract_pid_from_advertisement,
    match_bound_advertisement_uuid,
)

_LOGGER = logging.getLogger(__name__)

_PASSWORD_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD)
)
MANUAL_MAC_SENTINEL = "__manual__"


class PetoneerBleConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Petoneer PF003 独立集成配置流。"""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_mac: str = ""
        self._discovered_pid: str = ""
        self._cloud_devices: dict[str, TuyaCloudDeviceInfo] = {}
        self._selected_cloud_device: TuyaCloudDeviceInfo | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> PetoneerBleOptionsFlow:
        """返回选项配置流（调整空闲断连时长、同步频率等）。"""
        return PetoneerBleOptionsFlow(config_entry)

    # ------------------------------------------------------------------
    # ESPHome / 本地蓝牙自动发现入口
    # ------------------------------------------------------------------
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """当 ESPHome ESP32 蓝牙代理发现 0xFD50 / 0x1910 广播时触发。

        为避免误拦其他品牌的涂鸦蓝牙设备（实现与 ha_tuya_ble 和平共存），
        仅在广播载荷中明确识别出 PF003 官方 PID (di4at0w2 / ceweigja) 时弹出发现卡片。
        """
        pid = extract_pid_from_advertisement(
            discovery_info.service_data,
            discovery_info.manufacturer_data,
        )
        if pid not in SUPPORTED_PIDS:
            return self.async_abort(reason="not_supported")

        mac = normalize_mac(discovery_info.address)
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()

        self._discovered_mac = mac
        self._discovered_pid = pid
        self.context["title_placeholders"] = {
            "name": f"Petoneer PF003 ({mac[-5:]})"
        }
        return await self.async_step_user()

    # ------------------------------------------------------------------
    # 入口菜单：选择登录/添加方式
    # ------------------------------------------------------------------
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """让用户选择：涂鸦账号登录 / 涂鸦开发者令牌 / 纯离线手动配置。"""
        return self.async_show_menu(
            step_id="user",
            menu_options=["cloud_login", "cloud_token", "manual"],
        )

    # ------------------------------------------------------------------
    # 方式一：涂鸦云端 App 账号密码登录（自动拉取设备与 local_key）
    # ------------------------------------------------------------------
    async def async_step_cloud_login(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """使用涂鸦 IoT Access ID/Secret + 手机 App 账号密码登录拉取 PF003。"""
        errors: dict[str, str] = {}

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            client = TuyaCloudClient(
                session=session,
                endpoint=user_input[CONF_ENDPOINT],
                access_id=user_input[CONF_ACCESS_ID],
                access_secret=user_input[CONF_ACCESS_SECRET],
            )
            try:
                await client.async_login_with_account(
                    username=user_input[CONF_USERNAME],
                    password=user_input[CONF_PASSWORD],
                    country_code=user_input[CONF_COUNTRY_CODE],
                    app_schema=user_input[CONF_APP_SCHEMA],
                )
                devices = await client.async_get_user_devices()
            except TuyaCloudAuthError as err:
                _LOGGER.warning("涂鸦云端登录鉴权失败: %s", err)
                errors["base"] = "invalid_auth"
            except TuyaCloudConnectionError as err:
                _LOGGER.warning("无法连接涂鸦云服务器: %s", err)
                errors["base"] = "cannot_connect"
            except TuyaCloudError as err:
                _LOGGER.warning("涂鸦云端接口异常: %s", err)
                errors["base"] = "unknown"
            else:
                if not devices:
                    errors["base"] = "no_devices_found"
                else:
                    self._cloud_devices = {dev.device_id: dev for dev in devices}
                    return await self.async_step_select_device()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENDPOINT, default="https://openapi.tuyacn.com"
                ): vol.In(TUYA_CLOUD_ENDPOINTS),
                vol.Required(CONF_ACCESS_ID): str,
                vol.Required(CONF_ACCESS_SECRET): _PASSWORD_SELECTOR,
                vol.Required(CONF_APP_SCHEMA, default="smartlife"): vol.In(
                    TUYA_APP_SCHEMAS
                ),
                vol.Required(CONF_COUNTRY_CODE, default="86"): str,
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="cloud_login",
            data_schema=schema,
            errors=errors,
        )

    # ------------------------------------------------------------------
    # 方式二：涂鸦云开发者 Token + Device ID / UID 拉取（免 App 密码）
    # ------------------------------------------------------------------
    async def async_step_cloud_token(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """仅凭 Access ID/Secret 与任一 Device ID（或 UID）从云端拉取 local_key。"""
        errors: dict[str, str] = {}

        if user_input is not None:
            uid = user_input.get(CONF_USER_UID, "").strip()
            dev_id = user_input.get(CONF_DEVICE_ID, "").strip()
            if not uid and not dev_id:
                errors["base"] = "uid_or_device_id_required"
            else:
                session = async_get_clientsession(self.hass)
                client = TuyaCloudClient(
                    session=session,
                    endpoint=user_input[CONF_ENDPOINT],
                    access_id=user_input[CONF_ACCESS_ID],
                    access_secret=user_input[CONF_ACCESS_SECRET],
                )
                try:
                    devices = await client.async_fetch_by_uid_or_device_id(
                        uid=uid,
                        device_id=dev_id,
                    )
                except TuyaCloudAuthError as err:
                    _LOGGER.warning("涂鸦云端 Token 鉴权失败: %s", err)
                    errors["base"] = "invalid_auth"
                except TuyaCloudConnectionError as err:
                    _LOGGER.warning("无法连接涂鸦云服务器: %s", err)
                    errors["base"] = "cannot_connect"
                except TuyaCloudError as err:
                    _LOGGER.warning("涂鸦云端拉取失败: %s", err)
                    errors["base"] = "unknown"
                else:
                    if not devices:
                        errors["base"] = "no_devices_found"
                    else:
                        self._cloud_devices = {dev.device_id: dev for dev in devices}
                        return await self.async_step_select_device()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENDPOINT, default="https://openapi.tuyacn.com"
                ): vol.In(TUYA_CLOUD_ENDPOINTS),
                vol.Required(CONF_ACCESS_ID): str,
                vol.Required(CONF_ACCESS_SECRET): _PASSWORD_SELECTOR,
                vol.Optional(CONF_DEVICE_ID, default=""): str,
                vol.Optional(CONF_USER_UID, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="cloud_token",
            data_schema=schema,
            errors=errors,
        )

    # ------------------------------------------------------------------
    # 从云端设备列表中选择目标 PF003，并自动关联 ESPHome ESP32 蓝牙 MAC
    # ------------------------------------------------------------------
    async def async_step_select_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """展示从涂鸦云端拉取到的 PF003 设备，并标注 ESPHome 蓝牙在线状态。"""
        errors: dict[str, str] = {}
        ble_map = self._get_esphome_ble_snapshot()

        if user_input is not None:
            dev_id = user_input[CONF_DEVICE_ID]
            selected = self._cloud_devices[dev_id]
            self._selected_cloud_device = selected

            # 尝试按以下优先级自动锁定蓝牙 MAC：
            # 1) 自动发现传入的 MAC  2) 云端返回的 MAC  3) 通过广播 UUID/PID 匹配 ESPHome 扫描缓存
            matched_mac = (
                self._discovered_mac
                or selected.mac
                or self._match_cloud_device_to_ble(selected, ble_map)
            )
            if matched_mac:
                return await self._async_finish_entry(
                    name=selected.name,
                    mac=matched_mac,
                    device_id=selected.device_id,
                    uuid=selected.uuid,
                    local_key=selected.local_key,
                    product_id=selected.product_id or DEFAULT_PID,
                )
            # 若涂鸦云未返回 MAC 且广播尚未自动匹配，跳转到 ESPHome 蓝牙列表选择页
            return await self.async_step_select_ble()

        # 优先显示 PF003 (di4at0w2/ceweigja)；若云端列表中无精确 PID 匹配则列出全部带密钥设备兜底
        pf003_list = [d for d in self._cloud_devices.values() if d.is_pf003]
        display_list = pf003_list if pf003_list else list(self._cloud_devices.values())

        options: dict[str, str] = {}
        for dev in display_list:
            matched_mac = dev.mac or self._match_cloud_device_to_ble(dev, ble_map)
            if matched_mac and matched_mac in ble_map:
                info = ble_map[matched_mac]
                ble_badge = f"ESPHome已发现 RSSI {info.rssi}dBm ({info.source})"
            elif matched_mac:
                ble_badge = f"MAC: {matched_mac}"
            else:
                ble_badge = "下一步选择蓝牙MAC"
            tag = "[PF003]" if dev.is_pf003 else f"[PID:{dev.product_id}]"
            options[dev.device_id] = f"{tag} {dev.name} - {ble_badge}"

        schema = vol.Schema({vol.Required(CONF_DEVICE_ID): vol.In(options)})
        return self.async_show_form(
            step_id="select_device",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_select_ble(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """当云端接口未返回蓝牙 MAC 时，从 ESPHome ESP32 代理实时扫描列表中选择设备。"""
        errors: dict[str, str] = {}
        selected = self._selected_cloud_device
        if selected is None:
            return self.async_abort(reason="unknown")

        ble_choices = self._build_ble_dropdown_options()

        if user_input is not None:
            chosen = user_input.get("ble_select", MANUAL_MAC_SENTINEL)
            raw_mac = (
                user_input.get(CONF_MAC, "")
                if chosen == MANUAL_MAC_SENTINEL
                else chosen
            )
            mac = normalize_mac(raw_mac)
            if not mac:
                errors["base"] = "invalid_mac"
            else:
                return await self._async_finish_entry(
                    name=selected.name,
                    mac=mac,
                    device_id=selected.device_id,
                    uuid=selected.uuid,
                    local_key=selected.local_key,
                    product_id=selected.product_id or DEFAULT_PID,
                )

        schema = vol.Schema(
            {
                vol.Required("ble_select", default=next(iter(ble_choices))): vol.In(
                    ble_choices
                ),
                vol.Optional(CONF_MAC, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="select_ble",
            data_schema=schema,
            errors=errors,
            description_placeholders={"device_name": selected.name},
        )

    # ------------------------------------------------------------------
    # 方式三：纯离线手动输入本地凭证（不连接任何外网）
    # ------------------------------------------------------------------
    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """纯离线手动配置模式，直接配合 ESPHome ESP32 代理建立本地控制。"""
        errors: dict[str, str] = {}
        ble_choices = self._build_ble_dropdown_options()

        if user_input is not None:
            chosen = user_input.get("ble_select", MANUAL_MAC_SENTINEL)
            raw_mac = (
                user_input.get(CONF_MAC, "")
                if chosen == MANUAL_MAC_SENTINEL
                else chosen
            )
            mac = normalize_mac(raw_mac)
            local_key = user_input[CONF_LOCAL_KEY].strip()
            dev_id = user_input[CONF_DEVICE_ID].strip()
            uuid = user_input[CONF_UUID].strip()

            if not mac:
                errors["base"] = "invalid_mac"
            elif len(local_key) < 6:
                errors["base"] = "invalid_local_key"
            else:
                return await self._async_finish_entry(
                    name=user_input[CONF_DEVICE_NAME].strip() or "Petoneer PF003",
                    mac=mac,
                    device_id=dev_id,
                    uuid=uuid,
                    local_key=local_key,
                    product_id=user_input[CONF_PRODUCT_ID],
                )

        default_select = (
            self._discovered_mac
            if self._discovered_mac in ble_choices
            else next(iter(ble_choices))
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE_NAME, default="Petoneer PF003"): str,
                vol.Required("ble_select", default=default_select): vol.In(ble_choices),
                vol.Optional(CONF_MAC, default=self._discovered_mac): str,
                vol.Required(CONF_DEVICE_ID): str,
                vol.Required(CONF_UUID): str,
                vol.Required(CONF_LOCAL_KEY): _PASSWORD_SELECTOR,
                vol.Required(
                    CONF_PRODUCT_ID, default=self._discovered_pid or DEFAULT_PID
                ): vol.In(sorted(SUPPORTED_PIDS)),
            }
        )
        return self.async_show_form(
            step_id="manual",
            data_schema=schema,
            errors=errors,
        )

    # ------------------------------------------------------------------
    # 辅助方法：ESPHome 蓝牙代理扫描缓存读取与条目保存
    # ------------------------------------------------------------------
    def _get_esphome_ble_snapshot(self) -> dict[str, BluetoothServiceInfoBleak]:
        """获取 HA（含 ESPHome ESP32 代理）当前发现的所有可连接 BLE 设备。"""
        result: dict[str, BluetoothServiceInfoBleak] = {}
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            mac = normalize_mac(info.address)
            if mac:
                result[mac] = info
        return result

    def _match_cloud_device_to_ble(
        self,
        dev: TuyaCloudDeviceInfo,
        ble_map: dict[str, BluetoothServiceInfoBleak],
    ) -> str:
        """通过 0xFD50 / 0x07D0 广播载荷将云端设备与 ESPHome 蓝牙缓存进行自动匹配。

        若同时发现多台候选设备且无法唯一确定，返回空字符串交由用户下一步手动勾选。
        """
        candidates: list[str] = []
        for mac, info in ble_map.items():
            if match_bound_advertisement_uuid(
                info.service_data,
                info.manufacturer_data,
                product_id=dev.product_id,
                uuid_str=dev.uuid,
            ):
                candidates.append(mac)
        return candidates[0] if len(candidates) == 1 else ""

    def _build_ble_dropdown_options(self) -> dict[str, str]:
        """构建按涂鸦蓝牙优先、RSSI 降序排列的 ESPHome 蓝牙设备下拉列表。"""
        ble_map = self._get_esphome_ble_snapshot()
        items: list[tuple[bool, int, str, str]] = []

        for mac, info in ble_map.items():
            is_tuya = bool(
                (
                    info.service_data
                    and (
                        TUYA_BLE_V4_SERVICE_UUID in info.service_data
                        or TUYA_BLE_V3_SERVICE_UUID in info.service_data
                    )
                )
                or (
                    info.manufacturer_data
                    and TUYA_MANUFACTURER_ID in info.manufacturer_data
                )
            )
            badge = "[Tuya BLE] " if is_tuya else ""
            dev_label = info.name or "Unknown BLE"
            label = f"{badge}{mac} - {dev_label} (RSSI {info.rssi}dBm, {info.source})"
            items.append((not is_tuya, -(info.rssi or -120), mac, label))

        items.sort()
        options: dict[str, str] = {mac: label for _, _, mac, label in items}
        options[MANUAL_MAC_SENTINEL] = "手动输入蓝牙 MAC 地址（请在下方填写）"
        return options

    async def _async_finish_entry(
        self,
        *,
        name: str,
        mac: str,
        device_id: str,
        uuid: str,
        local_key: str,
        product_id: str,
    ) -> FlowResult:
        """设置 unique_id 并持久化保存 ConfigEntry（不再保存任何涂鸦云密码）。"""
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=name,
            data={
                CONF_DEVICE_NAME: name,
                CONF_MAC: mac,
                CONF_DEVICE_ID: device_id,
                CONF_UUID: uuid,
                CONF_LOCAL_KEY: local_key,
                CONF_PRODUCT_ID: product_id,
            },
        )


class PetoneerBleOptionsFlow(config_entries.OptionsFlow):
    """PF003 运行期参数选项流（调整 ESPHome 断连时长、同步周期与改时间联动行为）。"""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        entry = getattr(self, "config_entry", None) or self._config_entry
        options = entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_IDLE_DISCONNECT_SECONDS,
                    default=options.get(
                        CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=15, max=300)),
                vol.Required(
                    CONF_POLL_INTERVAL_MINUTES,
                    default=options.get(
                        CONF_POLL_INTERVAL_MINUTES, DEFAULT_POLL_INTERVAL_MINUTES
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=360)),
                vol.Required(
                    CONF_AUTO_ENABLE_ON_TIME_CHANGE,
                    default=options.get(
                        CONF_AUTO_ENABLE_ON_TIME_CHANGE,
                        DEFAULT_AUTO_ENABLE_ON_TIME_CHANGE,
                    ),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
