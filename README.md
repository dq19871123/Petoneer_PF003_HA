<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/petoneer_ble/brand/dark_logo@2x.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/petoneer_ble/brand/logo@2x.png">
    <img alt="Petoneer Two-Meal Feeder PF003" src="custom_components/petoneer_ble/brand/logo@2x.png" width="460">
  </picture>
</p>

<h1 align="center">湃妮双餐喂食器PF003 — Home Assistant 集成<br/><sub>Petoneer Two-Meal Feeder PF003</sub></h1>

<p align="center">
  <a href="https://github.com/dq19871123/Petoneer_PF003_HA"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <a href="https://github.com/dq19871123/Petoneer_PF003_HA/blob/main/custom_components/petoneer_ble/manifest.json"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdq19871123%2FPetoneer_PF003_HA%2Fmain%2Fcustom_components%2Fpetoneer_ble%2Fmanifest.json&query=%24.version&label=version&prefix=v&color=blue" alt="Version"></a>
  <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-2024.4%2B-blue.svg" alt="Home Assistant"></a>
  <a href="https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/"><img src="https://img.shields.io/badge/IoT%20Class-Local%20Push-brightgreen.svg" alt="IoT Class"></a>
  <a href="https://github.com/dq19871123/Petoneer_PF003_HA/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
</p>

专为 **湃妮双餐喂食器PF003（Petoneer Two-Meal Feeder PF003，以下简称 PF003）** 开发的 Home Assistant 独立自定义集成（Domain: `petoneer_ble`）。

本集成内置完整的涂鸦 BLE v3 / v4 本地加密协议栈与 PF003 编解码器，**无需依赖 `ha_tuya_ble` 或其他第三方自定义组件**。首次配置录入设备密钥后，日常开盖、定时写入与状态同步均 **100% 通过本地蓝牙运行**，完全不依赖外网或云端服务。

---

## 目录

- [核心特性](#核心特性)
- [兼容性与环境要求](#兼容性与环境要求)
- [安装指南](#安装指南)
- [核心前提：为什么要获取设备密钥？](#核心前提为什么要获取设备密钥)
- [如何获取设备密钥（全方案汇总）](#如何获取设备密钥全方案汇总)
- [在 Home Assistant 中添加设备](#在-home-assistant-中添加设备)
- [实体、服务与可调选项](#实体服务与可调选项)
- [重要运行机制与硬件边界](#重要运行机制与硬件边界)
- [常见问题与排障指南](#常见问题与排障指南)
- [免责声明与开源许可](#免责声明与开源许可)

---

## 核心特性

- **100% 纯本地蓝牙控制**：基于 Home Assistant 官方蓝牙框架直连控制，断外网仍可稳定运行，无云端中转延迟。
- **完整覆盖 PF003 功能点**：
  - 左 / 右餐盒独立立即开盖（`DP 2`）；
  - 左 / 右餐盒独立单次定时时刻与开关（`DP 101` 6 字节原子合并写入硬件 Flash，断网或 HA 关机后仍按硬件时钟准点开盖）；
  - 左 / 右餐盒剩余开盖倒计时与执行状态推演 `counting` / `executed` / `idle`（`DP 102`）；
  - 历史开盖记录解析，自动识别 **实体按键 / 远程开启 / 定时开启**（`DP 103`）；
  - 电池剩余电量百分比监控（`DP 11`）；
  - 开盖蜂鸣提示音开关（`DP 104`，释放原厂 App 隐藏能力）；
  - 机身手动物理按键使能 / 防宠物误触童锁（`DP 105`，需设备固件 `>= 2.0`）；
  - 每次蓝牙握手自动响应设备对时请求，以 HA 系统时间校准喂食器内部 RTC 时钟（`0x8011` / `0x8012` / `0x8013`）。
- **低功耗按需短连**：操作完成后空闲自动断开蓝牙连接（默认 45 秒），兼顾蓝牙连接槽位释放与 4 节 AA（5 号）电池续航。
- **多方式接入 & 零冲突共存**：支持涂鸦开发者密钥拉取、涂鸦账号登录、纯离线手动录入 3 种配置流；支持精准蓝牙广播发现（仅认领 PF003 官方双批次 PID `di4at0w2` / `ceweigja`），可与 `ha_tuya_ble` 等其他涂鸦蓝牙集成和平共存。
- **安全与隐私保护**：不在本地持久化存储任何云端账号密码；为防误触清空设备密钥，刻意不暴露硬件恢复出厂功能（`DP 9`）；支持一键导出自动脱敏的 HA 诊断报告。

---

## 兼容性与环境要求

| 项目 | 要求与支持说明 |
| :--- | :--- |
| **适用设备** | **湃妮双餐喂食器PF003（Petoneer Two-Meal Feeder PF003）**<br/>兼容官方双批次涂鸦 Product ID：`di4at0w2`、`ceweigja`（不同模组/生产批次，通信协议一致） |
| **Home Assistant 版本** | `2024.4.0` 及以上；需已启用 HA 官方 **Bluetooth** 集成（Python 依赖 `bleak-retry-connector` 与 `cryptography` 由 HA 自动安装，无需手动编译）<br/>*注：HA Core `2026.3+` 原生支持显示集成内置品牌图标，旧版本不影响任何功能* |
| **蓝牙连接方式** | **支持任意已被 Home Assistant `Bluetooth` 集成接管、且具备主动 GATT 双向连接能力的蓝牙适配器**，包括：<br/>• 主机内置蓝牙适配器（如树莓派、小主机板载蓝牙）<br/>• 外接 USB 蓝牙接收器（含物理机及虚拟机 USB 直通）<br/>• 支持主动连接的网络蓝牙代理（如开启 `active: true` 的 ESPHome Bluetooth Proxy） |

> **蓝牙硬件避坑提示**：PF003 需要双向加密 GATT 连接而非仅被动监听广播。因此**不支持仅具备被动广播扫描能力的蓝牙网关**（例如 Shelly Gen2/Gen3 蓝牙代理目前在 HA 中不支持主动 GATT 连接，无法用于控制 PF003）；使用 ESPHome Bluetooth Proxy 时请确保配置中已开启 `active: true`。

---

## 安装指南

### 方式一：通过 HACS 安装（推荐）

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dq19871123&repository=Petoneer_PF003_HA&category=integration)

或手动添加自定义存储库：
1. 打开 Home Assistant 中的 **HACS** → 点击右上角菜单 `⋮` → 选择 **自定义存储库（Custom repositories）**。
2. 存储库地址填写：`https://github.com/dq19871123/Petoneer_PF003_HA`，类别选择 **集成（Integration）**，点击添加。
3. 在 HACS 列表中搜索并下载 **Petoneer PF003 BLE**。
4. **重启 Home Assistant**。

### 方式二：手动安装

1. 下载本仓库中的 `custom_components/petoneer_ble` 整个目录。
2. 将其复制到 Home Assistant 配置目录下的 `config/custom_components/petoneer_ble`。
3. **重启 Home Assistant**。

---

## 核心前提：为什么要获取设备密钥？

初次接入的用户常会疑惑：**“既然是本地蓝牙直连，为什么不能像连蓝牙音箱一样扫到就直接控制，必须先获取密钥？”**

原因在于 PF003 硬件固件采用的涂鸦加密通信机制：
1. **链路层 AES-128 加密鉴权**：PF003 底层采用 **涂鸦 BLE v3 / v4 加密协议**，蓝牙空口传输的所有握手认证、开盖指令、定时写入与状态上报均经过 **AES-128 动态会话加密**，设备不提供任何明文控制接口。
2. **三要素配对凭证**：喂食器通过手机 App 配网绑定时，云端会生成并向喂食器 Flash 写入一组唯一凭证，核心包含：
   - **`Device ID`**（设备 ID）
   - **`UUID`**（16 位或 20 位硬件蓝牙身份标识）
   - **`Local Key`**（16 位本地加密主密钥）
3. **只需获取一次，之后完全纯本地**：Home Assistant 必须持有这组凭证才能完成加密握手。**一旦保存到 HA 中，后续日常控制 100% 走本地蓝牙，不再访问任何云端服务器**（即使外网断开或涂鸦云试用期到期，也完全不影响使用）。
4. **两条关键原则（请务必牢记）**：
   - **换设备登录不会重置密钥**：在其他手机或电脑模拟器上用同一账号登录 App 读取密钥，**不会解绑喂食器，也不会改变 `Local Key`**；
   - **提取完成后切勿在手机 App 中“移除/解绑设备”**：移除设备或硬件恢复出厂会清空并重新生成 `Local Key`，导致刚获取的密钥立即失效。日常只需关闭手机 App 后台（避免占线）即可。

---

## 如何获取设备密钥（全方案汇总）

请先根据你当前使用的 App 和设备条件选择合适方案：

| 你的情况 | 推荐方案 | 说明 |
| :--- | :--- | :--- |
| 愿意用 **智能生活（Smart Life）** 或 **涂鸦智能（Tuya Smart）** 绑定 PF003（支持 iOS / Android） | **方案一（最推荐）** | 零折腾、可视化操作，HA 可直接自动拉取，**接入 HA 后功能完全一致** |
| 希望保留原厂 **Petoneer App**、不想换绑也不想注册涂鸦云 | **方案二（Android 本地提取）** | 使用已 Root 的 Android 手机或电脑 Android 模拟器登录一次即可提取（iOS 用户也可借用电脑模拟器提取，不影响 iPhone 原绑定） |
| 此前已通过 `TinyTuya` / `Tuya Local` / `LocalTuya` / `ha_tuya_ble` 导过设备清单 | **方案三（直接复用）** | 直接读取已有导出字段，在 HA 中离线手动录入即可 |

> **为什么原厂 Petoneer App 不能直接走方案一？**
> 湃妮官方 **Petoneer App** 属于独立的 OEM 定制账号池，**无法**关联到个人在涂鸦 IoT 平台创建的开发者云项目。若想使用涂鸦 IoT 开发者平台自动拉取密钥，需将 PF003 绑定到公版 **智能生活（Smart Life）** 或 **涂鸦智能（Tuya Smart）** App；PF003 为标准涂鸦蓝牙模组，换绑后在 Home Assistant 中依然完整支持全部 13 个实体功能（含蜂鸣器开关与童锁）。

---

### 方案一：Smart Life / 涂鸦智能 App + 涂鸦 IoT 开发者平台（最推荐）

适用场景：绝大多数普通用户（不限 iOS / Android 手机）。

<details open>
<summary><b>点击展开 / 收起：方案一详细步骤</b></summary>

#### 1. 在涂鸦系 App 中绑定 PF003
- 在手机安装 **智能生活（Smart Life）** 或 **涂鸦智能（Tuya Smart）** App 并登录。
- 若 PF003 之前绑定在原厂 Petoneer App 中，请先在原 App 解绑或将喂食器重置进入蓝牙配网状态，再用 Smart Life / 涂鸦智能重新添加。

#### 2. 在涂鸦 IoT 平台创建云项目
1. 访问并注册登录 [涂鸦 IoT 开发平台（iot.tuya.com）](https://iot.tuya.com/)。
2. 进入左侧 **云开发（Cloud） → 项目管理（Development） → 创建云项目（Create Cloud Project）**。
3. 行业选择 **智能家居（Smart Home）**，开发方式选 **智能家居（Smart Home）**。
4. **数据中心（Data Center）必须与手机 App 账号注册地区一致**：
   - 中国大陆账号：勾选 **中国数据中心（China）**；
   - 美区账号：建议同时勾选 **美西（Western America）** 与 **美东（Eastern America）**；
   - 欧洲 / 印度等地区：选择对应区域数据中心。
5. 在 **API 权限授权** 页面确保开通以下两项核心服务：
   - **`IoT Core`**
   - **`Authorization Token Management`**
   - *说明：个人账号通常可免费开通试用期；密钥拉取属于一次性操作，**试用期到期后不影响 HA 已有设备的纯本地蓝牙控制**。*

#### 3. 关联手机 App 账号
1. 进入创建的云项目 → **设备（Devices） → 关联涂鸦 App 账号（Link App Account） → 添加 App 账号（Add App Account）**，弹出授权二维码。
2. 打开手机上的 Smart Life / 涂鸦智能 App，进入 **我的 → 右上角扫一扫**，扫码确认授权。
3. 记录以下信息：
   - 项目 **概览（Overview）** 页：**`Access ID / Client ID`** 与 **`Access Secret / Client Secret`**；
   - **设备 → 关联涂鸦 App 账号** 页：账号 **`UID`**；
   - **设备 → 全部设备** 页：PF003 的 **`设备 ID（Device ID）`**。

#### 4. 获取密钥（3 种方式任选）
- **方式 1A（最省事）**：直接前往 [在 Home Assistant 中添加设备](#在-home-assistant-中添加设备)，在向导中选择 **「涂鸦开发者密钥 + Device ID / UID」** 自动拉取。
- **方式 1B（网页直接查看）**：在涂鸦 IoT 平台进入 **云开发 → API 调试（API Explorer）→ 智能家居设备管理 → 查询设备详情（Get Device Details）**，输入 `device_id` 发送请求，返回 JSON 中即可直接看到明文 `local_key`、`uuid` 与 `product_id`，随后在 HA 中选择离线手动录入。
- **方式 1C（命令行导出）**：在电脑运行 `pip install tinytuya` 后执行 `python -m tinytuya wizard`，按提示输入 `Access ID`、`Access Secret` 和任意 `Device ID`，生成的 `devices.json` 中即包含全部设备的 `id`、`uuid`、`key`（即 `local_key`）。

</details>

---

### 方案二：保留原厂 Petoneer App，从 Android 设备或模拟器本地提取

适用场景：不想解绑原厂 **Petoneer App**、不想注册涂鸦 IoT 开发者账号，或本身是 iPhone 用户但愿意在电脑上临时启动一次 Android 模拟器完成提取的进阶用户。

<details>
<summary><b>点击展开 / 收起：方案二原理、避坑要求与详细步骤</b></summary>

#### 原理说明
登录原厂 Petoneer App 后，涂鸦 SDK 会从云端同步账号下所有设备的元数据（含 `devId`、`uuid`、`localKey`、`mac`、`productId`）并加载到 App 进程内存中。**提取过程不需要电脑具备蓝牙硬件**，只要模拟器能联网登录并加载出设备列表即可。

#### 操作步骤与避坑要点
1. **准备支持 Root 的 Android 环境**（二选一）：
   - 一台已 Root 且开启 USB 调试的 Android 手机；
   - 或在电脑启动支持 `adb root` 的 Android 模拟器（例如 Android Studio AVD）：
     - **系统镜像必须选 `Google APIs`（不能选带 `Google Play` 商店的正式版镜像**，Play Store 镜像为 `user` 构建，默认禁止 `adb root`）；
     - **x86_64 电脑建议选 `Android 11 (API 30)` 及以上镜像**：原厂 Petoneer APK 仅含 ARM64 原生库，Android 11+ 的 x86_64 镜像内置 ARM64 转译层（`libndk_translation`），可正常安装运行。
2. **安装并登录原厂 Petoneer App**：
   - 安装原厂 Petoneer App 并登录你的账号，等待首页刷新并**看到已绑定的 PF003 设备卡片**（确保云端元数据已完整加载至内存）。
3. **导出内存快照并读取密钥**：
   - 执行 `adb root` 获取 Root 权限；
   - **途径 A（首选，进程 Java 堆内存转储）**：新版涂鸦 SDK 会加密本地落盘配置，直接转储进程内存最稳定可靠：
     ```bash
     # 1. 查询运行中的 Petoneer 进程 PID
     #    原厂主包名为 com.petoneer.pet（部分版本为 com.petoneer.smart；
     #    若提取涂鸦系 App 则为 com.tuya.smartlife / com.tuya.smart）
     adb shell pidof com.petoneer.pet

     # 2. 导出 Java 堆内存快照并拉回本地电脑
     adb shell am dumpheap <PID> /data/local/tmp/petoneer.hprof
     adb pull /data/local/tmp/petoneer.hprof .
     ```
     在导出的 `petoneer.hprof` 中搜索 PF003 产品标识 **`di4at0w2`** 或 **`ceweigja`**（或字段名 `localKey`、`devId`），即可在相邻对象字符串区域读取明文的 `devId`、`uuid`、`localKey` 和 `mac`。
     *提示：Android ART 虚拟机可能以单字节 Latin-1 或双字节 UTF-16LE 存储字符串，若纯 ASCII 搜索未命中，请同时按 UTF-16LE 检索。*
   - **途径 B（旧版应用沙盒目录）**：部分早期版本 App 也可在 `/data/data/com.petoneer.pet/shared_prefs/` 或 `databases/` 目录中查找缓存记录。
4. **安全清理与录入**：
   - 记录好凭证后，**请务必删除电脑和手机/模拟器上的 `petoneer.hprof` 文件**（包含账号与设备敏感信息），并关闭或删除临时模拟器；
   - 切勿在原 App 中删除设备；回到 Home Assistant 选择 **「纯离线手动录入」** 填入凭证即可。

</details>

---

### 方案三：从现有涂鸦本地工具复用凭证

若此前已使用过 `TinyTuya`、`Tuya Local`、`LocalTuya`、`ha_tuya_ble` 等工具导出过设备凭证（如 `devices.json` / `tuya-raw.json`），可直接对照下表在 HA 中选择 **「纯离线手动录入」**：

| 本集成手动录入字段 | 常见导出字段名 | 格式与填写注意事项 |
| :--- | :--- | :--- |
| **蓝牙 MAC 地址** | `mac` / 蓝牙扫描列表勾选 | 标准 6 段十六进制，如 `AA:BB:CC:DD:EE:FF`（**建议直接从 HA 蓝牙扫描下拉列表中勾选**） |
| **涂鸦 Device ID** | `id` / `devId` / `虚拟 ID` | 通常为 20~22 位字母数字字符串 |
| **硬件 BLE UUID** | `uuid` | 通常为 16 位或 20 位字符串（**注意切勿与 Device ID 填反**） |
| **Local Key** | `key` / `local_key` / `localKey` | 固定 **16 位字符**（区分大小写，可能含 `$`、`/`、`` ` `` 等符号，复制时不要漏字符或多带空格） |
| **Product ID (PID)** | `product_id` / `productKey` | PF003 固定为 `di4at0w2` 或 `ceweigja`（默认 `di4at0w2`） |

---

### 关于其他常见方式的可行性说明

- **iOS（iPhone / iPad）用户**：非越狱 iOS 沙盒封闭且涂鸦本地存储加密，无法直接从 iOS 备份中提取 `Local Key`。建议直接采用 **方案一（Smart Life + 涂鸦 IoT）**，或在电脑上用 **方案二（Android 模拟器）** 登录一次原厂 Petoneer 账号提取（不会解绑，也不影响 iPhone 原有使用）。
- **原厂 Petoneer App v3.6.0“个人数据导出 (.xlsx)”**：导出的 Excel 表格包含 `devId` 和 `uuid`，但**不包含 `localKey`**，不能单独用于接入，可作为核对 `Device ID` 与 `UUID` 的辅助工具。
- **Charles / Fiddler / mitmproxy 普通网络抓包**：新版涂鸦 SDK 已启用 SSL Pinning 证书锁定与请求加密，普通代理抓包通常会失败（通常需在 Root 环境下配合 Frida Hook 绕过校验），门槛与折腾成本远高于方案一和方案二，不建议普通用户尝试。

---

## 在 Home Assistant 中添加设备

> **配对与连接前必读（极其重要）**：
> PF003 是低功耗蓝牙从机，**同一时刻只能接受 1 个蓝牙主控连接**。在 Home Assistant 中添加、连接或日常使用前，请务必**彻底关闭/划掉手机上的 Smart Life / 涂鸦智能 / Petoneer App 后台**（排障时可先短暂关闭手机蓝牙确认），否则手机占线会导致 HA 无法连上喂食器。

### 添加步骤
1. 当 HA 蓝牙适配器扫描到附近的 PF003 广播时，**设置 → 设备与服务** 页面会自动弹出发现卡片，点击 **配置** 即可；也可手动点击 **添加集成**，搜索并选择 **Petoneer PF003 BLE**。
2. 在配置菜单中按你的凭证情况三选一（与 HA 界面顺序一致）：
   - **涂鸦账号登录（自动拉取密钥与设备）**
     填写数据中心、`Access ID`、`Access Secret`、所属 App、国家区号（纯数字不带 `+`，中国大陆填 `86`）及 App 账号密码。*（密码仅用于本次鉴权，绝不保存在本地；注：下拉列表中的“湃妮 (Petoneer)”仅适用于持有企业 OEM 开发者密钥的场景，个人涂鸦开发者项目请选择 Smart Life 或涂鸦智能。）*
   - **涂鸦开发者密钥 + Device ID / UID（推荐，免 App 密码）**
     填写数据中心、`Access ID`、`Access Secret` 以及任一 `Device ID` 或 `UID`，自动拉取 PF003 密钥。*（最稳定推荐，可避开微信/验证码注册无密码或 1106 权限限制。）*
   - **纯离线手动录入（直接挑选蓝牙设备并填密钥）**
     全程不访问外网，直接从 HA 蓝牙扫描列表中勾选喂食器（或手动输入蓝牙 MAC），填入 `Device ID`、`UUID` 与 `Local Key`。
3. 若涂鸦云端未返回准确蓝牙 MAC，向导会自动列出当前 HA 蓝牙扫描到的候选设备（显示实时信号强度 `RSSI`），选中目标设备提交即可。
4. 如有多台 PF003，重复添加集成流程即可分别独立管理。

---

## 实体、服务与可调选项

### 1. 原生实体清单（每台设备共 13 个实体）

| 类型 | 中文名称 | 英文默认名称 | 对应 DP | 功能与属性说明 |
| :--- | :--- | :--- | :---: | :--- |
| `button` | 左餐盒立即开盖 | `Open Left Bowl` | `DP 2` (`False`) | 立即弹开左餐盒，并自动刷新开盖历史 |
| `button` | 右餐盒立即开盖 | `Open Right Bowl` | `DP 2` (`True`) | 立即弹开右餐盒，并自动刷新开盖历史 |
| `button` | 刷新开盖历史日志 | `Refresh Feed History` | `DP 103` | 主动拉取喂食器内部保存的开盖记录（诊断类） |
| `switch` | 左餐盒定时开关 | `Left Bowl Timer` | `DP 101` | 开启 / 关闭左餐盒单次定时（自动保留右盒原配置） |
| `switch` | 右餐盒定时开关 | `Right Bowl Timer` | `DP 101` | 开启 / 关闭右餐盒单次定时（自动保留左盒原配置） |
| `switch` | 开盖蜂鸣提示音 | `Open Lid Buzzer` | `DP 104` | `on` = 开盖蜂鸣提醒，`off` = 静音开盖（配置类） |
| `switch` | 机身手动开盖按键 | `Manual Physical Button` | `DP 105` | `on` = 允许按键，`off` = 童锁禁用防宠物误触（需固件 `>= 2.0`，配置类） |
| `time` | 左餐盒开盖时间 | `Left Bowl Open Time` | `DP 101` | 设置左餐盒计划开盖时刻（默认改时间自动开启该侧定时） |
| `time` | 右餐盒开盖时间 | `Right Bowl Open Time` | `DP 101` | 设置右餐盒计划开盖时刻（默认改时间自动开启该侧定时） |
| `sensor` | 电池电量 | `Battery` | `DP 11` | 剩余电量 `%`（诊断类） |
| `sensor` | 左餐盒开盖倒计时 | `Left Bowl Countdown` | `DP 102` | 剩余分钟数；属性含 `plan_status`（`counting`/`executed`/`idle`）、`scheduled_time`、`timer_enabled` |
| `sensor` | 右餐盒开盖倒计时 | `Right Bowl Countdown` | `DP 102` | 剩余分钟数；属性含 `plan_status`（`counting`/`executed`/`idle`）、`scheduled_time`、`timer_enabled` |
| `sensor` | 最近开盖记录 | `Last Open Record` | `DP 103` | 最新开盖摘要；属性含最近 20 条 `history`、`last_bowl`（`left`/`right`）、`last_trigger`（`button`/`app`/`timer`）、`last_timestamp`、`last_datetime`，以及 `rssi`、`ble_connected`、`proxy_source`、`protocol_version`、`last_sync_time` |

### 2. 自定义操作 / 服务（Actions / Services）

#### `petoneer_ble.set_dual_schedule`（推荐用于自动化）
通过单帧 6 字节 `DP 101` **一次性原子写入**左、右两个餐盒的定时开关与开盖时刻，避免分两次写入产生额外蓝牙交互：

```yaml
action: petoneer_ble.set_dual_schedule
data:
  # 仅添加 1 台 PF003 时可省略 device_id；多台设备时请填写对应涂鸦 Device ID（或 HA Config Entry ID）
  # device_id: "your_tuya_device_id"
  left_enabled: true
  left_time: "07:30:00"
  right_enabled: true
  right_time: "18:00:00"
```

#### `petoneer_ble.sync_now`
立即主动通过蓝牙连接喂食器，校准硬件时钟，并拉取最新电量、定时计划、倒计时与历史日志：

```yaml
action: petoneer_ble.sync_now
data:
  # 单台设备时可省略
  # device_id: "your_tuya_device_id"
```

### 3. 可调运行选项

在 **设置 → 设备与服务 → Petoneer PF003 BLE → 配置** 中可随时调整：
- **蓝牙空闲自动断连时长**：`15 ~ 300` 秒（默认 `45` 秒）。无操作后自动释放蓝牙连接以省电并释放并发槽位。
- **后台定时同步周期**：`10 ~ 360` 分钟（默认 `60` 分钟）。定期自动连接一次以同步电量、校准时钟和刷新状态。
- **修改开盖时间时自动开启对应定时开关**：默认开启（与原厂 App 体验一致）。

---

## 重要运行机制与硬件边界

了解以下 PF003 硬件特性与集成机制，可避免日常使用和编写自动化时的误解：

1. **按需短连与响应延迟**：为节省 4 节 AA 电池电量，喂食器绝大多数时间处于断开蓝牙状态（`ble_connected: false`），但实体仍保持**始终可点击**（不会变灰 `unavailable`）。首次点击开盖或修改设置时，HA 会即时唤醒并建立加密蓝牙连接，约需 **2~5 秒** 完成执行，属正常现象。
2. **硬件无“盖子物理开合传感器”**：PF003 机身本身没有微动/霍尔传感器，无法直接检测“盖子当前是打开还是合上的”。如需在自动化中确认某餐是否成功弹出，请结合 `最近开盖记录`（`last_datetime` / `last_bowl` / `last_trigger`）或 `倒计时` 的 `plan_status: executed` 属性进行判断。
3. **定时时间精度与时区依赖**：硬件 `DP 101` 仅支持精确到**分钟**（`time` 实体中的秒数会被自动忽略，按整分钟执行）；由于喂食器依靠内部 RTC 时钟触发，本集成每次连接都会用 **Home Assistant 系统时间与时区** 自动对时，请确保 HA 时区设置准确。
4. **倒计时传感器刷新时机**：蓝牙空闲断开期间，左/右倒计时数值不会实时逐分钟递减，而是在下次后台同步、手动操作设备或调用 `petoneer_ble.sync_now` 时更新为最新硬件读数。
5. **童锁固件要求**：`机身手动开盖按键（DP 105）` 仅对固件版本 `>= 2.0` 的 PF003 生效，早期旧固件会忽略该开关指令。

---

## 常见问题与排障指南

### 1. 提示“未扫描到设备”或蓝牙连接/握手超时？
请按以下顺序排查：
1. **手机 App 抢占连接（最常见）**：确认手机上的 Smart Life / 涂鸦智能 / Petoneer App 已彻底从后台杀掉。
2. **密钥已失效**：如果喂食器在 App 中被删除重绑或长按恢复出厂，`Local Key` 已变化；请在 HA 中**删除原设备条目**，重新获取最新密钥后再次添加集成（当前版本不支持在线修改已有条目的密钥）。
3. **蓝牙信号过弱或代理不支持主动连接**：在 `最近开盖记录` 实体属性中查看 `rssi`（建议优于 `-85 dBm`）；若使用蓝牙代理，确认代理支持主动 GATT 连接且已开启 `active: true`（如 Shelly 等仅支持被动扫描的代理不可用）。
4. **电池电量过低**：PF003 由 4 节 AA 电池供电，电量见底时蓝牙信号会明显衰减或电机无力弹盖，请更换新电池。

### 2. 为什么每侧餐盒只能设 1 个定时？如何实现每天多餐自动喂食？
受翻盖弹簧机械结构及 `DP 101` 协议限制，左、右餐盒各自在硬件中仅有 **1 个 24 小时内单次生效的定时槽位**——到点弹开后硬件会自动将该侧定时开关复位为 `off`。
- **常规单次两餐**：每次装粮合盖后，在 HA 中打开定时开关或调用一次 `petoneer_ble.set_dual_schedule` 即可。
- **多时间点滚动托管**：可借助 Home Assistant 自动化，配合辅助时间输入实体与 `最近开盖记录` / `倒计时` 状态，自动下发距离当前最近的一个开盖时刻，到点后核验是否成功开盖（超时则补发一次手动开盖），并自动滚动写入下一餐定时。

### 3. 涂鸦 IoT 平台提示试用期快到了，到期后会断连吗？
**不会。** 涂鸦 IoT 云端仅在首次添加设备时用于拉取一次 `Local Key`，保存后日常所有通信均为纯本地蓝牙。即使云项目试用期到期，现有已配置的 PF003 仍可无限期正常使用（仅当未来重新配网更换新密钥时才需要再次获取）。

### 4. 为什么 HA 集成页面图标仍显示 `icon not available`？
本集成已在 `custom_components/petoneer_ble/brand/` 目录内置全套浅色/深色高清品牌图标：
- **HA Core `2026.3+`**：原生支持本地品牌图标，升级集成并重启 HA 后，按 `Ctrl + F5` 强刷浏览器缓存（手机 App 下拉刷新或重启）即可正常显示。
- **HA Core `< 2026.3`**：旧版前端不支持读取本地 `brand/` 目录，会继续显示默认占位框，不影响任何功能。

### 5. 如何收集调试信息用于提交 Issue？
1. 在 **设置 → 设备与服务 → Petoneer PF003 BLE** 页面点击 **启用调试日志记录（Enable debug logging）**，复现一次开盖或同步操作后再次点击即可下载调试日志。
2. 在设备详情页点击 **下载诊断信息（Download diagnostics）**，导出的 JSON 包含协议版本、信号强度和状态缓存，且所有 `local_key`、`uuid`、`mac`、`device_id` 均已自动替换为 `**REDACTED**`，可安全附在 [GitHub Issues](https://github.com/dq19871123/Petoneer_PF003_HA/issues) 中协助排查。

---

## 免责声明与开源许可

本项目为面向 **湃妮双餐喂食器PF003（Petoneer Two-Meal Feeder PF003）** 的独立开源协议兼容实现，与 Petoneer（湃妮）及 Tuya（涂鸦智能）官方无任何隶属或合作关系。

代码采用 [MIT License](LICENSE) 开源许可发布。
