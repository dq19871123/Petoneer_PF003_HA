"""Petoneer PF003 公共实体基类模块。"""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL_PF003
from .coordinator import PetoneerPF003Coordinator


class PetoneerPF003Entity(CoordinatorEntity[PetoneerPF003Coordinator]):
    """所有 PF003 实体（Button / Switch / Time / Sensor）的共享基类。"""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PetoneerPF003Coordinator,
        entity_key: str,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_id}_{entity_key}"

    @property
    def device_info(self) -> DeviceInfo:
        """向 Home Assistant 设备注册表汇报统一的 PF003 硬件元数据。"""
        state = self.coordinator.data
        sw_version: str | None = None
        if state and state.firmware_version:
            sw_version = (
                f"{state.firmware_version} (MCU {state.mcu_version})"
                if state.mcu_version
                else state.firmware_version
            )

        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.device_id)},
            connections={(CONNECTION_BLUETOOTH, self.coordinator.address)},
            name=self.coordinator.device_name,
            manufacturer=MANUFACTURER,
            model=MODEL_PF003,
            hw_version=f"PID: {self.coordinator.product_id}",
            sw_version=sw_version,
        )

    @property
    def available(self) -> bool:
        """按需短连 BLE 设备始终允许手动唤醒重连，避免单次后台轮询超时导致按钮灰显不可点击。"""
        return True
