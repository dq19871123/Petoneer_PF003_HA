<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/petoneer_ble/brand/dark_logo@2x.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/petoneer_ble/brand/logo@2x.png">
    <img alt="Petoneer PF003 BLE" src="custom_components/petoneer_ble/brand/logo@2x.png" width="460">
  </picture>
</p>

# Petoneer PF003 BLE for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/dq19871123/Petoneer_PF003_HA)
[![GitHub Release](https://img.shields.io/github/v/release/dq19871123/Petoneer_PF003_HA?include_prereleases&label=version)](https://github.com/dq19871123/Petoneer_PF003_HA/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.4%2B-blue.svg)](https://www.home-assistant.io/)
[![IoT Class](https://img.shields.io/badge/IoT%20Class-Local%20Push-brightgreen.svg)](https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/dq19871123/Petoneer_PF003_HA/blob/main/LICENSE)

专为 **派旺 Petoneer PF003（湃妮双餐智能宠物喂食器 / Two-Meal Smart Pet Feeder）** 开发的 Home Assistant 独立自定义集成（Domain: `petoneer_ble`）。

内置完整的涂鸦 BLE v3 / v4 本地加密协议栈与 PF003 字节级编解码器，**无需依赖 `ha_tuya_ble` 或任何第三方自定义组件**。首次配置支持从涂鸦云端一键拉取设备密钥，保存后日常开盖、定时与状态同步 **100% 纯本地蓝牙运行**（断外网完全可用）。

---

## 核心特性

- **100% 纯本地蓝牙控制**：支持 **ESPHome ESP32 蓝牙代理 (`Bluetooth Proxy`)** 及本地 Linux BlueZ USB 蓝牙适配器。
- **全流程图形化向导**：提供 **涂鸦云账号登录**、**涂鸦开发者密钥免密提取**、**纯离线手动录入** 3 种接入方式，且绝不在本地保存云端账号密码。
- **完整覆盖 PF003 全部功能点**：
  - 左 / 右餐盒独立立即开盖（`DP 2`）；
  - 左 / 右餐盒独立单次定时时刻与开关（`DP 101` 6 字节原子合并写入硬件 Flash，断网/关机仍准点弹开）；
  - 左 / 右餐盒剩余倒计时及 `counting` / `executed` / `idle` 状态机推演（`DP 102`）；
  - 开盖历史日志完整解析（区分实体按键 / 远程指令 / 定时触发，小端序时间戳解析，`DP 103`）；
  - 电池剩余电量百分比（`DP 11`）；
  - 开盖蜂鸣器提示音开关（暴露原厂 App 隐藏项 `DP 104`）；
  - 机身物理按键使能 / 防宠物误触童锁（`DP 105`，固件 `>= 2.0`）；
  - 蓝牙握手后自动响应并校准喂食器内部 RTC 时钟（`0x8011` / `0x8012` / `0x8013`）。
- **低功耗与 ESP32 代理专门优化**：动态选择信号最优的 ESPHome 代理节点，操作完成后空闲默认 **45 秒**自动断开 BLE，释放 ESP32 有限的并发连接槽位并保护 4 节 AA 电池续航。
- **零冲突共存 & 隐私脱敏诊断**：仅精确认领 PF003 官方双批次 PID（`di4at0w2` / `ceweigja`），可与 `ha_tuya_ble` 同机和平共存；支持一键导出已自动脱敏的 HA 诊断报告。

---

## 硬件与环境要求

| 项目 | 支持范围与要求 |
| :--- | :--- |
| **适用设备型号** | Petoneer PF003（湃妮双餐喂食器），涂鸦 Product ID: `di4at0w2`、`ceweigja` |
| **Home Assistant 版本** | `2024.4.0` 及以上（零额外 C 扩展编译，直接复用 HA 内置 `cryptography`） |
| **蓝牙适配器** | **推荐**：ESPHome ESP32 / ESP32-C3 Bluetooth Proxy（需开启 `active: true`）<br/>**亦支持**：主机原生蓝牙 / VirtualBox & PVE USB 直通蓝牙适配器 (`hci0`) |

### ESPHome ESP32 蓝牙代理配置检查
若使用 ESP32 作为蓝牙代理，请确保节点 YAML 配置中已开启**主动连接 (`active: true`)**：

```yaml
esp32_ble_tracker:
  scan_parameters:
    active: true

bluetooth_proxy:
  active: true
```

---

## 安装指南

### 方式一：通过 HACS 安装（推荐）

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dq19871123&repository=Petoneer_PF003_HA&category=integration)

或者手动在 HACS 中添加：
1. 打开 Home Assistant 中的 **HACS** → 点击右上角菜单 `⋮` → 选择 **自定义存储库 (Custom repositories)**。
2. 存储库地址填入：`https://github.com/dq19871123/Petoneer_PF003_HA`，类别选择 **集成 (Integration)**，点击添加。
3. 在 HACS 列表中找到 **Petoneer PF003 BLE** 并点击下载。
4. **重启 Home Assistant**。

### 方式二：手动安装

1. 从 [Releases](https://github.com/dq19871123/Petoneer_PF003_HA/releases) 或仓库源码下载 `custom_components/petoneer_ble` 文件夹，完整复制到 Home Assistant 配置目录下的 `config/custom_components/petoneer_ble`。
2. **重启 Home Assistant**。

---

## 设备配对与接入配置

> **连接前必读**：PF003 作为低功耗蓝牙从机，**同一时刻仅允许 1 个蓝牙主控连接**。在 Home Assistant 中连接与调试前，请**彻底关闭/划掉手机上的 Smart Life / 涂鸦智能 / Petoneer App 后台**，否则手机持续占用蓝牙连接会导致 ESPHome 代理无法连入。

### 第一步：准备设备密钥（首次一次性操作）

<details>
<summary><b>展开查看：如何通过 Smart Life + 涂鸦 IoT 平台免费获取密钥（支持中国区 / 美区账号）</b></summary>

1. **手机绑定设备**：使用 **智能生活 (Smart Life)** 或 **涂鸦智能 (Tuya Smart)** App 添加 PF003（注：派旺官方 Petoneer App 属于独立 OEM 账号池，无法关联个人涂鸦开发者项目）。
2. **创建涂鸦云项目**：
   - 登录 [涂鸦 IoT 开发平台 (iot.tuya.com)](https://iot.tuya.com/) → **云开发 → 项目管理 → 创建云项目**；
   - 行业选 **智能家居 (Smart Home)**，**数据中心**选择与手机 App 注册地区一致的节点（中国账号选中国数据中心；美区账号建议同时勾选美西和美东）；
   - API 授权勾选开通 **`IoT Core`** 与 **`Authorization Token Management`**。
3. **扫码关联手机账号**：
   - 进入项目 → **设备 → 关联涂鸦 App 账号 → 添加 App 账号**；
   - 使用手机 Smart Life App「我的 → 右上角扫一扫」扫码确认授权；
   - 关联后可在该页看到账号 **UID**，切到「全部设备」即可看到 PF003 的 **设备 ID (Device ID)**，在项目「概览」页可复制 **Access ID** 与 **Access Secret**。

</details>

### 第二步：在 Home Assistant 中添加集成

1. 进入 **设置 → 设备与服务 → 添加集成**，搜索并选择 **Petoneer PF003 BLE**。
2. 根据你的凭证获取方式三选一：
   - **涂鸦开发者密钥 + Device ID / UID（免 App 密码，最稳推荐）**：输入数据中心、`Access ID`、`Access Secret` 以及任一 `Device ID` 或 `UID`，自动拉取密钥并识别 PF003。
   - **涂鸦账号登录**：输入数据中心、`Access ID`、`Access Secret` 及手机 App 账号密码，自动拉取全量设备。
   - **纯离线手动录入**：不连接任何外网，直接从 ESPHome 实时扫描列表中挑选设备蓝牙 MAC，并手动填入 `Device ID`、`UUID` 与 `Local Key`。
3. 在设备确认列表页选中你的 PF003（若已被 ESPHome 扫描到，右侧会实时显示信号强度 `RSSI` 与代理节点名称），提交即完成接入。

---

## 实体与服务说明

### 1. 实体清单（共 13 个原生实体）

| 平台 | 实体 translation_key | 中文名称 | 涂鸦 DP | 功能说明 |
| :--- | :--- | :--- | :---: | :--- |
| `button` | `open_left_bowl` | 左餐盒立即开盖 | `DP 2` (`False`) | 立即弹开左餐盒，并自动刷新开盖日志 |
| `button` | `open_right_bowl` | 右餐盒立即开盖 | `DP 2` (`True`) | 立即弹开右餐盒，并自动刷新开盖日志 |
| `button` | `refresh_feed_log` | 刷新开盖历史日志 | `DP 103` (`5B 0x00`) | 主动请求设备上报全部历史开盖记录（诊断类） |
| `switch` | `left_timer_enabled` | 左餐盒定时开关 | `DP 101` (Byte 0) | 启用/关闭左餐盒单次定时（自动保留右餐盒配置） |
| `switch` | `right_timer_enabled` | 右餐盒定时开关 | `DP 101` (Byte 3) | 启用/关闭右餐盒单次定时（自动保留左餐盒配置） |
| `switch` | `feed_buzzer` | 开盖蜂鸣提示音 | `DP 104` | `on` = 开盖响铃，`off` = 静音（配置类） |
| `switch` | `manual_button` | 机身手动开盖按键 | `DP 105` | `on` = 允许机身按键，`off` = 童锁禁用防误触（FW >= 2.0） |
| `time` | `left_open_time` | 左餐盒开盖时间 | `DP 101` (Byte 1..2) | 左餐盒计划开盖时刻（默认改时间自动开启该侧定时） |
| `time` | `right_open_time` | 右餐盒开盖时间 | `DP 101` (Byte 4..5) | 右餐盒计划开盖时刻（默认改时间自动开启该侧定时） |
| `sensor` | `battery` | 电池电量 | `DP 11` | 剩余电量 `%`（诊断类） |
| `sensor` | `left_countdown` | 左餐盒开盖倒计时 | `DP 102` (Byte 0..1) | 剩余分钟数；附加属性 `plan_status` (`counting`/`executed`/`idle`) |
| `sensor` | `right_countdown` | 右餐盒开盖倒计时 | `DP 102` (Byte 2..3) | 剩余分钟数；附加属性 `plan_status` (`counting`/`executed`/`idle`) |
| `sensor` | `last_open_record` | 最近开盖记录 | `DP 103` | 最新开盖摘要；属性含最近 20 条历史明细与蓝牙代理信号状态 |

### 2. 自定义服务 (Services)

- **`petoneer_ble.set_dual_schedule`**：通过单帧 6 字节 `DP 101` 一次性原子写入左、右两个餐盒的开关与开盖时刻（推荐在每日装粮合盖后的自动化脚本中调用）：
  ```yaml
  action: petoneer_ble.set_dual_schedule
  data:
    left_enabled: true
    left_time: "07:30:00"
    right_enabled: true
    right_time: "18:00:00"
  ```
- **`petoneer_ble.sync_now`**：立即通过蓝牙连接喂食器，校准硬件本地时钟并同步全量 DP 状态。

### 3. 可调运行参数（集成 -> 配置选项）

在设备集成卡片点击 **配置** 可随时调整：
- **蓝牙空闲自动断连时长**：`15 ~ 300` 秒（默认 `45` 秒）；
- **后台定时同步周期**：`10 ~ 360` 分钟（默认 `60` 分钟）；
- **修改开盖时间时自动开启对应定时开关**：默认开启（与原厂 App 行为一致）。

---

## 真机调试与排障指南

1. **开启调试日志与导出脱敏诊断信息**：
   - 在 Home Assistant **设置 → 设备与服务 → Petoneer PF003 BLE** 页面点击 **启用调试日志记录 (Enable debug logging)**，执行开盖或同步操作后再次点击即可下载完整握手与 DP 交互日志。
   - 在设备详情页点击 **下载诊断信息 (Download diagnostics)** 可导出协议版本、固件版本、ESPHome 代理节点 RSSI 与缓存状态（所有 `local_key`、`uuid`、`mac`、`device_id` 均已自动做 `**REDACTED**` 脱敏处理，可安全用于排查问题）。
2. **提示“未扫描到可连接的 PF003”或握手超时**：
   - 确认手机端涂鸦 / 智能生活 / 派旺 App 已彻底退出后台；
   - 确认喂食器未在手机 App 中被删除或长按硬件复位（重新配网会导致 `local_key` 改变，需重新添加获取新密钥）；
   - 检查喂食器与 ESP32 代理之间的距离（建议 RSSI 优于 `-85 dBm`）。
3. **关于定时任务的单次触发特性**：
   - 受翻盖弹簧机械结构及 6 字节 `DP 101` 协议设计限制，左、右餐盒各自拥有 **1 个 24 小时内单次定时槽位**，到点弹开后硬件会自动将该侧定时开关复位为 `off`。下次放粮合盖后，在 HA 中重新打开定时开关或调用 `petoneer_ble.set_dual_schedule` 即可。

---

## 问题反馈与调试

如在真机使用中遇到问题，请在 [GitHub Issues](https://github.com/dq19871123/Petoneer_PF003_HA/issues) 提交反馈，并附上在 Home Assistant 设备页导出的脱敏诊断文件（**下载诊断信息**）及开启调试日志后的相关片段。

---

## 免责声明与开源许可

本项目基于独立协议兼容实现开发，与 Petoneer（派旺）及 Tuya（涂鸦智能）官方无关联。代码采用 [MIT License](LICENSE) 开源。
