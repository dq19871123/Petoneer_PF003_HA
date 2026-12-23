"""Petoneer PF003 开关实体平台 (Switch)。

提供 4 个开关实体：
1. left_timer_enabled  : 左餐盒单次定时使能开关 (DP 101 Byte 0)
2. right_timer_enabled : 右餐盒单次定时使能开关 (DP 101 Byte 3)
3. feed_buzzer         : 开盖蜂鸣器提示音开关 (DP 104；App UI 隐藏项，此处完整暴露)
4. manual_button       : 机身实体手动开盖按键使能 (DP 105；固件 >= 2.0，True=允许按键，False=禁用防误触)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import PF003State, PetoneerPF003Coordinator
from .entity import PetoneerPF003Entity


@dataclass(frozen=True, kw_only=True)
class PF003SwitchDescription(SwitchEntityDescription):
    """PF003 开关描述扩展类，绑定状态读取与开关控制方法。"""

    is_on_fn: Callable[[PF003State], bool | None]
    set_fn: Callable[[PetoneerPF003Coordinator, bool], Awaitable[None]]


SWITCH_DESCRIPTIONS: tuple[PF003SwitchDescription, ...] = (
    PF003SwitchDescription(
        key="left_timer_enabled",
        translation_key="left_timer_enabled",
        icon="mdi:clock-check-outline",
        is_on_fn=lambda state: state.schedule.left_enabled,
        set_fn=lambda coord, val: coord.async_set_bowl_timer_enabled("left", val),
    ),
    PF003SwitchDescription(
        key="right_timer_enabled",
        translation_key="right_timer_enabled",
        icon="mdi:clock-check",
        is_on_fn=lambda state: state.schedule.right_enabled,
        set_fn=lambda coord, val: coord.async_set_bowl_timer_enabled("right", val),
    ),
    PF003SwitchDescription(
        key="feed_buzzer",
        translation_key="feed_buzzer",
        icon="mdi:volume-high",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda state: state.buzzer_enabled,
        set_fn=lambda coord, val: coord.async_set_buzzer(val),
    ),
    PF003SwitchDescription(
        key="manual_button",
        translation_key="manual_button",
        icon="mdi:gesture-tap-button",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda state: state.manual_button_enabled,
        set_fn=lambda coord, val: coord.async_set_manual_button(val),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """加载 PF003 开关平台实体。"""
    coordinator: PetoneerPF003Coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        PF003SwitchEntity(coordinator, desc) for desc in SWITCH_DESCRIPTIONS
    )


class PF003SwitchEntity(PetoneerPF003Entity, SwitchEntity):
    """PF003 开关实体实现。"""

    entity_description: PF003SwitchDescription

    def __init__(
        self,
        coordinator: PetoneerPF003Coordinator,
        description: PF003SwitchDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """返回开关当前布尔状态。"""
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """打开开关并下发对应 DP 指令。"""
        await self.entity_description.set_fn(self.coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """关闭开关并下发对应 DP 指令。"""
        await self.entity_description.set_fn(self.coordinator, False)
