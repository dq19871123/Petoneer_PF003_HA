"""Petoneer PF003 Home Assistant 数据协调器模块。

核心职责：
1. 维护基于 ESPHome ESP32 蓝牙代理的按需短连接（每次连接前从 HA 蓝牙核心动态获取最新
   BLEDevice，确保自动路由至信号最好的 ESP32 代理节点）；
2. 通过 asyncio.Lock 串行化所有 BLE GATT 建链、对时、DP 查询与控制指令，杜绝代理并发冲突；
3. 提供空闲自动断连定时器（默认 45 秒），及时释放 ESP32 有限的 BLE 并发槽位并延长 4×AA 电池续航；
4. 集中管理 PF003State 内存快照，确保修改单侧餐盒定时（DP 101）时原子合并另一侧状态，不丢失配置。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
import logging
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .codec import (
    BowlSide,
    DualBowlCountdown,
    DualBowlSchedule,
    FeedHistoryEntry,
    PF003Codec,
    PlanStatus,
)
from .const import (
    CONF_AUTO_ENABLE_ON_TIME_CHANGE,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_IDLE_DISCONNECT_SECONDS,
    CONF_LOCAL_KEY,
    CONF_MAC,
    CONF_POLL_INTERVAL_MINUTES,
    CONF_PRODUCT_ID,
    CONF_UUID,
    DEFAULT_AUTO_ENABLE_ON_TIME_CHANGE,
    DEFAULT_IDLE_DISCONNECT_SECONDS,
    DEFAULT_PID,
    DEFAULT_POLL_INTERVAL_MINUTES,
    DOMAIN,
    DP_BATTERY,
    DP_BUZZER_SWITCH,
    DP_COUNTDOWN,
    DP_FACTORY_RESET,
    DP_FEED_HISTORY,
    DP_MANUAL_BUTTON,
    DP_MEAL_SCHEDULE,
    DP_QUICK_OPEN,
    DT_BOOL,
    DT_RAW,
)
from .tuya_ble_protocol import TuyaBleClient

_LOGGER = logging.getLogger(__name__)


@dataclass
class PF003State:
    """PF003 设备完整运行状态快照（供所有 HA 实体统一读取）。"""

    battery: int | None = None
    schedule: DualBowlSchedule = field(default_factory=DualBowlSchedule)
    countdown: DualBowlCountdown = field(default_factory=DualBowlCountdown)
    history: list[FeedHistoryEntry] = field(default_factory=list)
    buzzer_enabled: bool | None = None
    manual_button_enabled: bool | None = None

    firmware_version: str = ""
    mcu_version: str = ""
    protocol_version: str = ""
    ble_connected: bool = False
    rssi: int | None = None
    proxy_source: str = ""
    last_sync_time: datetime | None = None

    def bowl_plan_status(self, bowl: BowlSide) -> PlanStatus:
        """推断左/右餐盒计划状态：counting / executed / idle。"""
        return PF003Codec.resolve_bowl_plan_status(
            bowl=bowl,
            schedule=self.schedule,
            countdown=self.countdown,
            history=self.history,
        )


class PetoneerPF003Coordinator(DataUpdateCoordinator[PF003State]):
    """PF003 专属蓝牙数据与指令协调器。"""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.address: str = str(entry.data[CONF_MAC]).upper()
        self.device_id: str = str(entry.data[CONF_DEVICE_ID])
        self.uuid: str = str(entry.data[CONF_UUID])
        self.local_key: str = str(entry.data[CONF_LOCAL_KEY])
        self.product_id: str = str(entry.data.get(CONF_PRODUCT_ID, DEFAULT_PID))
        self.device_name: str = str(
            entry.data.get(CONF_DEVICE_NAME) or entry.title or "Petoneer PF003"
        )

        self._state = PF003State()
        self._ble_lock = asyncio.Lock()
        self._dp_received_event = asyncio.Event()
        self._idle_disconnect_unsub: CALLBACK_TYPE | None = None

        self._ble_client = TuyaBleClient(
            address=self.address,
            device_id=self.device_id,
            uuid=self.uuid,
            local_key=self.local_key,
            product_id=self.product_id,
            name=self.device_name,
            on_dp_update=self._handle_dp_update,
            on_disconnect=self._handle_disconnect,
        )

        poll_minutes = self.poll_interval_minutes
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.address}",
            update_interval=timedelta(minutes=poll_minutes),
        )
        # 预填初始空状态，确保首次离线启动时实体仍可正常注册
        self.data = self._state

    @property
    def idle_disconnect_seconds(self) -> int:
        """蓝牙空闲自动断连时间（秒）。"""
        return int(
            self.entry.options.get(
                CONF_IDLE_DISCONNECT_SECONDS, DEFAULT_IDLE_DISCONNECT_SECONDS
            )
        )

    @property
    def poll_interval_minutes(self) -> int:
        """后台低频轮询周期（分钟）。"""
        return int(
            self.entry.options.get(
                CONF_POLL_INTERVAL_MINUTES, DEFAULT_POLL_INTERVAL_MINUTES
            )
        )

    @property
    def auto_enable_on_time_change(self) -> bool:
        """在 HA 面板修改餐盒时间时，是否像原厂 App 一样自动开启该侧定时开关。"""
        return bool(
            self.entry.options.get(
                CONF_AUTO_ENABLE_ON_TIME_CHANGE, DEFAULT_AUTO_ENABLE_ON_TIME_CHANGE
            )
        )

    # ------------------------------------------------------------------
    # BLE 连接管理（ESPHome ESP32 代理适配 + 空闲自动断连）
    # ------------------------------------------------------------------
    def _refresh_advertisement_meta(self) -> None:
        """从 HA 蓝牙核心缓存刷新最新 RSSI 与所属 ESPHome 代理名称。"""
        service_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        if service_info is not None:
            self._state.rssi = service_info.rssi
            self._state.proxy_source = str(service_info.source)

    def _cancel_idle_timer(self) -> None:
        if self._idle_disconnect_unsub is not None:
            self._idle_disconnect_unsub()
            self._idle_disconnect_unsub = None

    def _schedule_idle_disconnect(self) -> None:
        """重置空闲自动断连倒计时，释放 ESP32 代理槽位并保护电池续航。"""
        self._cancel_idle_timer()
        delay = max(10, self.idle_disconnect_seconds)

        @callback
        def _on_idle_timeout(_now: datetime) -> None:
            self._idle_disconnect_unsub = None
            self.hass.async_create_task(self._async_idle_disconnect())

        self._idle_disconnect_unsub = async_call_later(
            self.hass, delay, _on_idle_timeout
        )

    async def _async_idle_disconnect(self) -> None:
        """空闲超时后安全断开 BLE 连接。"""
        if self._ble_lock.locked():
            # 仍有指令在执行，顺延一次检查
            self._schedule_idle_disconnect()
            return
        async with self._ble_lock:
            if self._ble_client.is_connected:
                _LOGGER.debug(
                    "[%s] 空闲达到 %d 秒，主动断开 BLE 释放 ESPHome 槽位",
                    self.device_name,
                    self.idle_disconnect_seconds,
                )
                await self._ble_client.async_disconnect()
                self._state.ble_connected = False
                self.async_set_updated_data(self._state)

    async def _async_ensure_connected_locked(self) -> None:
        """在持有 _ble_lock 的前提下确保与 PF003 的 BLE 加密会话已建立。"""
        self._cancel_idle_timer()
        self._refresh_advertisement_meta()

        if self._ble_client.is_connected:
            return

        # 每次建链都动态获取最新 BLEDevice，以适配 ESPHome ESP32 代理热重连与多代理漫游
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise HomeAssistantError(
                f"ESPHome 蓝牙代理当前未扫描到可连接的 PF003 ({self.address})，"
                "请确认喂食器电池有电且在 ESP32 信号范围内，并已关闭手机端 Petoneer/涂鸦 App 后台连接。"
            )

        info = await self._ble_client.async_connect(ble_device)
        self._state.ble_connected = True
        self._state.firmware_version = info.device_version
        self._state.mcu_version = info.mcu_version
        self._state.protocol_version = info.protocol_version

    async def async_shutdown(self) -> None:
        """卸载集成或 HA 关闭时彻底断开蓝牙连接并清理定时器。"""
        self._cancel_idle_timer()
        async with self._ble_lock:
            await self._ble_client.async_disconnect()
        await super().async_shutdown()

    # ------------------------------------------------------------------
    # 设备主动推送回调（DP 状态解析与断连处理）
    # ------------------------------------------------------------------
    @callback
    def _handle_disconnect(self) -> None:
        self._state.ble_connected = False
        self.async_set_updated_data(self._state)

    @callback
    def _handle_dp_update(self, updates: dict[int, Any]) -> None:
        """将底层协议层解出的 DP 字典更新到 PF003State 并即时推送至所有实体。"""
        changed = False

        if DP_BATTERY in updates and isinstance(updates[DP_BATTERY], (int, float)):
            battery = int(updates[DP_BATTERY])
            # 源码 DoubleMealFeederDeviceInfoActivity:369 约定 0 表示未上报/无效电量
            if 0 < battery <= 100:
                self._state.battery = battery
                changed = True

        if DP_MEAL_SCHEDULE in updates:
            raw_101 = updates[DP_MEAL_SCHEDULE]
            try:
                raw_bytes = (
                    bytes.fromhex(raw_101)
                    if isinstance(raw_101, str)
                    else bytes(raw_101)
                )
                if len(raw_bytes) == 6:
                    self._state.schedule = PF003Codec.decode_dp101_bytes(raw_bytes)
                    changed = True
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("[%s] 解析 DP 101 失败: %s", self.device_name, err)

        if DP_COUNTDOWN in updates:
            raw_102 = updates[DP_COUNTDOWN]
            try:
                raw_bytes = (
                    bytes.fromhex(raw_102)
                    if isinstance(raw_102, str)
                    else bytes(raw_102)
                )
                if len(raw_bytes) == 4:
                    self._state.countdown = PF003Codec.decode_dp102_bytes(raw_bytes)
                    changed = True
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("[%s] 解析 DP 102 失败: %s", self.device_name, err)

        if DP_FEED_HISTORY in updates:
            raw_103 = updates[DP_FEED_HISTORY]
            try:
                raw_bytes = (
                    bytes.fromhex(raw_103)
                    if isinstance(raw_103, str)
                    else bytes(raw_103)
                )
                self._state.history = PF003Codec.decode_dp103_bytes(raw_bytes)
                changed = True
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("[%s] 解析 DP 103 失败: %s", self.device_name, err)

        if DP_BUZZER_SWITCH in updates:
            self._state.buzzer_enabled = bool(updates[DP_BUZZER_SWITCH])
            changed = True

        if DP_MANUAL_BUTTON in updates:
            self._state.manual_button_enabled = bool(updates[DP_MANUAL_BUTTON])
            changed = True

        if changed:
            self._state.last_sync_time = datetime.now().astimezone()
            self._dp_received_event.set()
            self.async_set_updated_data(self._state)

    # ------------------------------------------------------------------
    # DataUpdateCoordinator 周期轮询同步
    # ------------------------------------------------------------------
    async def _async_update_data(self) -> PF003State:
        """定期短连设备，同步系统时钟与全量 DP 状态（电量/计划/倒计时/日志/按键）。"""
        try:
            async with self._ble_lock:
                await self._async_ensure_connected_locked()
                # 像原厂 App (MainFragment.setTime) 一样主动同步一次本地时间，确保离线定时精准
                try:
                    await self._ble_client.async_publish_local_time()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("[%s] 主动同步本地时间忽略异常: %s", self.device_name, err)

                self._dp_received_event.clear()
                await self._ble_client.async_query_all_dps()

                # 等待设备通过 Notify 陆续推送全部 DP（及响应可能附带的对时请求）
                try:
                    await asyncio.wait_for(self._dp_received_event.wait(), timeout=3.0)
                    # 首包到达后再留 0.8s 接收后续紧邻的 DP 推送帧
                    await asyncio.sleep(0.8)
                except TimeoutError:
                    _LOGGER.debug("[%s] 等待 DP 全量上报超时，保留现有缓存", self.device_name)

                self._state.last_sync_time = datetime.now().astimezone()
                self._schedule_idle_disconnect()
                return self._state
        except Exception as err:
            raise UpdateFailed(f"同步 PF003 ({self.address}) 状态失败: {err}") from err

    # ------------------------------------------------------------------
    # 对外业务控制方法（供 Button / Switch / Time / Service 调用）
    # ------------------------------------------------------------------
    async def async_open_bowl(self, bowl: BowlSide) -> None:
        """DP 2: 立即弹开左餐盒 (False) 或右餐盒 (True)。"""
        dp_val = PF003Codec.encode_open_bowl(bowl)
        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            await self._ble_client.async_publish_dps([(DP_QUICK_OPEN, DT_BOOL, dp_val)])
            _LOGGER.info("[%s] 已下发立即开盖指令: %s", self.device_name, bowl)
            # 开盖后延迟拉取最新历史记录与倒计时
            await asyncio.sleep(0.6)
            try:
                await self._ble_client.async_publish_dps(
                    [(DP_FEED_HISTORY, DT_RAW, PF003Codec.encode_dp103_refresh_bytes())]
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("[%s] 开盖后刷新日志忽略异常: %s", self.device_name, err)
            self._schedule_idle_disconnect()

    async def async_refresh_history(self) -> None:
        """DP 103: 下发 5 字节全零请求硬件主动上报全部开盖历史日志。"""
        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            self._dp_received_event.clear()
            await self._ble_client.async_publish_dps(
                [(DP_FEED_HISTORY, DT_RAW, PF003Codec.encode_dp103_refresh_bytes())]
            )
            try:
                await asyncio.wait_for(self._dp_received_event.wait(), timeout=3.0)
            except TimeoutError:
                pass
            self._schedule_idle_disconnect()

    async def async_set_dual_schedule(
        self,
        *,
        left_enabled: bool,
        left_time: time | str | int,
        right_enabled: bool,
        right_time: time | str | int,
    ) -> None:
        """DP 101: 原子化下发左、右双餐盒完整 6 字节定时计划。"""
        payload = PF003Codec.encode_dp101_bytes(
            left_enabled=left_enabled,
            left_time=left_time,
            right_enabled=right_enabled,
            right_time=right_time,
        )
        new_schedule = PF003Codec.decode_dp101_bytes(payload)

        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            await self._ble_client.async_publish_dps(
                [(DP_MEAL_SCHEDULE, DT_RAW, payload)]
            )
            # 乐观更新本地状态，并短暂等待硬件回报新的 DP 102 倒计时
            self._state.schedule = new_schedule
            self._state.last_sync_time = datetime.now().astimezone()
            self.async_set_updated_data(self._state)
            await asyncio.sleep(0.5)
            self._schedule_idle_disconnect()

    async def async_set_bowl_timer_enabled(
        self, bowl: BowlSide, enabled: bool
    ) -> None:
        """单独切换左或右餐盒的定时开关（自动合并保留另一侧当前状态）。"""
        cur = self._state.schedule
        await self.async_set_dual_schedule(
            left_enabled=enabled if bowl == "left" else cur.left_enabled,
            left_time=cur.left_minutes,
            right_enabled=enabled if bowl == "right" else cur.right_enabled,
            right_time=cur.right_minutes,
        )

    async def async_set_bowl_open_time(self, bowl: BowlSide, value: time) -> None:
        """单独修改左或右餐盒的开盖时间（按选项决定是否自动开启该侧定时）。"""
        cur = self._state.schedule
        auto_enable = self.auto_enable_on_time_change
        left_enabled = (
            True if (bowl == "left" and auto_enable) else cur.left_enabled
        )
        right_enabled = (
            True if (bowl == "right" and auto_enable) else cur.right_enabled
        )
        await self.async_set_dual_schedule(
            left_enabled=left_enabled,
            left_time=value if bowl == "left" else cur.left_minutes,
            right_enabled=right_enabled,
            right_time=value if bowl == "right" else cur.right_minutes,
        )

    async def async_set_buzzer(self, enabled: bool) -> None:
        """DP 104: 设置开盖蜂鸣器提示音开关 (True=开启, False=静音)。"""
        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            await self._ble_client.async_publish_dps(
                [(DP_BUZZER_SWITCH, DT_BOOL, bool(enabled))]
            )
            self._state.buzzer_enabled = bool(enabled)
            self.async_set_updated_data(self._state)
            self._schedule_idle_disconnect()

    async def async_set_manual_button(self, enabled: bool) -> None:
        """DP 105: 设置机身实体手动开盖按键使能 (True=允许, False=禁用防误触; FW>=2.0)。"""
        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            await self._ble_client.async_publish_dps(
                [(DP_MANUAL_BUTTON, DT_BOOL, bool(enabled))]
            )
            self._state.manual_button_enabled = bool(enabled)
            self.async_set_updated_data(self._state)
            self._schedule_idle_disconnect()

    async def async_factory_reset_hardware(self) -> None:
        """DP 9: 下发恢复出厂指令（高危操作，仅在显式需要清空硬件规则时调用）。"""
        async with self._ble_lock:
            await self._async_ensure_connected_locked()
            await self._ble_client.async_publish_dps([(DP_FACTORY_RESET, DT_BOOL, True)])
            self._schedule_idle_disconnect()
