"""Petoneer PF003 双餐喂食器 DP 字节级编解码模块。

依据 Petoneer v3.6.0 源码（DoubleMealFeederDeviceInfoActivity.java、
DoubleMealFeederLogActivity.java、StaticUtils.java、qdpdpbq.java）1:1 校验实现：
- DP 2   (DT_BOOL ): False=开左餐盒, True=开右餐盒
- DP 101 (DT_RAW  ): 6 Bytes [left_en(1B)][left_min(2B_be)][right_en(1B)][right_min(2B_be)]
- DP 102 (DT_RAW  ): 4 Bytes [left_cd(2B_be)][right_cd(2B_be)]
- DP 103 (DT_RAW  ): 上报每 5 Bytes 一条 [(trigger<<4)|bowl (1B)][unix_ts (4B_le)]；
                     写入 5 Bytes 全 0x00 主动触发全量日志上报。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, time, timezone
import struct
from typing import Literal

BowlSide = Literal["left", "right"]
TriggerSource = Literal["button", "app", "timer", "unknown"]
PlanStatus = Literal["counting", "executed", "idle"]

TRIGGER_CODE_MAP: dict[int, TriggerSource] = {
    0: "button",  # 设备物理按键开启 (bl_device_button_on)
    1: "app",     # App/HA 远程按钮开启 (bl_app_button_on)
    2: "timer",   # 定时计划自动开启 (bl_timed_on)
}

TRIGGER_LABEL_ZH: dict[TriggerSource, str] = {
    "button": "实体按键开启",
    "app": "远程开启",
    "timer": "定时开启",
    "unknown": "未知方式",
}

BOWL_LABEL_ZH: dict[BowlSide, str] = {
    "left": "左餐盒",
    "right": "右餐盒",
}


@dataclass(frozen=True)
class DualBowlSchedule:
    """DP 101 解析结果：左、右餐盒各自唯一的单次定时开盖计划。"""

    left_enabled: bool = False
    left_minutes: int = 0   # 距当天 00:00 的总分钟数 (0..1439)
    right_enabled: bool = False
    right_minutes: int = 0  # 距当天 00:00 的总分钟数 (0..1439)

    @property
    def left_time(self) -> time:
        """返回左餐盒计划时间的 datetime.time 对象。"""
        minutes = max(0, min(self.left_minutes, 1439))
        return time(hour=minutes // 60, minute=minutes % 60)

    @property
    def right_time(self) -> time:
        """返回右餐盒计划时间的 datetime.time 对象。"""
        minutes = max(0, min(self.right_minutes, 1439))
        return time(hour=minutes // 60, minute=minutes % 60)

    @property
    def left_hhmm(self) -> str:
        """返回左餐盒格式化时间 HH:MM。"""
        t = self.left_time
        return f"{t.hour:02d}:{t.minute:02d}"

    @property
    def right_hhmm(self) -> str:
        """返回右餐盒格式化时间 HH:MM。"""
        t = self.right_time
        return f"{t.hour:02d}:{t.minute:02d}"


@dataclass(frozen=True)
class DualBowlCountdown:
    """DP 102 解析结果：左、右餐盒距离下次开盖的剩余分钟数。"""

    left_remaining_minutes: int = 0
    right_remaining_minutes: int = 0


@dataclass(frozen=True)
class FeedHistoryEntry:
    """DP 103 单条 5 字节开盖历史事件。"""

    bowl: BowlSide
    trigger: TriggerSource
    trigger_code: int
    timestamp: int  # 秒级 UNIX 时间戳

    def to_local_datetime(self, tz: timezone | None = None) -> datetime:
        """将秒级 UNIX 时间戳转换为本地/指定时区 datetime。"""
        effective_tz = tz if tz is not None else datetime.now().astimezone().tzinfo
        return datetime.fromtimestamp(self.timestamp, tz=effective_tz)

    def to_dict(self, tz: timezone | None = None) -> dict[str, object]:
        """转换为适合写入 HA 实体 extra_state_attributes 的字典结构。"""
        dt = self.to_local_datetime(tz=tz)
        return {
            "bowl": self.bowl,
            "bowl_label": BOWL_LABEL_ZH[self.bowl],
            "trigger": self.trigger,
            "trigger_label": TRIGGER_LABEL_ZH[self.trigger],
            "timestamp": self.timestamp,
            "datetime": dt.strftime("%Y-%m-%d %H:%M:%S"),
        }

    def format_summary(self, tz: timezone | None = None) -> str:
        """生成简洁可读的状态摘要文本（精确到秒，便于区分同分钟内多次操作）。"""
        dt = self.to_local_datetime(tz=tz)
        return (
            f"{dt.strftime('%Y-%m-%d %H:%M:%S')} "
            f"{BOWL_LABEL_ZH[self.bowl]} ({TRIGGER_LABEL_ZH[self.trigger]})"
        )


class PF003Codec:
    """PF003 蓝牙空口字节 / App Hex / 云端 Base64 编解码工具类。"""

    # ------------------------------------------------------------------
    # DP 2: 立即开盖
    # ------------------------------------------------------------------
    @staticmethod
    def encode_open_bowl(bowl: BowlSide) -> bool:
        """返回 DP 2 布尔负载：False=左餐盒，True=右餐盒。"""
        if bowl == "left":
            return False
        if bowl == "right":
            return True
        raise ValueError(f"无效的餐盒位置: {bowl!r}，仅支持 'left' 或 'right'")

    # ------------------------------------------------------------------
    # DP 101: 双餐定时开盖计划 (空口固定 6 Bytes)
    # ------------------------------------------------------------------
    @staticmethod
    def time_to_minutes(value: time | str | int) -> int:
        """将 datetime.time、'HH:MM[:SS]' 字符串或整数分钟统一转换为 0..1439。"""
        if isinstance(value, int):
            minutes = value
        elif isinstance(value, time):
            minutes = value.hour * 60 + value.minute
        elif isinstance(value, str):
            parts = value.strip().split(":")
            if len(parts) not in (2, 3):
                raise ValueError(f"时间格式错误: {value!r}，应为 HH:MM 或 HH:MM:SS")
            hour, minute = int(parts[0]), int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"小时或分钟超出有效范围: {value!r}")
            minutes = hour * 60 + minute
        else:
            raise TypeError(f"不支持的时间类型: {type(value)!r}")

        if not (0 <= minutes < 1440):
            raise ValueError(f"分钟数超出有效范围 [0, 1439]: {minutes}")
        return minutes

    @classmethod
    def encode_dp101_bytes(
        cls,
        left_enabled: bool,
        left_time: time | str | int,
        right_enabled: bool,
        right_time: time | str | int,
    ) -> bytes:
        """将双餐计划编码为蓝牙空口 6 字节原始二进制 (>BHBH)。"""
        l_min = cls.time_to_minutes(left_time)
        r_min = cls.time_to_minutes(right_time)
        return struct.pack(
            ">BHBH",
            1 if left_enabled else 0,
            l_min,
            1 if right_enabled else 0,
            r_min,
        )

    @staticmethod
    def decode_dp101_bytes(raw: bytes) -> DualBowlSchedule:
        """将蓝牙空口 6 字节 DP 101 解码为 DualBowlSchedule。"""
        if len(raw) != 6:
            raise ValueError(f"DP 101 需要 6 字节原始数据，实际收到 {len(raw)} 字节")
        l_en, l_min, r_en, r_min = struct.unpack(">BHBH", raw)
        return DualBowlSchedule(
            left_enabled=(l_en == 1),
            left_minutes=l_min,
            right_enabled=(r_en == 1),
            right_minutes=r_min,
        )

    @classmethod
    def decode_dp101_hex(cls, hex_str: str) -> DualBowlSchedule:
        """解码 App 层 12 位十六进制字符串。"""
        return cls.decode_dp101_bytes(bytes.fromhex(hex_str))

    # ------------------------------------------------------------------
    # DP 102: 双餐开盖倒计时 (空口固定 4 Bytes)
    # ------------------------------------------------------------------
    @staticmethod
    def decode_dp102_bytes(raw: bytes) -> DualBowlCountdown:
        """将蓝牙空口 4 字节 DP 102 解码为 DualBowlCountdown。"""
        if len(raw) != 4:
            raise ValueError(f"DP 102 需要 4 字节原始数据，实际收到 {len(raw)} 字节")
        l_cd, r_cd = struct.unpack(">HH", raw)
        return DualBowlCountdown(
            left_remaining_minutes=l_cd,
            right_remaining_minutes=r_cd,
        )

    @classmethod
    def decode_dp102_hex(cls, hex_str: str) -> DualBowlCountdown:
        """解码 App 层 8 位十六进制字符串。"""
        return cls.decode_dp102_bytes(bytes.fromhex(hex_str))

    # ------------------------------------------------------------------
    # DP 103: 开盖历史记录与刷新指令 (每条 5 Bytes / 请求 5 Bytes 全 0)
    # ------------------------------------------------------------------
    @staticmethod
    def encode_dp103_refresh_bytes() -> bytes:
        """生成 DP 103 主动拉取全量日志指令（5 字节全 0x00）。"""
        return b"\x00\x00\x00\x00\x00"

    @staticmethod
    def decode_dp103_bytes(raw: bytes) -> list[FeedHistoryEntry]:
        """解码 DP 103 历史开盖记录（按时间戳降序排列，最新在前）。

        每条 5 字节结构：
        - Byte 0 高 4 位: 触发方式 (0=实体按键, 1=App/远程, 2=定时)
        - Byte 0 低 4 位: 餐盒位置 (0=左餐盒, 非0=右餐盒)
        - Byte 1..4     : 32 位无符号小端序 UNIX 秒级时间戳 (<I)
        """
        entries: list[FeedHistoryEntry] = []
        usable_len = len(raw) - (len(raw) % 5)
        for offset in range(0, usable_len, 5):
            b0, ts = struct.unpack("<BI", raw[offset : offset + 5])
            if ts == 0:
                continue
            trigger_code = (b0 >> 4) & 0x0F
            bowl_code = b0 & 0x0F
            entries.append(
                FeedHistoryEntry(
                    bowl="left" if bowl_code == 0 else "right",
                    trigger=TRIGGER_CODE_MAP.get(trigger_code, "unknown"),
                    trigger_code=trigger_code,
                    timestamp=ts,
                )
            )
        entries.sort(key=lambda item: item.timestamp, reverse=True)
        return entries

    @classmethod
    def decode_dp103_hex(cls, hex_str: str) -> list[FeedHistoryEntry]:
        """解码 App 层 10*N 十六进制历史日志字符串。"""
        return cls.decode_dp103_bytes(bytes.fromhex(hex_str))

    @staticmethod
    def merge_history_entries(
        existing: list[FeedHistoryEntry],
        incoming: list[FeedHistoryEntry],
        max_entries: int = 100,
    ) -> list[FeedHistoryEntry]:
        """合并已有与新上报的 DP 103 记录（去重并按时间戳降序），防止单条增量上报或空回显包覆盖全量历史。"""
        if not incoming:
            return list(existing)
        merged_map: dict[tuple[str, int, int], FeedHistoryEntry] = {}
        for item in existing:
            merged_map[(item.bowl, item.trigger_code, item.timestamp)] = item
        for item in incoming:
            merged_map[(item.bowl, item.trigger_code, item.timestamp)] = item
        merged = sorted(
            merged_map.values(),
            key=lambda item: item.timestamp,
            reverse=True,
        )
        return merged[: max(1, max_entries)]

    # ------------------------------------------------------------------
    # 餐盒计划执行状态判定 (对齐 DoubleMealFeederDeviceInfoActivity.java 并容忍晶振微小秒差)
    # ------------------------------------------------------------------
    @staticmethod
    def resolve_bowl_plan_status(
        bowl: BowlSide,
        schedule: DualBowlSchedule,
        countdown: DualBowlCountdown,
        history: list[FeedHistoryEntry],
        now: datetime | None = None,
    ) -> PlanStatus:
        """推断单侧餐盒当前计划状态：'counting' / 'executed' / 'idle'。"""
        rem = (
            countdown.left_remaining_minutes
            if bowl == "left"
            else countdown.right_remaining_minutes
        )
        if rem > 0:
            return "counting"

        target_min = schedule.left_minutes if bowl == "left" else schedule.right_minutes
        if target_min == 0:
            return "idle"

        ref_now = (now or datetime.now()).astimezone()
        for item in history:
            if item.bowl != bowl or item.trigger != "timer":
                continue
            dt = datetime.fromtimestamp(item.timestamp, tz=ref_now.tzinfo)
            rec_min = dt.hour * 60 + dt.minute
            # 允许 ±3 分钟晶振秒差（防止 07:30 计划在 07:29:59 触发时因跨分被漏判为 idle）
            if dt.date() == ref_now.date() and abs(rec_min - target_min) <= 3:
                return "executed"
        return "idle"

    # ------------------------------------------------------------------
    # 云端 Base64 与空口原始字节互转
    # ------------------------------------------------------------------
    @staticmethod
    def wire_bytes_to_cloud_b64(raw: bytes) -> str:
        """空口原始字节转涂鸦云端 Base64 字符串。"""
        return base64.b64encode(raw).decode("ascii")

    @staticmethod
    def cloud_b64_to_wire_bytes(b64_str: str) -> bytes:
        """涂鸦云端 Base64 字符串转空口原始字节。"""
        return base64.b64decode(b64_str)
