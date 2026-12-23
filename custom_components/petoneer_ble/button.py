"""Petoneer PF003 按钮实体平台 (Button)。

提供 3 个即时触发按钮：
1. open_left_bowl   : 左餐盒立即开盖 (DP 2 = False)
2. open_right_bowl  : 右餐盒立即开盖 (DP 2 = True)
3. refresh_feed_log : 刷新开盖历史日志 (DP 103 = 5 字节全 0)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import PetoneerPF003Coordinator
from .entity import PetoneerPF003Entity


@dataclass(frozen=True, kw_only=True)
class PF003ButtonDescription(ButtonEntityDescription):
    """PF003 按钮描述扩展类，绑定对应的异步控制协程。"""

    press_fn: Callable[[PetoneerPF003Coordinator], Awaitable[None]]


BUTTON_DESCRIPTIONS: tuple[PF003ButtonDescription, ...] = (
    PF003ButtonDescription(
        key="open_left_bowl",
        translation_key="open_left_bowl",
        icon="mdi:bowl-mix-outline",
        press_fn=lambda coord: coord.async_open_bowl("left"),
    ),
    PF003ButtonDescription(
        key="open_right_bowl",
        translation_key="open_right_bowl",
        icon="mdi:bowl-mix",
        press_fn=lambda coord: coord.async_open_bowl("right"),
    ),
    PF003ButtonDescription(
        key="refresh_feed_log",
        translation_key="refresh_feed_log",
        icon="mdi:history",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda coord: coord.async_refresh_history(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """加载 PF003 按钮平台实体。"""
    coordinator: PetoneerPF003Coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        PF003ButtonEntity(coordinator, desc) for desc in BUTTON_DESCRIPTIONS
    )


class PF003ButtonEntity(PetoneerPF003Entity, ButtonEntity):
    """PF003 动作按钮实体实现。"""

    entity_description: PF003ButtonDescription

    def __init__(
        self,
        coordinator: PetoneerPF003Coordinator,
        description: PF003ButtonDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """响应用户在 HA 面板点击按钮或自动化调用 button.press。"""
        await self.entity_description.press_fn(self.coordinator)
