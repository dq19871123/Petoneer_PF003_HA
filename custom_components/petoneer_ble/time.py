"""Petoneer PF003 时间选择器实体平台 (Time)。

提供 2 个原生时间实体，直接对应 PF003 左、右餐盒各自唯一的单次定时槽位 (DP 101)：
1. left_open_time  : 左餐盒计划开盖时间 (DP 101 Byte 1..2)
2. right_open_time : 右餐盒计划开盖时间 (DP 101 Byte 4..5)

在 HA 界面修改任意一侧时间时，协调器会自动保留另一侧配置并打包为完整 6 字节下发；
若在集成选项中启用了 auto_enable_on_time_change（默认开启，与原厂 App 一致），
同时会自动将该侧定时开关置为打开。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

from homeassistant.components.time import TimeEntity, TimeEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .codec import BowlSide
from .const import DOMAIN
from .coordinator import PetoneerPF003Coordinator
from .entity import PetoneerPF003Entity


@dataclass(frozen=True, kw_only=True)
class PF003TimeDescription(TimeEntityDescription):
    """PF003 时间选择器描述扩展类。"""

    bowl: BowlSide


TIME_DESCRIPTIONS: tuple[PF003TimeDescription, ...] = (
    PF003TimeDescription(
        key="left_open_time",
        translation_key="left_open_time",
        icon="mdi:clock-outline",
        bowl="left",
    ),
    PF003TimeDescription(
        key="right_open_time",
        translation_key="right_open_time",
        icon="mdi:clock",
        bowl="right",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """加载 PF003 时间选择器平台实体。"""
    coordinator: PetoneerPF003Coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        PF003TimeEntity(coordinator, desc) for desc in TIME_DESCRIPTIONS
    )


class PF003TimeEntity(PetoneerPF003Entity, TimeEntity):
    """PF003 餐盒开盖时刻 TimeEntity 实现。"""

    entity_description: PF003TimeDescription

    def __init__(
        self,
        coordinator: PetoneerPF003Coordinator,
        description: PF003TimeDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> time | None:
        """返回当前缓存的计划开盖时刻 (HH:MM:00)。"""
        state = self.coordinator.data
        if state is None:
            return None
        if self.entity_description.bowl == "left":
            return state.schedule.left_time
        return state.schedule.right_time

    async def async_set_value(self, value: time) -> None:
        """更新该侧开盖时刻并原子化打包下发 DP 101。"""
        await self.coordinator.async_set_bowl_open_time(
            self.entity_description.bowl, value
        )
