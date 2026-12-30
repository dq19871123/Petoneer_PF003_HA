"""Petoneer BLE 集成常量定义模块。

所有常量均依据 Petoneer PF003 (双餐智能宠物喂食器) 涂鸦 BLE 通信协议规范核验整理。
"""

from __future__ import annotations

from typing import Final

# ==============================================================================
# 集成基本信息与支持的设备产品 ID (PID)
# ==============================================================================
DOMAIN: Final = "petoneer_ble"
MANUFACTURER: Final = "Petoneer"
MODEL_PF003: Final = "Petoneer Two-Meal Feeder PF003"

# 湃妮内部设备分类号 (BaseConfig.DOUBLE_MEAL_PET_FEEDER_DEVICE = 17)
PETONEER_CATEGORY_PF003: Final = 17

# PF003 双批次/模组官方涂鸦 Product ID 白名单
SUPPORTED_PIDS: Final[frozenset[str]] = frozenset({"di4at0w2", "ceweigja"})
DEFAULT_PID: Final = "di4at0w2"

# ==============================================================================
# 涂鸦 BLE GATT 服务与特征值 UUID (兼容 v4 主流规范与 v2/v3 旧模组)
# 源码依据: com/thingclips/sdk/bluetooth/dpqpbdp.java & pppbbbb.java
# ==============================================================================
# Tuya BLE v4 GATT (0xFD50)
TUYA_BLE_V4_SERVICE_UUID: Final = "0000fd50-0000-1000-8000-00805f9b34fb"
TUYA_BLE_V4_WRITE_CHAR_UUID: Final = "00000001-0000-1001-8001-00805f9b07d0"
TUYA_BLE_V4_NOTIFY_CHAR_UUID: Final = "00000002-0000-1001-8001-00805f9b07d0"
TUYA_BLE_V4_READ_CHAR_UUID: Final = "00000003-0000-1001-8001-00805f9b07d0"

# Tuya BLE v2 / v3 兼容 GATT (0x1910)
TUYA_BLE_V3_SERVICE_UUID: Final = "00001910-0000-1000-8000-00805f9b34fb"
TUYA_BLE_V3_WRITE_CHAR_UUID: Final = "00002b11-0000-1000-8000-00805f9b34fb"
TUYA_BLE_V3_NOTIFY_CHAR_UUID: Final = "00002b10-0000-1000-8000-00805f9b34fb"

# 涂鸦蓝牙 SIG 厂商 ID (0x07D0 = 2000)
TUYA_MANUFACTURER_ID: Final = 0x07D0

# ==============================================================================
# PF003 涂鸦 Data Point (DP) 定义
# 源码依据: BaseConfig.java & DoubleMealFeederDeviceInfoActivity.java
# ==============================================================================
DP_QUICK_OPEN: Final = 2        # DT_BOOL  (W ): False=开左餐盒, True=开右餐盒
DP_FACTORY_RESET: Final = 9     # DT_BOOL  (W ): True=硬件恢复出厂设置
DP_BATTERY: Final = 11          # DT_VALUE (RO): 电池电量百分比 0~100
DP_MEAL_SCHEDULE: Final = 101   # DT_RAW   (RW): 6 Bytes 双餐单次定时计划
DP_COUNTDOWN: Final = 102       # DT_RAW   (RO): 4 Bytes 双餐剩余倒计时(分钟)
DP_FEED_HISTORY: Final = 103    # DT_RAW   (RW): 5*N Bytes 历史记录 / 5B全0刷新请求
DP_BUZZER_SWITCH: Final = 104   # DT_BOOL  (RW): 开盖提示音开关 (True=开启, False=静音)
DP_MANUAL_BUTTON: Final = 105   # DT_BOOL  (RW): 机身物理按键使能 (True=允许, False=童锁禁用; FW>=2.0)

# Tuya BLE 空口数据类型枚举 (BLEJniLib.java)
DT_RAW: Final = 0
DT_BOOL: Final = 1
DT_VALUE: Final = 2
DT_STRING: Final = 3
DT_ENUM: Final = 4
DT_BITMAP: Final = 5

# ==============================================================================
# ConfigEntry 与 OptionsFlow 配置键名
# ==============================================================================
CONF_DEVICE_ID: Final = "device_id"
CONF_UUID: Final = "uuid"
CONF_LOCAL_KEY: Final = "local_key"
CONF_PRODUCT_ID: Final = "product_id"
CONF_MAC: Final = "mac"
CONF_DEVICE_NAME: Final = "device_name"

# 涂鸦云端登录配置键名 (仅配置流使用，日常控制纯本地)
CONF_ENDPOINT: Final = "endpoint"
CONF_ACCESS_ID: Final = "access_id"
CONF_ACCESS_SECRET: Final = "access_secret"
CONF_USERNAME: Final = "username"
CONF_PASSWORD: Final = "password"
CONF_COUNTRY_CODE: Final = "country_code"
CONF_APP_SCHEMA: Final = "app_schema"
CONF_USER_UID: Final = "user_uid"

# Options 可调参数键名与默认值
CONF_IDLE_DISCONNECT_SECONDS: Final = "idle_disconnect_seconds"
CONF_POLL_INTERVAL_MINUTES: Final = "poll_interval_minutes"
CONF_AUTO_ENABLE_ON_TIME_CHANGE: Final = "auto_enable_on_time_change"

# 默认值：空闲保活 60 秒完整覆盖单轮自动化校验+接力写入，兼顾并发连接槽位释放与 4×AA 电池续航
DEFAULT_IDLE_DISCONNECT_SECONDS: Final = 60
DEFAULT_POLL_INTERVAL_MINUTES: Final = 60
DEFAULT_AUTO_ENABLE_ON_TIME_CHANGE: Final = True

# 蓝牙连接与指令超时配置（秒）
BLE_CONNECT_TIMEOUT: Final = 20.0
BLE_COMMAND_TIMEOUT: Final = 10.0
BLE_HANDSHAKE_TIMEOUT: Final = 12.0

# ==============================================================================
# 涂鸦云端数据中心 Endpoint 映射
# ==============================================================================
TUYA_CLOUD_ENDPOINTS: Final[dict[str, str]] = {
    "https://openapi.tuyacn.com": "中国数据中心 (China - openapi.tuyacn.com)",
    "https://openapi.tuyaus.com": "美西数据中心 (Western America - openapi.tuyaus.com)",
    "https://openapi-ueaz.tuyaus.com": "美东数据中心 (Eastern America - openapi-ueaz.tuyaus.com)",
    "https://openapi.tuyaeu.com": "中欧数据中心 (Central Europe - openapi.tuyaeu.com)",
    "https://openapi-weaz.tuyaeu.com": "西欧数据中心 (Western Europe - openapi-weaz.tuyaeu.com)",
    "https://openapi.tuyain.com": "印度数据中心 (India - openapi.tuyain.com)",
}

TUYA_APP_SCHEMAS: Final[dict[str, str]] = {
    "smartlife": "智能生活 (Smart Life)",
    "tuyaSmart": "涂鸦智能 (Tuya Smart)",
    "petoneer": "湃妮 (Petoneer)",
}

# ==============================================================================
# 自定义服务名称
# ==============================================================================
SERVICE_SET_DUAL_SCHEDULE: Final = "set_dual_schedule"
SERVICE_SYNC_NOW: Final = "sync_now"
