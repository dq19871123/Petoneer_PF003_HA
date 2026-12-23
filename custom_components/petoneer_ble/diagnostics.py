"""Petoneer PF003 BLE 集成诊断数据导出模块（自动脱敏密钥与隐私标识）。

用户在真机调试或提交 GitHub Issue 时，可在 Home Assistant 设备页点击“下载诊断信息”，
安全导出协议版本、固件版本、ESPHome 代理信号与 DP 状态快照，而不会泄露 local_key / uuid / mac。
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_DEVICE_ID,
    CONF_LOCAL_KEY,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_USER_UID,
    CONF_USERNAME,
    CONF_UUID,
    DOMAIN,
)
from .coordinator import PetoneerPF003Coordinator

TO_REDACT = {
    CONF_LOCAL_KEY,
    CONF_UUID,
    CONF_MAC,
    CONF_DEVICE_ID,
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_USER_UID,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """返回已脱敏的 ConfigEntry 与 PF003 实时运行状态快照。"""
    coordinator: PetoneerPF003Coordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    state_summary: dict[str, Any] = {}
    if coordinator is not None and coordinator.data is not None:
        st = coordinator.data
        state_summary = {
            "product_id": coordinator.product_id,
            "ble_connected": st.ble_connected,
            "protocol_version": st.protocol_version,
            "firmware_version": st.firmware_version,
            "mcu_version": st.mcu_version,
            "rssi": st.rssi,
            "proxy_source": st.proxy_source,
            "last_sync_time": (
                st.last_sync_time.isoformat() if st.last_sync_time else None
            ),
            "battery": st.battery,
            "buzzer_enabled": st.buzzer_enabled,
            "manual_button_enabled": st.manual_button_enabled,
            "schedule": {
                "left_enabled": st.schedule.left_enabled,
                "left_hhmm": st.schedule.left_hhmm,
                "right_enabled": st.schedule.right_enabled,
                "right_hhmm": st.schedule.right_hhmm,
            },
            "countdown": {
                "left_remaining_minutes": st.countdown.left_remaining_minutes,
                "right_remaining_minutes": st.countdown.right_remaining_minutes,
                "left_plan_status": st.bowl_plan_status("left"),
                "right_plan_status": st.bowl_plan_status("right"),
            },
            "history_count": len(st.history),
            "recent_history": [item.to_dict() for item in st.history[:10]],
        }

    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "entry_options": dict(entry.options),
        "runtime_state": state_summary,
    }
