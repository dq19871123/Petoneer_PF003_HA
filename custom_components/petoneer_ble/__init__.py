"""Petoneer BLE Home Assistant 自定义集成主入口。

负责：
1. 根据 ConfigEntry 初始化 PetoneerPF003Coordinator 并完成首次蓝牙同步；
2. 注册 button / switch / time / sensor 四个实体平台；
3. 注册原子双餐计划写入服务 petoneer_ble.set_dual_schedule 与强制同步服务 petoneer_ble.sync_now；
4. 处理选项更新重载与集成安全卸载（释放 ESPHome ESP32 代理蓝牙连接）。
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DEVICE_ID,
    DOMAIN,
    SERVICE_SET_DUAL_SCHEDULE,
    SERVICE_SYNC_NOW,
)
from .coordinator import PetoneerPF003Coordinator

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.SWITCH,
    Platform.TIME,
    Platform.SENSOR,
]

SERVICE_SET_DUAL_SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_DEVICE_ID): cv.string,
        vol.Required("left_enabled"): cv.boolean,
        vol.Required("left_time"): cv.time,
        vol.Required("right_enabled"): cv.boolean,
        vol.Required("right_time"): cv.time,
    }
)

SERVICE_SYNC_NOW_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_DEVICE_ID): cv.string,
    }
)


def _resolve_target_coordinator(
    hass: HomeAssistant, device_id: str | None
) -> PetoneerPF003Coordinator:
    """根据可选的涂鸦 device_id 定位目标 PF003 协调器；若全站仅 1 台设备则自动选中。"""
    coordinators: dict[str, PetoneerPF003Coordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        raise HomeAssistantError("当前没有已配置的 Petoneer PF003 设备")

    if device_id:
        for coord in coordinators.values():
            if coord.device_id == device_id or coord.entry.entry_id == device_id:
                return coord
        raise HomeAssistantError(f"未找到 device_id={device_id} 对应的 PF003 设备")

    if len(coordinators) == 1:
        return next(iter(coordinators.values()))

    raise HomeAssistantError(
        "当前配置了多台 PF003 设备，请在调用服务时显式指定 device_id 参数"
    )


def _async_register_services(hass: HomeAssistant) -> None:
    """注册集成级自定义服务（幂等，仅注册一次）。"""
    if not hass.services.has_service(DOMAIN, SERVICE_SET_DUAL_SCHEDULE):

        async def _handle_set_dual_schedule(call: ServiceCall) -> None:
            coord = _resolve_target_coordinator(hass, call.data.get(CONF_DEVICE_ID))
            await coord.async_set_dual_schedule(
                left_enabled=call.data["left_enabled"],
                left_time=call.data["left_time"],
                right_enabled=call.data["right_enabled"],
                right_time=call.data["right_time"],
            )

        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_DUAL_SCHEDULE,
            _handle_set_dual_schedule,
            schema=SERVICE_SET_DUAL_SCHEDULE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_SYNC_NOW):

        async def _handle_sync_now(call: ServiceCall) -> None:
            coord = _resolve_target_coordinator(hass, call.data.get(CONF_DEVICE_ID))
            await coord.async_request_refresh()

        hass.services.async_register(
            DOMAIN,
            SERVICE_SYNC_NOW,
            _handle_sync_now,
            schema=SERVICE_SYNC_NOW_SCHEMA,
        )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """初始化集成域并注册自定义服务。"""
    hass.data.setdefault(DOMAIN, {})
    _async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """加载单个 Petoneer PF003 配置条目。"""
    coordinator = PetoneerPF003Coordinator(hass, entry)

    # 首次加载尝试做一次蓝牙同步；若喂食器此时暂时失联不阻断 HA 启动，后续手动操作或轮询将自动重连
    try:
        await coordinator.async_refresh()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning(
            "[%s] 初始化首次蓝牙同步未成功（实体仍会加载，操作时自动重连）: %s",
            coordinator.device_name,
            err,
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    _async_register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """当用户在 UI 中修改 Options（如空闲断连秒数或轮询周期）时重载集成。"""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """卸载配置条目并安全断开 BLE 连接。"""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: PetoneerPF003Coordinator | None = hass.data.get(DOMAIN, {}).pop(
            entry.entry_id, None
        )
        if coordinator is not None:
            await coordinator.async_shutdown()
    return unload_ok
