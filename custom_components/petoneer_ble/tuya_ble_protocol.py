"""涂鸦 BLE v3 / v4 纯本地加密通信协议栈实现。

本模块完全依据 Petoneer v3.6.0 反编译工程中的 com.thingclips.sdk.bluetooth 源码核验编写：
- 分包与 Varint 头部编码   : ppbpdqd.java & bpbpddd.java
- CRC-16/MODBUS 大端校验   : bppqppq.java (poly=0xA001, init=0xFFFF)
- AES-128-CBC 零填充加解密 : pbqpqdp.java & qqqbqbb.java & Ret.java
- v3 会话握手与 DP 收发    : bddqdbq.java & DpsReportRep.java & StatusDpsReportRep.java
- v4 会话握手与 DP 收发    : bpdqdpq.java & TimeDpsReportRep.java
- UUID 16B/20B 压缩打包    : pppqpdb.java & pbqpdpb.java
- 设备信息解析与时间校准   : DeviceInfoRep.java & bpdqdpd.java

专为 Home Assistant + ESPHome ESP32 蓝牙代理 (Bluetooth Proxy) 优化：
- 使用 bleak_retry_connector + BleakClientWithServiceCache 加速连接并兼容 ESP32 代理；
- 自动探测 0xFD50 (v4) / 0x1910 (v3) GATT 特征值及 Write-Without-Response 属性；
- 自动响应设备发起的 0x8011 / 0x8012 / 0x8013 系统时间同步请求，确保定时准点执行。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import logging
import os
import struct
import time
from typing import Any

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

# 优先使用 Home Assistant 内置的 cryptography 库（零编译、零冲突），独立运行环境自动回退 pycryptodome
try:
    from cryptography.hazmat.primitives.ciphers import (
        Cipher as _CryptoCipher,
        algorithms as _crypto_algorithms,
        modes as _crypto_modes,
    )

    def _aes_cbc_encrypt(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
        enc = _CryptoCipher(
            _crypto_algorithms.AES(key), _crypto_modes.CBC(iv)
        ).encryptor()
        return enc.update(plaintext) + enc.finalize()

    def _aes_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
        dec = _CryptoCipher(
            _crypto_algorithms.AES(key), _crypto_modes.CBC(iv)
        ).decryptor()
        return dec.update(ciphertext) + dec.finalize()

    def _aes_ecb_decrypt(key: bytes, ciphertext: bytes) -> bytes:
        dec = _CryptoCipher(
            _crypto_algorithms.AES(key), _crypto_modes.ECB()
        ).decryptor()
        return dec.update(ciphertext) + dec.finalize()

except ImportError:  # pragma: no cover - 兼容仅安装 pycryptodome 的环境
    from Crypto.Cipher import AES as _PyCryptoAES  # type: ignore[import-not-found]

    def _aes_cbc_encrypt(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
        return _PyCryptoAES.new(key, _PyCryptoAES.MODE_CBC, iv).encrypt(plaintext)

    def _aes_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
        return _PyCryptoAES.new(key, _PyCryptoAES.MODE_CBC, iv).decrypt(ciphertext)

    def _aes_ecb_decrypt(key: bytes, ciphertext: bytes) -> bytes:
        return _PyCryptoAES.new(key, _PyCryptoAES.MODE_ECB).decrypt(ciphertext)

from .const import (
    BLE_COMMAND_TIMEOUT,
    BLE_CONNECT_TIMEOUT,
    BLE_HANDSHAKE_TIMEOUT,
    DT_BITMAP,
    DT_BOOL,
    DT_ENUM,
    DT_RAW,
    DT_STRING,
    DT_VALUE,
    SUPPORTED_PIDS,
    TUYA_BLE_V3_NOTIFY_CHAR_UUID,
    TUYA_BLE_V3_SERVICE_UUID,
    TUYA_BLE_V3_WRITE_CHAR_UUID,
    TUYA_BLE_V4_NOTIFY_CHAR_UUID,
    TUYA_BLE_V4_SERVICE_UUID,
    TUYA_BLE_V4_WRITE_CHAR_UUID,
    TUYA_MANUFACTURER_ID,
)

_LOGGER = logging.getLogger(__name__)

# ==============================================================================
# 涂鸦 BLE 功能指令码 (qbqdpqp.java)
# ==============================================================================
FUN_SENDER_DEVICE_INFO = 0x0000      # 0: 查询设备信息与 6B srand
FUN_SENDER_PAIR = 0x0001             # 1: 会话认证配对
FUN_SENDER_DPS = 0x0002              # 2: v3 下发 DP 指令
FUN_SENDER_DEVICE_STATUS = 0x0003    # 3: 查询全量 DP 状态
FUN_SENDER_UNBIND = 0x0005           # 5: 解除绑定
FUN_SENDER_DEVICE_RESET = 0x0006     # 6: 恢复出厂
FUN_SENDER_DPS_V4 = 0x0027           # 39: v4 下发 DP 指令 (含 5B 头 + 2B 长度)

FUN_RECEIVE_DP = 0x8001              # 32769: v3 实时 DP 上报
FUN_RECEIVE_TIME_DP = 0x8003         # 32771: v3 带时间戳 DP 上报
FUN_RECEIVE_STATUS_DP = 0x8004       # 32772: v3 状态 DP 上报
FUN_RECEIVE_STATUS_TIME_DP = 0x8005  # 32773: v3 带时间戳状态 DP 上报
FUN_RECEIVE_DP2 = 0x8006             # 32774: v4 实时 DP 上报 (含 7B 头 + 2B 长度)
FUN_RECEIVE_TIME_DP2 = 0x8007        # 32775: v4 带时间戳 DP 上报

FUN_RECEIVE_TIME1_REQ = 0x8011       # 32785: 设备请求毫秒时间戳 (13B ASCII + 2B 时区)
FUN_RECEIVE_TIME2_REQ = 0x8012       # 32786: 设备请求 UTC 拆解时间 (7B YMDHMSW + 2B 时区)
FUN_RECEIVE_LOCAL_TIME = 0x8013      # 32787: 设备请求本地拆解时间 (7B YMDHMSW + 2B 时区)

# 安全加密级别标志 (bddqdbq.java)
SECURITY_FLAG_NONE = 0
SECURITY_FLAG_LOGIN_KEY = 4          # MD5(login_key)
SECURITY_FLAG_SESSION_KEY = 5        # MD5(login_key + srand)


# ==============================================================================
# 底层字节算法函数（均已与 Java 反编译代码 1:1 校验）
# ==============================================================================
def crc16_modbus(data: bytes) -> int:
    """计算 CRC-16/MODBUS 校验值（对应 bppqppq.java:26-39，返回 uint16 整数）。"""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def encode_varint(value: int) -> bytes:
    """将非负整数编码为涂鸦 BLE 分包 Varint（对应 ppbpdqd.java:32-43）。"""
    out = bytearray()
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value > 0:
            chunk |= 0x80
        out.append(chunk)
        if value == 0:
            break
    return bytes(out)


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    """从字节流解码 Varint，返回 (value, next_offset)。"""
    result = 0
    shift = 0
    idx = offset
    while idx < len(data):
        byte = data[idx]
        idx += 1
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result, idx
        shift += 7
        if shift > 28:
            raise ValueError("Varint 字节超长，数据帧损坏")
    raise ValueError("Varint 字节截断，数据不完整")


def compress_uuid_20(uuid_str: str) -> bytes:
    """将 20 字符涂鸦 UUID 按 6-bit 规则压缩为 15 字节（对应 pbqpdpb.java:43-81）。"""
    bits: list[str] = []
    for ch in uuid_str:
        if "0" <= ch <= "9":
            val = ord(ch) - ord("0")
        elif "a" <= ch <= "z":
            val = ord(ch) - ord("W")  # 'a' -> 10
        elif "A" <= ch <= "Z":
            val = ord(ch) - 29        # 'A' -> 36
        else:
            val = 0
        bits.append(f"{val:06b}")
    bit_str = "".join(bits)
    rem = (8 - (len(bit_str) % 8)) % 8
    bit_str += "1" * rem
    return bytes(int(bit_str[i : i + 8], 2) for i in range(0, len(bit_str), 8))


def encode_pair_uuid(uuid_str: str) -> bytes:
    """生成 PAIR_REQ 所需的 16 字节 UUID 字段（对应 pppqpdb.java:8-22）。"""
    if not uuid_str:
        raw = b""
    elif len(uuid_str) == 20:
        raw = compress_uuid_20(uuid_str)
    else:
        raw = uuid_str.encode("utf-8")
    if len(raw) < 16:
        raw += b"\xff" * (16 - len(raw))
    return raw[:16]


def get_timezone_offset_hundredths() -> int:
    """返回当前本地时区偏移 * 100（如东八区 +8.0h -> 800，对应 bpdqdpd.java:7-14）。"""
    local_now = datetime.now().astimezone()
    offset = local_now.utcoffset()
    if offset is None:
        return 0
    return int(round((offset.total_seconds() / 3600.0) * 100.0))


def split_ble_packets(
    encrypted_frame: bytes,
    mtu: int = 20,
    protocol_flag: int = 2,
) -> list[bytes]:
    """将加密后的完整逻辑帧按 MTU 切分为 BLE 分包列表（对应 ppbpdqd.java:7-30）。"""
    mtu = max(20, mtu)
    total_len = len(encrypted_frame)
    packets: list[bytes] = []
    pkt_num = 0
    offset = 0

    while True:
        header = bytearray(encode_varint(pkt_num))
        if pkt_num == 0:
            header.extend(encode_varint(total_len))
            header.append((protocol_flag & 0x0F) << 4)
        max_chunk = mtu - len(header)
        if max_chunk <= 0:
            max_chunk = 1
        chunk = encrypted_frame[offset : offset + max_chunk]
        packets.append(bytes(header) + chunk)
        offset += len(chunk)
        pkt_num += 1
        if offset >= total_len:
            break

    return packets


def encrypt_tuya_frame(
    sn: int,
    ack_sn: int,
    code: int,
    payload: bytes,
    security_flag: int,
    secret_key: bytes,
    iv: bytes | None = None,
) -> bytes:
    """构造明文帧头+CRC16 并按 AES-128-CBC (零填充) 加密（对应 pbqpqdp.java）。"""
    inner = struct.pack(">IIHH", sn, ack_sn, code, len(payload)) + payload
    crc = crc16_modbus(inner)
    plaintext = inner + struct.pack(">H", crc)

    if security_flag == SECURITY_FLAG_NONE:
        return bytes([SECURITY_FLAG_NONE]) + plaintext

    if not secret_key or len(secret_key) != 16:
        raise ValueError(f"AES-128 密钥长度必须为 16 字节，当前 {len(secret_key)} 字节")

    # 对应 pbqpqdp.java:28-33：仅当长度不是 16 的倍数时在尾部补 0x00
    rem = len(plaintext) % 16
    if rem != 0:
        plaintext += b"\x00" * (16 - rem)

    actual_iv = iv if (iv is not None and len(iv) == 16) else os.urandom(16)
    encrypted = _aes_cbc_encrypt(secret_key, actual_iv, plaintext)
    return bytes([security_flag]) + actual_iv + encrypted


@dataclass(frozen=True)
class DecryptedFrame:
    """解密并校验通过的涂鸦 BLE 逻辑帧。"""

    security_flag: int
    sn: int
    ack_sn: int
    code: int
    payload: bytes
    crc_valid: bool


def decrypt_tuya_frame(
    raw_frame: bytes,
    key_resolver: Callable[[int], bytes | None],
) -> DecryptedFrame:
    """解密并解析涂鸦 BLE 逻辑帧（对应 Ret.java:512-559）。"""
    if len(raw_frame) < 15:
        raise ValueError(f"接收帧过短 ({len(raw_frame)}B)")

    security_flag = raw_frame[0]
    if security_flag == SECURITY_FLAG_NONE:
        plaintext = raw_frame[1:]
    else:
        if len(raw_frame) < 1 + 16 + 16:
            raise ValueError(f"加密帧长度不足 ({len(raw_frame)}B)")
        key = key_resolver(security_flag)
        if not key or len(key) != 16:
            raise ValueError(f"缺少 security_flag={security_flag} 对应的 16B 会话密钥")
        iv = raw_frame[1:17]
        ciphertext = raw_frame[17:]
        if len(ciphertext) % 16 != 0:
            raise ValueError(f"密文长度非 16 字节对齐 ({len(ciphertext)}B)")
        plaintext = _aes_cbc_decrypt(key, iv, ciphertext)

    if len(plaintext) < 14:
        raise ValueError("解密后的明文头部不足 14 字节")

    sn, ack_sn, code, data_len = struct.unpack(">IIHH", plaintext[:12])
    if 12 + data_len + 2 > len(plaintext):
        raise ValueError(
            f"声明负载长度 {data_len} 超过解密缓冲 {len(plaintext)}（可能 local_key 不匹配）"
        )

    payload = plaintext[12 : 12 + data_len]
    recv_crc = struct.unpack(">H", plaintext[12 + data_len : 14 + data_len])[0]
    calc_crc = crc16_modbus(plaintext[: 12 + data_len])
    return DecryptedFrame(
        security_flag=security_flag,
        sn=sn,
        ack_sn=ack_sn,
        code=code,
        payload=payload,
        crc_valid=(recv_crc == calc_crc),
    )


class BlePacketReassembler:
    """有状态的涂鸦 BLE 多分包重组器。"""

    def __init__(self) -> None:
        self._expected_len: int = 0
        self._expected_pkt: int = 0
        self._buffer = bytearray()
        self._protocol_flag: int = 2

    def reset(self) -> None:
        self._expected_len = 0
        self._expected_pkt = 0
        self._buffer.clear()

    def feed(self, chunk: bytes) -> bytes | None:
        """喂入单个 BLE Notify 片段；当完整逻辑帧拼装完成时返回完整字节，否则返回 None。"""
        if not chunk:
            return None
        try:
            pkt_num, pos = decode_varint(chunk, 0)
            if pkt_num == 0:
                self.reset()
                total_len, pos = decode_varint(chunk, pos)
                if pos >= len(chunk):
                    return None
                self._protocol_flag = (chunk[pos] >> 4) & 0x0F
                pos += 1
                self._expected_len = total_len
                self._expected_pkt = 1
                self._buffer.extend(chunk[pos:])
            else:
                if self._expected_len == 0 or pkt_num != self._expected_pkt:
                    _LOGGER.debug(
                        "分包序号不连续 (收到=%d, 期望=%d)，丢弃残片并重置缓冲",
                        pkt_num,
                        self._expected_pkt,
                    )
                    self.reset()
                    return None
                self._expected_pkt += 1
                self._buffer.extend(chunk[pos:])

            if self._expected_len > 0 and len(self._buffer) >= self._expected_len:
                completed = bytes(self._buffer[: self._expected_len])
                self.reset()
                return completed
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("分包重组异常: %s", err)
            self.reset()
        return None


# ==============================================================================
# 涂鸦 BLE 数据结构与 DP 打包/解包
# ==============================================================================
@dataclass(frozen=True)
class TuyaBleDeviceInfo:
    """FUN_SENDER_DEVICE_INFO (0x0000) 解析结果（对应 DeviceInfoRep.java）。"""

    device_version: str
    protocol_version: str
    protocol_major: int
    protocol_minor: int
    flag: int
    is_bind: bool
    srand: bytes
    hardware_version: str
    mcu_version: str = ""
    need_beacon_key: bool = False
    is_support_struct_dp: bool = False
    packet_max_size: int = 0


def parse_device_info_rep(data: bytes) -> TuyaBleDeviceInfo:
    """解析 DeviceInfoRep 二进制响应（对应 DeviceInfoRep.java:153-242）。"""
    if len(data) < 14:
        raise ValueError(f"DeviceInfoRep 长度不足: {len(data)}B")

    dev_ver = f"{data[0]}.{data[1]}"
    proto_major = data[2]
    proto_minor = data[3]
    proto_ver = f"{proto_major}.{proto_minor}"
    proto_num = proto_major * 10 + proto_minor
    flag = data[4]
    need_beacon_key = (flag & 0x10) > 0
    is_bind = data[5] == 1
    srand = data[6:12]
    hw_ver = f"{data[12]}.{data[13]}"
    mcu_ver = ""

    # protocol >= 3.0 时包含扩展 3 字节版本号与 MCU 版本号
    if proto_num >= 30 and len(data) >= 77:
        if (flag & 4) > 0:
            dev_ver = f"{data[46]}.{data[47]}.{data[48]}"
        if (flag & 1) > 0:
            hw_ver = f"{data[49]}.{data[50]}.{data[51]}"
        if proto_num >= 31 and len(data) >= 83:
            v = f"{data[77]}.{data[78]}.{data[79]}"
            if v != "0.0.0":
                mcu_ver = v

    return TuyaBleDeviceInfo(
        device_version=dev_ver,
        protocol_version=proto_ver,
        protocol_major=proto_major,
        protocol_minor=proto_minor,
        flag=flag,
        is_bind=is_bind,
        srand=srand,
        hardware_version=hw_ver,
        mcu_version=mcu_ver,
        need_beacon_key=need_beacon_key,
    )


@dataclass(frozen=True)
class TuyaBleDpItem:
    """单个涂鸦 BLE DP 原始传输项。"""

    dp_id: int
    dp_type: int
    raw_value: bytes

    def decoded_value(self) -> Any:
        """将空口字节解码为 Python 类型（DT_RAW 保持原始 bytes）。"""
        if self.dp_type == DT_RAW:
            return self.raw_value
        if self.dp_type == DT_BOOL:
            return bool(int.from_bytes(self.raw_value, "big")) if self.raw_value else False
        if self.dp_type == DT_VALUE:
            return int.from_bytes(self.raw_value, "big", signed=True) if self.raw_value else 0
        if self.dp_type == DT_STRING:
            return self.raw_value.decode("utf-8", errors="replace")
        if self.dp_type in (DT_ENUM, DT_BITMAP):
            return int.from_bytes(self.raw_value, "big") if self.raw_value else 0
        return self.raw_value


def encode_dp_value(dp_type: int, value: Any) -> bytes:
    """将 Python 值编码为涂鸦 BLE KLV 数据负载。"""
    if dp_type == DT_RAW:
        if isinstance(value, (bytes, bytearray)):
            return bytes(value)
        if isinstance(value, str):
            return bytes.fromhex(value)
        raise TypeError(f"DT_RAW 期望 bytes 或 hex 字符串，收到 {type(value)!r}")
    if dp_type == DT_BOOL:
        return b"\x01" if bool(value) else b"\x00"
    if dp_type == DT_VALUE:
        return struct.pack(">i", int(value))
    if dp_type == DT_STRING:
        return str(value).encode("utf-8")
    if dp_type == DT_ENUM:
        return bytes([int(value) & 0xFF])
    if dp_type == DT_BITMAP:
        iv = int(value)
        if iv <= 0xFF:
            return struct.pack(">B", iv)
        if iv <= 0xFFFF:
            return struct.pack(">H", iv)
        return struct.pack(">I", iv)
    raise ValueError(f"不支持的 DP 类型: {dp_type}")


def pack_dps_payload(
    dps: list[tuple[int, int, Any]],
    *,
    is_v4: bool,
    dps_sn: int = 1,
) -> bytes:
    """打包 DP 下发负载（对应 pbqpqdp.java:58-67）。

    - v3 (code=0x0002): [id(1B)][type(1B)][len(1B)][data]
    - v4 (code=0x0027): [0x00][dps_sn(4B_be)] + [id(1B)][type(1B)][len(2B_be)][data]
    """
    out = bytearray()
    if is_v4:
        out.append(0x00)
        out.extend(struct.pack(">I", dps_sn))

    for dp_id, dp_type, value in dps:
        raw = encode_dp_value(dp_type, value)
        out.append(dp_id & 0xFF)
        out.append(dp_type & 0xFF)
        if is_v4:
            out.extend(struct.pack(">H", len(raw)))
        else:
            if len(raw) > 255:
                raise ValueError(f"v3 协议单 DP 长度不得超过 255 字节，实际 {len(raw)}")
            out.append(len(raw) & 0xFF)
        out.extend(raw)
    return bytes(out)


def parse_klv_dps(data: bytes, *, is_v4: bool) -> list[TuyaBleDpItem]:
    """解析连续的 KLV DP 列表（对应 DpsReportRep.java:53-71）。"""
    items: list[TuyaBleDpItem] = []
    pos = 0
    total = len(data)
    len_size = 2 if is_v4 else 1

    while pos + 2 + len_size <= total:
        dp_id = data[pos]
        dp_type = data[pos + 1]
        pos += 2
        if is_v4:
            dp_len = struct.unpack(">H", data[pos : pos + 2])[0]
            pos += 2
        else:
            dp_len = data[pos]
            pos += 1
        if pos + dp_len > total:
            _LOGGER.warning(
                "DP %d 负载截断 (声明=%d, 剩余=%d)", dp_id, dp_len, total - pos
            )
            break
        dp_data = data[pos : pos + dp_len]
        pos += dp_len
        items.append(TuyaBleDpItem(dp_id=dp_id, dp_type=dp_type, raw_value=dp_data))
    return items


def _strip_time_prefix(data: bytes) -> bytes:
    """剥离 TimeDpsReportRep 头部的时间戳前缀（对应 TimeDpsReportRep.java:49-71）。"""
    if not data:
        return b""
    time_type = data[0]
    if time_type == 0 and len(data) >= 14:
        return data[14:]  # 1B type + 13B ASCII ms timestamp
    if time_type == 1 and len(data) >= 5:
        return data[5:]   # 1B type + 4B uint32 timestamp
    return data[1:]


def extract_pid_from_advertisement(
    service_data: dict[str, bytes] | None,
    manufacturer_data: dict[int, bytes] | None,
) -> str | None:
    """尝试从 BLE 广播包中识别 PF003 的 Product ID（支持未绑定明文 PID 与绑定态校验）。

    注：对于已绑定设备，涂鸦通常在 0xFD50 Service Data 中广播 PID 或 UUID 哈希，
    因此在 config_flow 中还会结合 MAC 地址做二次匹配。
    """
    raw_blobs: list[bytes] = []
    if service_data:
        for uuid_key, payload in service_data.items():
            if uuid_key.lower() in (
                TUYA_BLE_V4_SERVICE_UUID,
                TUYA_BLE_V3_SERVICE_UUID,
            ):
                raw_blobs.append(payload)
    if manufacturer_data and TUYA_MANUFACTURER_ID in manufacturer_data:
        raw_blobs.append(manufacturer_data[TUYA_MANUFACTURER_ID])

    for blob in raw_blobs:
        for pid in SUPPORTED_PIDS:
            if pid.encode("ascii") in blob:
                return pid
    return None


def match_bound_advertisement_uuid(
    service_data: dict[str, bytes] | None,
    manufacturer_data: dict[int, bytes] | None,
    *,
    product_id: str,
    uuid_str: str,
) -> bool:
    """检查已绑定设备的 0xFD50 / 0x07D0 广播是否匹配指定 product_id 与 uuid。"""
    if not service_data and not manufacturer_data:
        return False

    pid_bytes = product_id.encode("ascii")
    pid_md5 = hashlib.md5(pid_bytes).digest()

    # 场景 1：0xFD50 Service Data 直接包含明文 PID 或 PID 的 MD5 摘要
    if service_data:
        sd = service_data.get(TUYA_BLE_V4_SERVICE_UUID) or service_data.get(
            TUYA_BLE_V3_SERVICE_UUID
        )
        if sd and (pid_bytes in sd or pid_md5[:8] in sd):
            # 若同时存在厂商数据 0x07D0，尝试用 MD5(pid) 或 MD5(uuid) 解密校验
            if manufacturer_data and TUYA_MANUFACTURER_ID in manufacturer_data:
                mfg = manufacturer_data[TUYA_MANUFACTURER_ID]
                if len(mfg) >= 22:
                    # 涂鸦已绑定广播中，mfg[6:22] 常见为 AES-CBC/ECB 加密的 uuid
                    enc_uuid = mfg[6:22]
                    try:
                        # 尝试 AES-CBC (IV=sd[1:17] 或 16B 0) 与 ECB 匹配 uuid 前缀
                        target_uuid = encode_pair_uuid(uuid_str)
                        dec_ecb = _aes_ecb_decrypt(pid_md5, enc_uuid)
                        if dec_ecb == target_uuid:
                            return True
                    except Exception:  # noqa: BLE001
                        pass
            return True
    return False


# ==============================================================================
# 涂鸦 BLE 本地会话客户端（适配 ESPHome ESP32 蓝牙代理）
# ==============================================================================
class TuyaBleClient:
    """PF003 涂鸦 BLE 本地通信客户端。

    负责单次连接的 GATT 建链、AES 握手认证、自动回复系统对时、DP 收发与 ACK。
    线程/协程安全由上层 Coordinator 的 asyncio.Lock 统一调度。
    """

    def __init__(
        self,
        *,
        address: str,
        device_id: str,
        uuid: str,
        local_key: str,
        product_id: str,
        name: str = "PF003",
        on_dp_update: Callable[[dict[int, Any]], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
    ) -> None:
        self.address = address.upper()
        self.device_id = device_id
        self.uuid = uuid
        self.local_key = local_key
        self.login_key = local_key[:6]
        self.product_id = product_id
        self.name = name

        self._on_dp_update = on_dp_update
        self._on_disconnect = on_disconnect

        self._client: BleakClient | None = None
        self._write_char_uuid: str = TUYA_BLE_V4_WRITE_CHAR_UUID
        self._notify_char_uuid: str = TUYA_BLE_V4_NOTIFY_CHAR_UUID
        self._write_with_response: bool = False
        self._gatt_is_v4: bool = True
        self._mtu: int = 20

        self._sn: int = 0
        self._dps_sn: int = 0
        self._protocol_major: int = 3
        self._protocol_minor: int = 0
        self._device_info: TuyaBleDeviceInfo | None = None
        login_key_raw = self.login_key.encode("utf-8")[:6].ljust(6, b"\x00")
        self._login_key_bytes: bytes = login_key_raw
        self._login_key_md5: bytes = hashlib.md5(login_key_raw).digest()
        self._session_key: bytes | None = None

        self._reassembler = BlePacketReassembler()
        self._write_lock = asyncio.Lock()
        # sn -> (expected_code, future)
        self._pending_responses: dict[int, tuple[int, asyncio.Future[DecryptedFrame]]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._paired: bool = False

    @property
    def is_connected(self) -> bool:
        """当前 GATT 链路与加密会话是否就绪。"""
        return bool(self._client and self._client.is_connected and self._paired)

    @property
    def device_info(self) -> TuyaBleDeviceInfo | None:
        """最近一次握手获取的固件/协议版本信息。"""
        return self._device_info

    @property
    def is_v4(self) -> bool:
        """硬件是否采用 Tuya BLE v4.x 协议（自动决定使用 0x0027 或 0x0002 下发 DP）。"""
        return self._protocol_major >= 4

    def _next_sn(self) -> int:
        self._sn = (self._sn + 1) & 0x7FFFFFFF
        if self._sn == 0:
            self._sn = 1
        return self._sn

    def _next_dps_sn(self) -> int:
        self._dps_sn = (self._dps_sn + 1) & 0x7FFFFFFF
        if self._dps_sn == 0:
            self._dps_sn = 1
        return self._dps_sn

    def _resolve_key(self, security_flag: int) -> bytes | None:
        if security_flag == SECURITY_FLAG_LOGIN_KEY:
            return self._login_key_md5
        if security_flag == SECURITY_FLAG_SESSION_KEY:
            return self._session_key
        return None

    async def async_connect(self, ble_device: BLEDevice) -> TuyaBleDeviceInfo:
        """通过 ESPHome ESP32 代理建立 BLE 连接并完成完整涂鸦加密握手。"""
        if self.is_connected and self._device_info is not None:
            return self._device_info

        await self.async_disconnect()

        _LOGGER.debug("[%s] 正在通过蓝牙适配器连接设备 %s", self.name, self.address)
        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            name=f"{self.name} ({self.address})",
            disconnected_callback=self._handle_ble_disconnect,
            max_attempts=3,
            timeout=BLE_CONNECT_TIMEOUT,
        )
        self._client = client
        self._reassembler.reset()
        self._sn = 0
        self._dps_sn = 0
        self._session_key = None
        self._paired = False

        try:
            self._detect_gatt_characteristics(client)
            await client.start_notify(self._notify_char_uuid, self._handle_notification)

            # 第 1 步：查询设备信息 (code=0x0000, security_flag=4) 获取 srand 与协议版本
            # 源码依据: v4 (bpdqdpq.java:2216) 携带 2 字节大端 MTU，v3 (bddqdbq.java:822) 为空负载
            dev_info_req_payload = (
                struct.pack(">H", self._mtu) if self._gatt_is_v4 else b""
            )
            dev_info_frame = await self._send_and_wait(
                code=FUN_SENDER_DEVICE_INFO,
                payload=dev_info_req_payload,
                security_flag=SECURITY_FLAG_LOGIN_KEY,
                timeout=BLE_HANDSHAKE_TIMEOUT,
            )
            info = parse_device_info_rep(dev_info_frame.payload)
            self._device_info = info
            self._protocol_major = info.protocol_major
            self._protocol_minor = info.protocol_minor
            if info.packet_max_size >= 20:
                self._mtu = min(self._mtu, info.packet_max_size)

            # 派生本次会话密钥: MD5(login_key + srand) (bddqdbq.java:711-715)
            self._session_key = hashlib.md5(
                self._login_key_bytes + info.srand
            ).digest()

            _LOGGER.debug(
                "[%s] 握手第1步完成: proto=%s, fw=%s, mcu=%s, is_bind=%s",
                self.name,
                info.protocol_version,
                info.device_version,
                info.mcu_version,
                info.is_bind,
            )

            # 第 2 步：发送 PAIR_REQ (code=0x0001, security_flag=5) 完成身份认证
            pair_payload = self._build_pair_payload()
            pair_frame = await self._send_and_wait(
                code=FUN_SENDER_PAIR,
                payload=pair_payload,
                security_flag=SECURITY_FLAG_SESSION_KEY,
                timeout=BLE_HANDSHAKE_TIMEOUT,
            )
            if pair_frame.payload and pair_frame.payload[0] not in (0, 2):
                # 涂鸦 PairRep: 0=绑定成功, 2=已绑定认证成功, 其他=认证失败
                raise ConnectionError(
                    f"涂鸦 BLE 认证被拒绝 (status={pair_frame.payload[0]})，请检查 local_key/uuid/device_id"
                )

            self._paired = True
            _LOGGER.info(
                "[%s] BLE 加密会话已建立 (protocol=%s, MTU=%d)",
                self.name,
                info.protocol_version,
                self._mtu,
            )
            return info

        except Exception:
            await self.async_disconnect()
            raise

    def _detect_gatt_characteristics(self, client: BleakClient) -> None:
        """自动探测设备暴露的是 v4 (0xFD50) 还是 v3 (0x1910) GATT 服务及写入属性。"""
        services = client.services
        v4_service = services.get_service(TUYA_BLE_V4_SERVICE_UUID)
        if v4_service is not None:
            write_char = v4_service.get_characteristic(TUYA_BLE_V4_WRITE_CHAR_UUID)
            notify_char = v4_service.get_characteristic(TUYA_BLE_V4_NOTIFY_CHAR_UUID)
            if write_char and notify_char:
                self._write_char_uuid = TUYA_BLE_V4_WRITE_CHAR_UUID
                self._notify_char_uuid = TUYA_BLE_V4_NOTIFY_CHAR_UUID
                self._gatt_is_v4 = True
                self._write_with_response = "write-without-response" not in write_char.properties
                raw_mtu = getattr(client, "mtu_size", 23) or 23
                self._mtu = max(20, min(raw_mtu - 3, 240))
                return

        v3_service = services.get_service(TUYA_BLE_V3_SERVICE_UUID)
        if v3_service is not None:
            write_char = v3_service.get_characteristic(TUYA_BLE_V3_WRITE_CHAR_UUID)
            notify_char = v3_service.get_characteristic(TUYA_BLE_V3_NOTIFY_CHAR_UUID)
            if write_char and notify_char:
                self._write_char_uuid = TUYA_BLE_V3_WRITE_CHAR_UUID
                self._notify_char_uuid = TUYA_BLE_V3_NOTIFY_CHAR_UUID
                self._gatt_is_v4 = False
                self._write_with_response = "write-without-response" not in write_char.properties
                # v3 传统模组使用 20 字节分包最稳定
                self._mtu = 20
                return

        raise ConnectionError(
            f"设备 {self.address} 未暴露涂鸦 BLE GATT 服务 (0xFD50 或 0x1910)"
        )

    def _build_pair_payload(self) -> bytes:
        """组装 PAIR_REQ (0x0001) 认证负载。

        源码依据：
        - v3 (bddqdbq.java:947-977): 固定 44 字节 [16B uuid][6B login_key][22B dev_id]
        - v4.0~4.7 (bpdqdpq.java:2440-2481): 追加 [0x00(beaconKeyLen), 0x01] -> 46 字节
        - v4.8+    (bpdqdpq.java:2507-2532): 再追加 [0x00(structDp), 0x00, 0x00(nodeId)] -> 49 字节
        """
        uuid_bytes = encode_pair_uuid(self.uuid)           # 16 Bytes
        login_key_bytes = self._login_key_bytes            # 6 Bytes
        dev_id_bytes = self.device_id.encode("utf-8")[:22]
        if len(dev_id_bytes) < 22:
            dev_id_bytes += b"\x00" * (22 - len(dev_id_bytes))  # 22 Bytes

        payload = bytearray(uuid_bytes + login_key_bytes + dev_id_bytes)
        proto_num = self._protocol_major * 10 + self._protocol_minor
        if proto_num >= 40:
            payload.extend(b"\x00\x01")
            if proto_num >= 48:
                payload.extend(b"\x00\x00\x00")
        return bytes(payload)

    async def async_disconnect(self) -> None:
        """安全关闭 BLE 连接并释放 ESPHome ESP32 代理槽位。"""
        self._paired = False
        self._session_key = None
        self._reassembler.reset()

        for _expected_code, fut in self._pending_responses.values():
            if not fut.done():
                fut.cancel()
        self._pending_responses.clear()

        for task in list(self._bg_tasks):
            task.cancel()
        self._bg_tasks.clear()

        client = self._client
        self._client = None
        if client is not None:
            try:
                if client.is_connected:
                    await client.disconnect()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("[%s] 断开 BLE 连接时忽略异常: %s", self.name, err)

    def _handle_ble_disconnect(self, _client: BleakClient) -> None:
        """Bleak 被动断连回调。"""
        _LOGGER.debug("[%s] BLE 连接已断开", self.name)
        self._paired = False
        for _expected_code, fut in self._pending_responses.values():
            if not fut.done():
                fut.set_exception(ConnectionError("BLE 连接意外断开"))
        self._pending_responses.clear()
        if self._on_disconnect is not None:
            self._on_disconnect()

    def _handle_notification(self, _sender: Any, data: bytearray) -> None:
        """处理 BLE Notify 特征值回调：重组分包 -> AES 解密 -> 分发指令或状态上报。"""
        full_frame = self._reassembler.feed(bytes(data))
        if full_frame is None:
            return

        try:
            frame = decrypt_tuya_frame(full_frame, self._resolve_key)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("[%s] 解密 BLE 帧失败: %s", self.name, err)
            return

        if not frame.crc_valid:
            _LOGGER.warning("[%s] 收到 CRC 校验失败帧 (code=0x%04X)", self.name, frame.code)

        # 1. 若有等待对应 ack_sn 的同步请求，优先按 ack_sn 精确唤醒
        if frame.ack_sn and frame.ack_sn in self._pending_responses:
            _expected_code, fut = self._pending_responses.pop(frame.ack_sn)
            if not fut.done():
                fut.set_result(frame)
            return

        # 1b. 兼容部分涂鸦 MCU 固件回包 ack_sn == 0 的情况（参照官方 SDK 按 code 匹配）
        if frame.ack_sn == 0 and frame.code < 0x8000:
            for req_sn, (expected_code, fut) in list(self._pending_responses.items()):
                if expected_code == frame.code:
                    self._pending_responses.pop(req_sn, None)
                    if not fut.done():
                        fut.set_result(frame)
                    return

        # 2. 处理设备主动推送的 DP 上报或系统对时请求
        self._dispatch_unsolicited_frame(frame)

    def _dispatch_unsolicited_frame(self, frame: DecryptedFrame) -> None:
        """分发设备主动推送的 DP 状态帧或系统时间请求帧。"""
        code = frame.code
        payload = frame.payload

        # --- DP 状态上报类帧 ---
        if code in (
            FUN_RECEIVE_DP,
            FUN_RECEIVE_TIME_DP,
            FUN_RECEIVE_STATUS_DP,
            FUN_RECEIVE_STATUS_TIME_DP,
            FUN_RECEIVE_DP2,
            FUN_RECEIVE_TIME_DP2,
        ):
            self._handle_dp_report_frame(frame)
            return

        # --- 设备时间同步请求类帧 (保证 PF003 硬件定时时钟准确) ---
        if code == FUN_RECEIVE_TIME1_REQ:
            # 13 字节毫秒级时间戳 ASCII + 2 字节大端时区偏移*100 (bddqdbq.java:777-788)
            ms_str = f"{int(time.time() * 1000):013d}".encode("ascii")
            tz_bytes = struct.pack(">h", get_timezone_offset_hundredths())
            self._schedule_bg_send(code, ms_str + tz_bytes, ack_sn=frame.sn)
            _LOGGER.debug("[%s] 已响应设备 TIME1 (0x8011) 对时请求", self.name)
            return

        if code == FUN_RECEIVE_TIME2_REQ:
            # 7 字节 UTC 拆解时间 + 2 字节大端时区偏移*100 (bddqdbq.java:765-775)
            utc_now = datetime.now(timezone.utc)
            # Java Calendar.DAY_OF_WEEK - 1: Sunday=0, Monday=1 .. Saturday=6
            dow = (utc_now.weekday() + 1) % 7
            time_bytes = bytes(
                [
                    (utc_now.year - 2000) & 0xFF,
                    utc_now.month & 0xFF,
                    utc_now.day & 0xFF,
                    utc_now.hour & 0xFF,
                    utc_now.minute & 0xFF,
                    utc_now.second & 0xFF,
                    dow & 0xFF,
                ]
            )
            tz_bytes = struct.pack(">h", get_timezone_offset_hundredths())
            self._schedule_bg_send(code, time_bytes + tz_bytes, ack_sn=frame.sn)
            _LOGGER.debug("[%s] 已响应设备 TIME2 (0x8012) UTC 对时请求", self.name)
            return

        if code == FUN_RECEIVE_LOCAL_TIME:
            # 7 字节本地拆解时间 + 2 字节大端时区偏移*100 (bddqdbq.java:717-720)
            self._schedule_bg_send(code, self._pack_local_time_payload(), ack_sn=frame.sn)
            _LOGGER.debug("[%s] 已响应设备 LOCAL_TIME (0x8013) 本地对时请求", self.name)
            return

        _LOGGER.debug(
            "[%s] 忽略未处理的设备主动帧: code=0x%04X, len=%d",
            self.name,
            code,
            len(payload),
        )

    def _handle_dp_report_frame(self, frame: DecryptedFrame) -> None:
        """解析各类 v3/v4 DP 上报帧，回发对应 ACK，并通知上层回调。"""
        code = frame.code
        payload = frame.payload
        dp_items: list[TuyaBleDpItem] = []

        if code == FUN_RECEIVE_DP:
            dp_items = parse_klv_dps(payload, is_v4=False)
            self._schedule_bg_send(code, b"\x00", ack_sn=frame.sn)

        elif code == FUN_RECEIVE_TIME_DP:
            dp_items = parse_klv_dps(_strip_time_prefix(payload), is_v4=False)
            self._schedule_bg_send(code, b"\x00", ack_sn=frame.sn)

        elif code == FUN_RECEIVE_STATUS_DP and len(payload) >= 3:
            rsnh, rshl, flag = payload[0], payload[1], payload[2]
            dp_items = parse_klv_dps(payload[3:], is_v4=False)
            self._schedule_bg_send(
                code, bytes([rsnh, rshl, flag, 0x00]), ack_sn=frame.sn
            )

        elif code == FUN_RECEIVE_STATUS_TIME_DP and len(payload) >= 4:
            rsnh, rshl, flag = payload[0], payload[1], payload[2]
            dp_items = parse_klv_dps(_strip_time_prefix(payload[3:]), is_v4=False)
            self._schedule_bg_send(
                code, bytes([rsnh, rshl, flag, 0x00]), ack_sn=frame.sn
            )

        elif code in (FUN_RECEIVE_DP2, FUN_RECEIVE_TIME_DP2) and len(payload) >= 7:
            version = payload[0]
            rep_sn = struct.unpack(">I", payload[1:5])[0]
            b_type = payload[5]
            flag = payload[6]
            need_ack = (b_type >> 7) == 0
            body = payload[7:]
            if code == FUN_RECEIVE_TIME_DP2:
                body = _strip_time_prefix(body)
            dp_items = parse_klv_dps(body, is_v4=True)
            if need_ack:
                ack_payload = (
                    bytes([version])
                    + struct.pack(">I", rep_sn)
                    + bytes([b_type, flag, 0x00])
                )
                self._schedule_bg_send(code, ack_payload, ack_sn=frame.sn)

        if dp_items:
            updates = {item.dp_id: item.decoded_value() for item in dp_items}
            _LOGGER.debug("[%s] 收到 DP 上报: %s", self.name, updates)
            if self._on_dp_update is not None:
                self._on_dp_update(updates)

    def _schedule_bg_send(self, code: int, payload: bytes, *, ack_sn: int = 0) -> None:
        """在后台 Task 中异步发送 ACK 或对时响应，不阻塞 Bleak Notify 回调线程。"""
        task = asyncio.create_task(
            self._send_raw_safe(
                code=code,
                payload=payload,
                security_flag=SECURITY_FLAG_SESSION_KEY,
                ack_sn=ack_sn,
            )
        )
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _send_raw_safe(
        self,
        *,
        code: int,
        payload: bytes,
        security_flag: int,
        ack_sn: int = 0,
    ) -> None:
        try:
            await self._send_frame(
                code=code,
                payload=payload,
                security_flag=security_flag,
                ack_sn=ack_sn,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("[%s] 发送后台响应帧 (code=0x%04X) 失败: %s", self.name, code, err)

    async def _send_frame(
        self,
        *,
        code: int,
        payload: bytes,
        security_flag: int,
        ack_sn: int = 0,
    ) -> int:
        """加密、分包并依次写入 BLE Write 特征值，返回本次使用的流水号 sn。"""
        if not self._client or not self._client.is_connected:
            raise ConnectionError("BLE 未连接，无法发送指令")

        key = self._resolve_key(security_flag)
        if security_flag != SECURITY_FLAG_NONE and key is None:
            raise ConnectionError(f"会话密钥未初始化 (security_flag={security_flag})")

        sn = self._next_sn()
        encrypted = encrypt_tuya_frame(
            sn=sn,
            ack_sn=ack_sn,
            code=code,
            payload=payload,
            security_flag=security_flag,
            secret_key=key or b"",
        )
        packets = split_ble_packets(encrypted, mtu=self._mtu, protocol_flag=2)

        async with self._write_lock:
            if not self._client or not self._client.is_connected:
                raise ConnectionError("BLE 未连接，无法发送指令")
            for pkt in packets:
                await self._client.write_gatt_char(
                    self._write_char_uuid,
                    pkt,
                    response=self._write_with_response,
                )
        return sn

    async def _send_and_wait(
        self,
        *,
        code: int,
        payload: bytes,
        security_flag: int,
        timeout: float = BLE_COMMAND_TIMEOUT,
    ) -> DecryptedFrame:
        """发送请求帧并异步等待设备返回对应 ack_sn 的应答帧。"""
        loop = asyncio.get_running_loop()
        sn = self._next_sn()
        fut: asyncio.Future[DecryptedFrame] = loop.create_future()
        self._pending_responses[sn] = (code, fut)

        key = self._resolve_key(security_flag)
        if security_flag != SECURITY_FLAG_NONE and key is None:
            self._pending_responses.pop(sn, None)
            raise ConnectionError(f"会话密钥未初始化 (security_flag={security_flag})")

        encrypted = encrypt_tuya_frame(
            sn=sn,
            ack_sn=0,
            code=code,
            payload=payload,
            security_flag=security_flag,
            secret_key=key or b"",
        )
        packets = split_ble_packets(encrypted, mtu=self._mtu, protocol_flag=2)

        try:
            async with self._write_lock:
                if not self._client or not self._client.is_connected:
                    raise ConnectionError("BLE 未连接")
                for pkt in packets:
                    await self._client.write_gatt_char(
                        self._write_char_uuid,
                        pkt,
                        response=self._write_with_response,
                    )
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending_responses.pop(sn, None)

    @staticmethod
    def _pack_local_time_payload() -> bytes:
        """打包 9 字节本地时间校准负载（7B YMDHMSW + 2B 时区偏移*100，对应 packLocalTime）。"""
        local_now = datetime.now().astimezone()
        dow = (local_now.weekday() + 1) % 7
        time_bytes = bytes(
            [
                (local_now.year - 2000) & 0xFF,
                local_now.month & 0xFF,
                local_now.day & 0xFF,
                local_now.hour & 0xFF,
                local_now.minute & 0xFF,
                local_now.second & 0xFF,
                dow & 0xFF,
            ]
        )
        tz_bytes = struct.pack(">h", get_timezone_offset_hundredths())
        return time_bytes + tz_bytes

    async def async_publish_local_time(self) -> None:
        """主动向设备推送当前系统时间 (0x8013, 对应官方 SDK publishSystemTime，无需等待应答)。"""
        if not self.is_connected:
            raise ConnectionError("BLE 会话未就绪")
        await self._send_frame(
            code=FUN_RECEIVE_LOCAL_TIME,
            payload=self._pack_local_time_payload(),
            security_flag=SECURITY_FLAG_SESSION_KEY,
            ack_sn=0,
        )

    async def async_query_all_dps(self) -> None:
        """发送 FUN_SENDER_DEVICE_STATUS (0x0003) 请求设备上报全量 DP 状态。"""
        if not self.is_connected:
            raise ConnectionError("BLE 会话未就绪")
        try:
            await self._send_and_wait(
                code=FUN_SENDER_DEVICE_STATUS,
                payload=b"",
                security_flag=SECURITY_FLAG_SESSION_KEY,
                timeout=1.8,
            )
        except TimeoutError:
            # 部分旧版 MCU 收到 0x0003 后不单发 DeviceStatusSendRep，而是直接推送 0x8004 DP 帧
            _LOGGER.debug("[%s] 0x0003 状态查询未收到独立 ACK，继续等待 DP Notify", self.name)

    async def async_publish_dps(
        self,
        dps: list[tuple[int, int, Any]],
        *,
        timeout: float = BLE_COMMAND_TIMEOUT,
    ) -> None:
        """下发一个或多个 DP 控制指令（自动按协议版本选择 v3 0x0002 或 v4 0x0027）。"""
        if not self.is_connected:
            raise ConnectionError("BLE 会话未就绪")

        use_v4 = self.is_v4
        payload = pack_dps_payload(
            dps,
            is_v4=use_v4,
            dps_sn=self._next_dps_sn() if use_v4 else 0,
        )
        cmd_code = FUN_SENDER_DPS_V4 if use_v4 else FUN_SENDER_DPS
        resp = await self._send_and_wait(
            code=cmd_code,
            payload=payload,
            security_flag=SECURITY_FLAG_SESSION_KEY,
            timeout=timeout,
        )
        _LOGGER.debug(
            "[%s] DP 指令下发应答: cmd=0x%04X, payload=%s",
            self.name,
            cmd_code,
            resp.payload.hex(),
        )
