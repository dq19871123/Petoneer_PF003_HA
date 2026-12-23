"""Petoneer PF003 传感器实体平台 (Sensor)。

提供 4 个只读传感器实体：
1. battery          : 电池剩余电量百分比 (DP 11, %, DIAGNOSTIC)
2. left_countdown   : 左餐盒开盖倒计时 (DP 102 Byte 0..1, 分钟; 属性附带 plan_status: counting/executed/idle)
3. right_countdown  : 右餐盒开盖倒计时 (DP 102 Byte 2..3, 分钟; 属性附带 plan_status: counting/executed/idle)
4. last_open_record : 最近一次开盖记录摘要 (DP 103; 属性附带完整历史记录数组及 ESPHome 代理连接诊断信息)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import PF003State, PetoneerPF003Coordinator
from .entity import PetoneerPF003Entity


@dataclass(frozen=True, kw_only=True)
class PF003SensorDescription(SensorEntityDescription):
    """PF003 传感器描述扩展类，支持自定义状态值与附加属性提取函数。"""

    value_fn: Callable[[PF003State], Any]
    attrs_fn: Callable[[PF003State], dict[str, Any]] | None = None


def _left_countdown_attrs(state: PF003State) -> dict[str, Any]:
    return {
        "plan_status": state.bowl_plan_status("left"),
        "scheduled_time": state.schedule.left_hhmm,
        "timer_enabled": state.schedule.left_enabled,
    }


def _right_countdown_attrs(state: PF003State) -> dict[str, Any]:
    return {
        "plan_status": state.bowl_plan_status("right"),
        "scheduled_time": state.schedule.right_hhmm,
        "timer_enabled": state.schedule.right_enabled,
    }


def _last_open_record_value(state: PF003State) -> str | None:
    if not state.history:
        return None
    return state.history[0].format_summary()


def _last_open_record_attrs(state: PF003State) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "total_records": len(state.history),
        "history": [entry.to_dict() for entry in state.history[:20]],
        "ble_connected": state.ble_connected,
        "rssi": state.rssi,
        "proxy_source": state.proxy_source,
        "protocol_version": state.protocol_version,
        "last_sync_time": (
            state.last_sync_time.isoformat() if state.last_sync_time else None
        ),
    }
    if state.history:
        latest = state.history[0].to_dict()
        attrs.update(
            {
                "last_bowl": latest["bowl"],
                "last_trigger": latest["trigger"],
                "last_timestamp": latest["timestamp"],
                "last_datetime": latest["datetime"],
            }
        )
    return attrs


SENSOR_DESCRIPTIONS: tuple[PF003SensorDescription, ...] = (
    PF003SensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda state: state.battery,
    ),
    PF003SensorDescription(
        key="left_countdown",
        translation_key="left_countdown",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:timer-outline",
        value_fn=lambda state: state.countdown.left_remaining_minutes,
        attrs_fn=_left_countdown_attrs,
    ),
    PF003SensorDescription(
        key="right_countdown",
        translation_key="right_countdown",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:timer",
        value_fn=lambda state: state.countdown.right_remaining_minutes,
        attrs_fn=_right_countdown_attrs,
    ),
    PF003SensorDescription(
        key="last_open_record",
        translation_key="last_open_record",
        icon="mdi:clipboard-text-clock-outline",
        value_fn=_last_open_record_value,
        attrs_fn=_last_open_record_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """加载 PF003 传感器平台实体。"""
    coordinator: PetoneerPF003Coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        PF003SensorEntity(coordinator, desc) for desc in SENSOR_DESCRIPTIONS
    )


class PF003SensorEntity(PetoneerPF003Entity, SensorEntity):
    """PF003 传感器实体实现。"""

    entity_description: PF003SensorDescription

    def __init__(
        self,
        coordinator: PetoneerPF003Coordinator,
        description: PF003SensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """返回传感器最新状态值。"""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """返回附加诊断及历史记录属性。"""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
