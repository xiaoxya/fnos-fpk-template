<div align="center">

# Transmission EE for fnOS

**飞牛 NAS 原生 BT 下载管理应用**

基于官方 Transmission 下载核心与 TrguiNG EE 中文增强版 Web 管理界面。

![Transmission](https://img.shields.io/badge/Transmission-4.1.4-blue?style=flat-square)
![TrguiNG](https://img.shields.io/badge/TrguiNG-v1.5.1--ee-purple?style=flat-square)
![FPK](https://img.shields.io/badge/FPK-4.1.4--5-brightgreen?style=flat-square)
![Release](https://img.shields.io/badge/Release-RC6-orange?style=flat-square)

![Architecture](https://img.shields.io/badge/Architecture-AMD64%20%7C%20ARM64-blue?style=flat-square)
![Debian](https://img.shields.io/badge/Debian-12%20%2F%2013-A81D33?style=flat-square)
![fnpack](https://img.shields.io/badge/fnpack-1.3.3-blue?style=flat-square)
![Build](https://img.shields.io/badge/Build-Verified-brightgreen?style=flat-square)
![fnOS](https://img.shields.io/badge/fnOS-Native%20FPK-00A6ED?style=flat-square)

原生部署 · 中文管理 · 多架构支持 · 数据持久化

[项目介绍](#项目介绍) ·
[项目特性](#项目特性) ·
[快速安装](#快速安装) ·
[源码构建](#源码构建) ·
[版本管理](#版本管理) ·
[发布管理](#发布管理) ·
[常见问题](#常见问题)

</div>

---

> [!IMPORTANT]
> 当前版本为 RC6 开发候选版本。
>
> AMD64 已通过飞牛真机基础运行验证；
> ARM64 已通过独立构建、QEMU 运行测试、RPC 回归测试和 FPK 校验，
> 但尚未完成 ARM64 飞牛真机验收。
>
> 当前安装包为未签名候选版本。

## 目录

- [项目介绍](#项目介绍)
- [项目特性](#项目特性)
- [系统兼容性](#系统兼容性)
- [应用架构](#应用架构)
- [快速安装](#快速安装)
- [性能配置](#性能配置)
- [应用升级](#应用升级)
- [应用卸载](#应用卸载)
- [运行目录](#运行目录)
- [安全说明](#安全说明)
- [源码构建](#源码构建)
- [多架构构建管理中心](#多架构构建管理中心)
- [构建环境设计](#构建环境设计)
- [版本管理](#版本管理)
- [独立构建](#独立构建)
- [发布管理](#发布管理)
- [RC6 实测构建报告](#rc6-实测构建报告)
- [真机运行检查](#真机运行检查)
- [项目目录](#项目目录)
- [命令索引](#命令索引)
- [常见问题](#常见问题)
- [开发路线](#开发路线)
- [版本发布记录](#版本发布记录)
- [贡献与问题反馈](#贡献与问题反馈)
- [许可证与致谢](#许可证与致谢)

---

## 项目介绍

Transmission EE for fnOS 是面向飞牛 NAS（fnOS）
开发的原生 FPK 应用集成工程。

项目将官方 Transmission 下载核心与 TrguiNG EE
中文增强版 Web 管理界面进行集成，并提供符合飞牛应用
生命周期的安装、配置、启动、停止、升级及卸载管理能力。

本项目不修改 Transmission 的核心下载业务逻辑，
通过独立构建、运行库集成及原生应用封装实现部署。

无需 Docker 即可运行。

### 上游项目

| 组件 | 当前版本 | 上游项目 |
| :--- | :--- | :--- |
| Transmission | 4.1.4 | [GitHub](https://github.com/transmission/transmission) |
| TrguiNG EE | v1.5.1-ee | [GitHub](https://github.com/ManuZhu0728/TrguiNG) |
| fnpack | 1.3.3 | 飞牛应用开发工具 |
| FPK | 4.1.4-5 | 本项目 |

### 项目定位

- 使用官方 Transmission 下载核心。
- 使用 TrguiNG EE 增强版 Web 管理界面。
- 采用飞牛原生 FPK 应用部署。
- 保留上游核心的独立更新能力。
- 提供完整的工程化构建及发布流程。
- 降低不同 CPU 架构的应用适配成本。

## 项目特性

### 原生应用集成

- 飞牛原生 FPK 安装包。
- 应用中心安装及生命周期管理。
- 独立应用用户运行。
- 自定义 RPC 管理端口。
- 自定义 BT 通信端口。
- 安装向导及应用配置向导。
- 桌面 Web 应用入口。
- 应用配置与程序文件分离。
- 用户下载目录管理。

### 下载管理

- 官方 Transmission 4.1.4 下载核心。
- TrguiNG EE 中文增强版 Web 界面。
- BT 种子及磁力链接下载。
- DHT、PEX、LPD 等核心支持的网络功能。
- 下载任务及进度持久化。
- 下载目录与未完成任务目录管理。
- IPv4 / IPv6 网络监听。
- 低负载、均衡、高性能及自定义配置。

### 安全与数据保护

- RPC 用户名及密码认证。
- RPC 防暴力破解配置。
- 非 root 权限运行。
- 生命周期互斥控制。
- 配置修改前自动备份。
- 配置事务及失败回滚机制。
- 应用升级前自动备份配置目录。
- 下载数据与应用程序目录分离。
- 日志记录及日志轮转机制。

### 工程化构建

- Debian 12 / 13 AMD64 构建宿主。
- Debian 12 Bookworm ABI 构建基线。
- AMD64 原生构建。
- ARM64 QEMU 模拟构建。
- 多架构运行库收集。
- ELF 架构校验及动态库检查。
- 上游源码 SHA256 校验。
- Git Commit 独立构建。
- RPC 自动回归测试。
- Rich 彩色构建管理中心。
- 组件版本管理及回滚。
- 双架构统一发布归档。
- 构建来源追踪及完整性校验。

## 系统兼容性

| 项目 | AMD64 | ARM64 |
| :--- | :---: | :---: |
| CPU 架构 | x86_64 | aarch64 |
| FPK 平台 | x86 | arm |
| Debian 12 编译 | ✅ | ✅ |
| 动态库收集 | ✅ | ✅ |
| ELF 架构检查 | ✅ | ✅ |
| Web 自动测试 | ✅ | ✅ |
| RPC 自动测试 | ✅ | ✅ |
| 独立构建 | ✅ | ✅ |
| FPK 打包 | ✅ | ✅ |
| SHA256 校验 | ✅ | ✅ |
| fnOS 真机基础运行 | ✅ | ⏳ |
| 真机完整业务验收 | ⏳ | ⏳ |

当前使用 AMD64 宿主构建两个目标架构。

ARM64 采用 QEMU 模拟构建，已通过构建环境内的运行测试，
但尚未在实际 ARM64 飞牛设备上完成安装及业务验收。

当前不支持 ARMv7 32 位平台。

### 运行环境

| 项目 | 要求或基线 |
| :--- | :--- |
| 操作系统 | fnOS |
| CPU | x86_64 / aarch64 |
| GLIBC | 2.36 构建兼容性基线 |
| Python | 3 |
| 安装方式 | 原生 FPK |
| Docker | 不需要 |
| 默认 RPC 端口 | 9091 |
| 默认 BT 端口 | 51413 |
| 默认 RPC 用户名 | admin |

具体目标设备仍需检查系统 ABI、应用平台标识、
Python 运行环境及应用管理机制的兼容性。

## 应用架构

```mermaid
flowchart TD
    A["Web Browser"] --> B["TrguiNG EE Web UI"]
    B -->|"HTTP RPC"| C["Transmission Daemon"]

    D["fnOS App Center"] --> E["Application Lifecycle"]

    E --> C
    E --> F["Configuration Manager"]

    F --> G["Persistent Configuration"]
    G --> C

    C --> H["BT Network TCP/UDP"]
    C --> I["Download Storage"]
    C --> J["Log FIFO"]

    J --> K["Log Writer"]
    K --> L["Rotating Logs"]

    F --> M["Configuration Backup"]
    E --> M
```

应用核心、Web 静态资源及运行依赖位于应用安装目录。

配置、任务状态、日志和升级备份保存在持久化应用数据目录。

下载目录由用户在安装或应用配置时指定。

---

## 快速安装

### 1. 选择安装包

| CPU 架构 | FPK 文件 |
| :--- | :--- |
| AMD64 / x86_64 | `transmission-ee_4.1.4-5_x86.fpk` |
| ARM64 / aarch64 | `transmission-ee_4.1.4-5_arm.fpk` |

安装包由项目构建流程生成。

如果仓库没有提供可下载的 Release 附件，
请按照下方源码构建章节自行生成 FPK。

### 2. 检查设备架构

通过 SSH 登录飞牛 NAS：

```bash
uname -m
getconf GNU_LIBC_VERSION
python3 --version
```

根据 CPU 架构选择对应安装包。

### 3. 校验安装包

在发布归档目录执行：

```bash
sha256sum -c SHA256SUMS
```

确保校验通过后再安装。

### 4. 安装应用

1. 登录飞牛 NAS 管理界面。
2. 打开应用中心。
3. 选择本地安装。
4. 上传对应架构的 FPK 文件。
5. 按照安装向导完成配置。
6. 启动 Transmission EE 应用。

当前 FPK 为未签名开发候选版本。

请仅安装来源可信且通过完整性校验的安装包，
并确认目标 fnOS 支持相应平台及本地应用安装。

### 5. 安装向导

| 配置项目 | 说明 |
| :--- | :--- |
| RPC Port | Web 管理及 RPC 服务端口 |
| Peer Port | BT TCP / UDP 通信端口 |
| RPC Username | Web 登录用户名 |
| RPC Password | Web 登录密码 |
| Download Directory | 下载文件保存目录 |
| Incomplete Directory | 未完成下载任务目录 |
| Performance Profile | 下载性能配置方案 |

请设置足够强度的 RPC 密码。

RPC 管理接口不建议直接暴露到公网。

### 6. 访问 Web 界面

默认访问地址：

```text
http://NAS_IP:9091/transmission/web/
```

如果修改了 RPC 端口，请使用实际配置的端口。

登录时使用安装向导设置的用户名和密码。

## 性能配置

应用提供低负载、均衡、高性能及自定义配置方案。

| 参数 | Low | Balanced | High |
| :--- | ---: | ---: | ---: |
| 磁盘缓存（MB） | 32 | 128 | 512 |
| 全局连接数 | 200 | 500 | 1000 |
| 单任务连接数 | 50 | 100 | 150 |
| 下载队列 | 3 | 5 | 10 |
| 单任务上传槽 | 4 | 8 | 16 |

### 配置建议

| 使用场景 | 推荐方案 |
| :--- | :--- |
| 低功耗 NAS | Low |
| 普通家庭 NAS | Balanced |
| 高性能 NAS | High |
| 特殊下载环境 | Custom |

建议一般家庭 NAS 首先使用 Balanced 配置。

性能参数应结合内存容量、磁盘性能、网络带宽、
任务数量及实际负载调整，不建议无条件使用 High 配置。

## 应用升级

建议在飞牛应用中心执行覆盖升级。

升级前建议确认：

- 当前应用运行状态正常。
- 已有下载文件及配置数据得到保护。
- 新安装包与当前设备架构一致。
- SHA256 完整性检查通过。
- 重要数据已经完成独立备份。

应用升级流程会自动保存配置备份。

备份内容包括：

| 文件或目录 | 用途 |
| :--- | :--- |
| settings.json | 应用配置及认证信息 |
| torrents/ | BT 种子文件 |
| resume/ | 下载任务恢复信息 |
| queue.json | 下载队列 |
| bandwidth-groups.json | 带宽配置 |
| dht.dat | DHT 节点信息 |
| stats.json | 运行统计 |
| blocklists/ | IP 屏蔽列表 |

实际备份内容取决于核心已生成的配置文件。

配置备份可能包含认证信息及私有种子数据，
请妥善保存，不要将备份上传至公开仓库。

> [!WARNING]
> 应用配置备份不等同于下载文件备份。
> 备份归档完整性检查也不等同于实际恢复测试。

## 应用卸载

通过飞牛应用中心停止并卸载应用。

应用卸载脚本设计为不主动删除用户下载文件，
但仍须注意应用中心的数据删除选项及存储目录管理行为。

重要数据请提前独立备份。

## 运行目录

| 目录 | 用途 |
| :--- | :--- |
| `/var/apps/transmission-ee/manifest` | 已安装应用版本信息 |
| `/var/apps/transmission-ee/target` | 应用安装目录入口 |
| 应用安装卷/@appcenter/transmission-ee | 实际应用程序 |
| 应用数据卷/@appdata/transmission-ee/config | 持久化配置 |
| 应用数据卷/@appdata/transmission-ee/backups | 配置备份 |
| 应用数据卷/@appdata/transmission-ee/transmission.log | 运行日志 |
| 用户指定下载目录 | BT 下载文件 |

实际存储卷由飞牛应用管理机制决定。

构建及生命周期脚本不应依赖固定的 NAS 存储卷编号。

## 安全说明

- RPC 服务应启用用户名及密码认证。
- 推荐仅在受信任局域网访问管理端口。
- 外网访问建议通过 VPN 或经过认证的 HTTPS 反向代理。
- BT 通信端口与 RPC 管理端口应分别配置防火墙策略。
- 下载目录只授予应用所需的最小访问权限。
- 不应将密码、配置备份或运行数据提交至 Git 仓库。
- SHA256 可以用于完整性检查，但不能代替可信数字签名。
- 未签名安装包应从可信构建来源获取。

---

## 源码构建

### 构建宿主

| 项目 | 推荐环境 |
| :--- | :--- |
| 操作系统 | Debian 12 / Debian 13 |
| CPU 架构 | AMD64 |
| 编译环境 | Debian 12 Bookworm chroot |
| ARM64 构建方式 | QEMU |
| 权限 | root |
| 内存 | 建议 8 GB 或以上 |
| 磁盘 | 建议预留 30 GB 或以上 |

独立构建会创建额外源码及 chroot 工作区，
实际空间需求取决于构建数量、依赖和缓存。

ARM64 原生构建宿主目前尚未完成验证。

### 基础工具

```bash
apt update

apt install -y \
    git \
    curl \
    ca-certificates \
    python3 \
    python3-rich \
    rsync \
    debootstrap \
    file \
    binutils \
    util-linux
```

其余构建依赖由项目环境准备脚本负责处理。

ARM64 QEMU 相关软件包应以构建宿主的发行版
及项目环境准备脚本为准。

### 获取源码

```bash
git clone git@github.com:xiaoxya/Transmission-EE-fnOS.git

cd Transmission-EE-fnOS
```

私有仓库需要具备对应的 GitHub 访问权限。

如需使用 RC6 已验证源码基线：

```bash
git switch --detach v4.1.4-5-rc6
```

### 准备构建工具

```bash
./build.sh setup

./build.sh download

./build.sh validate-version
```

fnpack 必须通过项目锁定的 SHA256 校验。

如果工具无法自动获取，需要按照项目工具配置要求
提供可信来源的 fnpack 文件。

可使用 `FNPACK_FILE` 指定已有的工具文件：

```bash
FNPACK_FILE=/absolute/path/to/fnpack ./build.sh setup
```

该文件必须与项目记录的工具哈希一致。

### AMD64 普通构建

```bash
JOBS=4 ./build.sh all
```

### ARM64 普通构建

```bash
JOBS=4 ./build.sh multiarch all arm64
```

### 双架构普通构建

```bash
JOBS=4 ./build.sh multiarch all all
```

构建流程包括环境准备、源码校验、核心编译、
运行库收集、Web 资源集成、测试及 FPK 打包。

### 普通构建产物

```text
output/
├── transmission-ee_4.1.4-5_x86.fpk
└── arm/
    └── transmission-ee_4.1.4-5_arm.fpk
```

实际文件名随 `PACKAGE_VERSION` 变化。

## 多架构构建管理中心

运行：

```bash
./build.sh architecture
```

管理中心采用 Python Rich 实现。

支持：

- AMD64 / ARM64 / ALL 架构选择。
- 宿主与目标架构识别。
- Native / QEMU 模式显示。
- 构建环境状态检查。
- 核心独立编译。
- 自动化回归测试。
- FPK 打包及校验。
- 独立无缓存构建。
- 组件版本管理入口。
- 双架构发布归档入口。

### 架构状态

```bash
./build.sh multiarch status all
```

### 环境准备

```bash
./build.sh multiarch setup amd64

./build.sh multiarch setup arm64
```

### 核心编译

```bash
JOBS=4 ./build.sh multiarch core amd64

JOBS=4 ./build.sh multiarch core arm64
```

### 自动回归测试

```bash
./build.sh multiarch test all
```

### 普通 FPK 打包

```bash
./build.sh multiarch package all
```

### 普通构建产物校验

```bash
./build.sh multiarch verify all
```

上述校验入口针对普通构建输出目录。

对于独立构建和发布归档产物，
请使用对应的完整性校验文件及 `verify-fpk.sh`。

## 构建环境设计

```mermaid
flowchart TD
    A["Debian 12 / 13 AMD64 Host"] --> B["AMD64 Bookworm chroot"]
    A --> C["ARM64 Bookworm chroot"]

    B -->|"Native"| D["AMD64 Runtime"]
    C -->|"QEMU"| E["ARM64 Runtime"]

    F["Verified Upstream Source"] --> B
    F --> C

    G["TrguiNG EE Web Assets"] --> H["FPK x86"]
    G --> I["FPK arm"]

    D --> H
    E --> I

    H --> J["ELF / RPC / SHA256"]
    I --> J

    J --> K["Release Archive"]
```

### ABI 兼容性策略

为避免较新发行版生成的二进制依赖过高版本 GLIBC，
核心统一以 Debian 12 Bookworm 为构建兼容性基线。

非 GLIBC 运行依赖由构建工具收集至应用 lib 目录。

通过相对 RPATH/RUNPATH 加载应用内置库，
避免依赖目标系统安装相同版本的全部第三方库。

系统 GLIBC 及动态链接器仍由目标系统提供。

### 多架构隔离

AMD64 与 ARM64 使用独立编译环境及构建产物目录。

所有目标 ELF 文件均需通过架构校验，
避免将 AMD64 二进制或动态库混入 ARM64 安装包。

fnpack 工具本身的运行架构与 FPK 的目标架构
应分别进行管理。

### 构建目录

| 项目 | AMD64 | ARM64 |
| :--- | :--- | :--- |
| Chroot | chroot/bookworm | chroot/bookworm-arm64 |
| Build | build/transmission-bookworm | build/arm64 |
| Runtime | runtime | runtime/arm64 |
| Staging | staging-bookworm | staging/arm64 |
| Package | package/transmission-ee | package-work/arm64/transmission-ee |
| Output | output | output/arm |

AMD64 保留原有构建目录以兼容旧版工程。

独立构建模式进一步隔离两个目标架构的完整工作区。

## 版本管理

运行：

```bash
./build.sh version
```

版本管理中心支持：

- 查看当前核心及 Web 组件版本。
- 检查上游 Release。
- 更新 Transmission 源码。
- 更新 TrguiNG EE Web 资源。
- 更新 fnpack 工具配置。
- 管理 FPK 修订版本。
- 校验组件 SHA256。
- 备份及回滚版本配置。
- 执行独立版本构建。

项目主要版本配置保存在：

```text
versions.env
```

当前 RC6 主要版本配置：

```ini
TRANSMISSION_VERSION=4.1.4
TRGUING_VERSION=v1.5.1-ee
PACKAGE_VERSION=4.1.4-5
FNPACK_VERSION=1.3.3
DEBIAN_SUITE=bookworm
RELEASE_CHANNEL=candidate
```

完整配置及哈希以仓库中的 `versions.env` 为准。

验证版本配置：

```bash
./build.sh validate-version
```

上游资源更新后应重新验证 SHA256，
并重新执行核心编译及回归测试。

不能仅修改 manifest 版本号后直接将旧二进制
作为新版核心发布。

---

## 独立构建

独立构建使用已提交的 Git Commit 作为源码快照，
为每个目标架构创建独立工作区。

构建前要求 Git 工作区干净，
并准备通过校验的上游源码及 fnpack 工具。

检查工作区：

```bash
git status --short

./build.sh validate-version
```

### 双架构独立构建

```bash
JOBS=4 ./build.sh rebuild-all
```

### 单架构独立构建

```bash
JOBS=4 ./build.sh rebuild-arch amd64
```

```bash
JOBS=4 ./build.sh rebuild-arch arm64
```

独立构建结果保存至：

```text
output/multiarch-builds/
```

只有选定架构完成构建及测试后才会生成：

```text
.build-complete
```

构建工作区会保留，便于后续排查。

清理工作区前必须确认相关 chroot 挂载已经解除。

独立构建能够降低旧缓存及跨架构文件混用风险，
但不等同于严格的可复现构建。

### 独立构建流程

```mermaid
flowchart TD
    A["Clean Git Workspace"] --> B["Fixed Git Commit"]
    B --> C["Verify Sources and fnpack"]

    C --> D["AMD64 Isolated Workspace"]
    C --> E["ARM64 Isolated Workspace"]

    D --> F["Native Build"]
    E --> G["QEMU Build"]

    F --> H["RPC and ELF Test"]
    G --> I["RPC and ELF Test"]

    H --> J["AMD64 FPK"]
    I --> K["ARM64 FPK"]

    J --> L["Build Reports"]
    K --> L

    L --> M["SHA256SUMS"]
    M --> N["Release Archive"]
```

## 发布管理

双架构构建成功后执行：

```bash
./build.sh release-all BUILD_DIRECTORY
```

例如：

```bash
./build.sh release-all \
    output/multiarch-builds/实际构建目录
```

归档工具验证：

- 双架构构建完成标记。
- 构建报告及目标架构。
- Git Commit 一致性。
- Transmission 版本一致性。
- TrguiNG EE 版本一致性。
- fnpack 版本一致性。
- FPK 版本一致性。
- RPC 与 ELF 测试结果。
- SHA256 文件完整性。

### 发布目录

```text
release/
└── transmission-ee_4.1.4-5/
    ├── transmission-ee_4.1.4-5_x86.fpk
    ├── transmission-ee_4.1.4-5_arm.fpk
    ├── SHA256SUMS
    ├── build-info-amd64.json
    ├── build-info-arm64.json
    ├── build-amd64.log
    ├── build-arm64.log
    ├── versions.env
    ├── README.md
    ├── CHANGELOG.md
    └── locks/
        ├── amd64/
        └── arm64/
```

### 发布归档校验

```bash
cd release/transmission-ee_4.1.4-5

sha256sum -c SHA256SUMS
```

当前 `verify-fpk.sh` 需要独立的 `.sha256` 文件。

如归档中只有统一的 SHA256SUMS，
可在统一校验通过后执行：

```bash
sha256sum -c SHA256SUMS && (
    for F in *.fpk; do
        sha256sum "$F" > "$F.sha256"
    done
)
```

返回项目根目录：

```bash
cd ../..

./scripts/verify-fpk.sh \
    release/transmission-ee_4.1.4-5/transmission-ee_4.1.4-5_x86.fpk

./scripts/verify-fpk.sh \
    release/transmission-ee_4.1.4-5/transmission-ee_4.1.4-5_arm.fpk
```

发布归档不会自动上传 GitHub Release。

### 构建来源追踪

每个架构对应一个 JSON 构建报告，记录：

- 目标架构。
- 构建宿主架构。
- Native / QEMU 模式。
- Git Commit。
- Transmission 版本。
- TrguiNG EE 版本。
- fnpack 版本。
- FPK 版本。
- 安装包大小。
- SHA256。
- 构建耗时。
- 构建完成时间。
- RPC 测试结果。
- ELF 测试结果。
- 签名状态。
- 真机测试状态。

真机验收结果应另外记录，
不能仅凭构建报告判断实际设备兼容性。

---

## RC6 实测构建报告

测试日期：2026-12-03

构建提交：

```text
ef90aec6531224e10462dd208d03f16c5c4fb7a7
```

候选版本标签：

[v4.1.4-5-rc6](https://github.com/xiaoxya/Transmission-EE-fnOS/tree/v4.1.4-5-rc6)

### 构建性能

| 项目 | AMD64 | ARM64 |
| :--- | ---: | ---: |
| 构建方式 | Native | QEMU |
| 构建耗时 | 230 秒 | 1794 秒 |
| 耗时换算 | 3m 50s | 29m 54s |
| FPK 字节数 | 16,504,255 | 15,588,327 |
| FPK 大小 | 15.74 MiB | 14.87 MiB |
| ELF 校验 | PASS | PASS |
| RPC 回归测试 | PASS | PASS |
| SHA256 校验 | PASS | PASS |

上述为 RC6 独立构建流程实际测量数据，
不是所有硬件平台的通用性能指标。

ARM64 QEMU 构建约为 AMD64 原生构建耗时的 7.8 倍。

### 构建耗时对比

```text
AMD64 Native   230s  ████
ARM64 QEMU    1794s  ███████████████████████████████
```

### 自动化 RPC 测试

| 项目 | AMD64 | ARM64 |
| :--- | :---: | :---: |
| HTTP 401 认证保护 | PASS | PASS |
| Web HTML | PASS | PASS |
| Web 静态资源 | PASS | PASS |
| RPC Session ID | PASS | PASS |
| session-get | PASS | PASS |
| torrent-get | PASS | PASS |
| session-stats | PASS | PASS |
| group-get | PASS | PASS |
| 优雅退出 | PASS | PASS |
| 配置保存 | PASS | PASS |

核心版本：4.1.4 (a6d907d9ea)

RPC Version：19

RPC SemVer：6.0.1

### AMD64 飞牛真机基础测试

| 项目 | 实测结果 |
| :--- | :--- |
| FPK 版本 | 4.1.4-5 |
| CPU 架构 | x86_64 |
| Linux Kernel | 6.18.18.c1274-trim |
| GLIBC | 2.36 |
| Python | 3.11.2 |
| Transmission 核心 | 正常启动 |
| 动态库 | 无缺失 |
| 应用用户 | 非 root |
| RPC 认证 | HTTP 401 |
| BT TCP / UDP 监听 | 正常 |
| IPv4 / IPv6 监听 | 正常 |
| 自定义配置保留 | 通过 |
| 升级备份完整性 | 3 / 3 |
| 安装包 Manifest 校验标识 | 一致 |

AMD64 已完成真实设备安装及基础运行验收。

RC6 完整下载、做种、任务恢复及备份实际恢复测试
尚未全部形成最终验收记录。

ARM64 真机安装及运行仍待验证。

### RC6 归档 SHA256

AMD64：

```text
2bc327bb6618f0175c5730df62ef48663463823c35474be18ad743867551b130
```

ARM64：

```text
21e67012b09e7d4e60717874502b05b765f4adacd3c21aff9851ab29eeb258bc
```

以上校验值对应 RC6 实际归档构建批次，
不保证其他时间重新构建的 FPK 具有相同哈希值。

## 真机运行检查

以下命令通过 SSH 在目标飞牛设备执行。

### 系统兼容性检查

```bash
uname -m

uname -r

getconf GNU_LIBC_VERSION

python3 --version
```

### 已安装版本

```bash
grep -E \
'^(appname|version|platform|display_name|checksum)[[:space:]]*=' \
/var/apps/transmission-ee/manifest
```

### Transmission 核心版本

```bash
/var/apps/transmission-ee/target/bin/transmission-daemon --version
```

### 动态库检查

```bash
ldd /var/apps/transmission-ee/target/bin/transmission-daemon
```

输出中不应出现 `not found`。

### 服务进程

```bash
ps -eo user:24,pid,ppid,args |
    grep -E 'transmission-daemon|log-writer.py' |
    grep -v grep
```

应用服务应由独立应用用户运行。

### 网络端口

```bash
ss -lntup | grep -i transmission
```

### 应用占用空间

```bash
du -shL /var/apps/transmission-ee/target
```

### RPC 认证检查

以默认 RPC 端口为例：

```bash
curl -s -o /dev/null \
    -w 'HTTP Status: %{http_code}\n' \
    http://127.0.0.1:9091/transmission/web/
```

启用认证时，未提供凭据的访问预期返回 HTTP 401。

如果安装时修改了端口，请使用实际配置的端口。

---

## 项目目录

```text
Transmission-EE-fnOS/
├── build.sh
├── versions.env
├── README.md
├── CHANGELOG.md
├── docs/
│   └── images/
├── scripts/
│   ├── architecture.sh
│   ├── setup-env.sh
│   ├── setup-multiarch.sh
│   ├── setup-arm64-deps.sh
│   ├── setup-fnpack.sh
│   ├── build-core.sh
│   ├── build-arm64-core.sh
│   ├── build-web.sh
│   ├── collect-libs.sh
│   ├── collect-arm64-libs.sh
│   ├── validate-elf.py
│   ├── test-rpc.py
│   ├── test-architecture.sh
│   ├── test-arm64-runtime.sh
│   ├── test-arm64-rpc.sh
│   ├── package-original.sh
│   ├── package-arm64.sh
│   ├── prepare-arm64-package.sh
│   ├── multiarch-build.sh
│   ├── multiarch-ui.py
│   ├── version-manager.py
│   ├── version-ui.py
│   ├── build-isolated-multiarch.sh
│   ├── verify-fpk.sh
│   ├── normalize-fpk.py
│   └── release-multiarch.sh
├── package/
│   └── transmission-ee/
│       ├── manifest
│       ├── app/
│       ├── cmd/
│       ├── config/
│       └── wizard/
├── locks/
├── tools/
├── sources/
├── chroot/
├── runtime/
├── build/
├── staging/
├── package-work/
├── output/
└── release/
```

以上为主要工程目录示意。

部分目录由构建流程生成，不属于 Git 跟踪文件。

## 命令索引

### 基础管理

| 命令 | 说明 |
| :--- | :--- |
| `./build.sh setup` | 准备构建环境 |
| `./build.sh download` | 下载并校验上游资源 |
| `./build.sh core` | 编译 AMD64 核心 |
| `./build.sh web` | 集成 Web 资源 |
| `./build.sh test` | 基础静态检查 |
| `./build.sh rpc-test` | RPC 回归测试 |
| `./build.sh package` | 普通 FPK 打包 |
| `./build.sh all` | AMD64 完整构建 |
| `./build.sh status` | 查看工程状态 |

### 版本管理

| 命令 | 说明 |
| :--- | :--- |
| `./build.sh version` | 交互式版本管理 |
| `./build.sh update` | 版本更新入口 |
| `./build.sh rollback` | 版本配置回滚 |
| `./build.sh validate-version` | 校验版本及源码资源 |

### 多架构管理

| 命令 | 说明 |
| :--- | :--- |
| `./build.sh architecture` | Rich 多架构管理中心 |
| `./build.sh multiarch status all` | 查看双架构状态 |
| `./build.sh multiarch setup all` | 准备双架构环境 |
| `./build.sh multiarch core all` | 编译双架构核心 |
| `./build.sh multiarch test all` | 双架构回归测试 |
| `./build.sh multiarch package all` | 双架构普通打包 |
| `./build.sh multiarch verify all` | 普通 FPK 校验 |
| `./build.sh multiarch all all` | 双架构普通完整构建 |

### 独立构建与发布

| 命令 | 说明 |
| :--- | :--- |
| `./build.sh rebuild-all` | 双架构独立构建 |
| `./build.sh rebuild-arch amd64` | AMD64 独立构建 |
| `./build.sh rebuild-arch arm64` | ARM64 独立构建 |
| `./build.sh release-all DIR` | 双架构发布归档 |
| `./scripts/verify-fpk.sh FILE` | 单个 FPK 校验 |

### 构建参数

| 环境变量 | 用途 |
| :--- | :--- |
| JOBS | 编译并行任务数 |
| FNPACK_FILE | 指定本地 fnpack 文件 |

其他参数及内部构建选项以当前脚本实现为准。

## 常见问题

### 为什么采用 Debian 12 构建环境？

较新系统的编译结果可能依赖较高版本 GLIBC。

使用 Debian 12 作为 ABI 兼容性基线，
有助于避免目标 fnOS 无法加载二进制的问题。

### ARM64 为什么比 AMD64 编译慢？

当前 AMD64 宿主通过 QEMU 模拟 ARM64 环境。

模拟执行存在额外开销，属于预期现象。

ARM64 原生构建宿主支持仍在开发计划中。

### 为什么需要打包动态库？

减少应用对目标系统第三方动态库版本的依赖，
提高部署一致性。

GLIBC 与动态链接器仍使用目标系统提供的版本。

### 为什么打开 Web 返回 HTTP 401？

HTTP 401 表示 RPC 请求需要认证。

请使用安装向导设置的用户名和密码登录。

### 为什么 FPK 校验提示缺少 SHA256 文件？

普通验证脚本需要与 FPK 同名的 `.sha256` 文件。

独立发布目录默认使用统一 SHA256SUMS。

请先校验 SHA256SUMS，再生成独立校验文件，
或者参照发布管理章节执行验证。

### 为什么 multiarch verify all 找不到 FPK？

该命令默认检查普通构建输出目录。

独立构建及发布归档使用不同目录，
需要直接指定实际 FPK 路径。

### 为什么日志提示 queue.json 不存在？

核心尚未生成下载队列文件时可能出现该日志。

应结合实际任务状态及后续文件生成情况判断。

RC6 真机的后续升级备份已包含 queue.json。

不要自行创建格式未知的空队列文件。

### 为什么应用目录大小显示为 0？

`/var/apps/transmission-ee/target` 可能是符号链接。

使用：

```bash
du -shL /var/apps/transmission-ee/target
```

即可跟随链接检查实际应用目录大小。

### 是否支持可复现构建？

项目包含确定性 FPK 归档的实验性工具。

但完整双架构源码到安装包的可复现构建
以及严格的 APT 依赖版本锁定尚未完成。

目前不应将独立构建等同于可复现构建。

### 是否支持 ARM64 飞牛设备？

ARM64 安装包已完成构建、模拟运行及 RPC 测试。

但实际飞牛系统对 ARM 平台标识、应用生命周期、
目标设备 ABI 等方面的兼容性仍需真机验证。

### 是否提供正式签名安装包？

当前提供的是未签名开发候选版本构建能力。

正式签名及完整许可证审核尚未完成。

---

## 开发路线

### RC5 — 组件版本管理

- [x] 上游组件版本管理。
- [x] 版本配置备份及回滚。
- [x] Rich 彩色版本管理中心。
- [x] 独立版本构建。

### RC6 — 多架构构建

- [x] 统一架构识别。
- [x] ARM64 QEMU 构建环境。
- [x] 双架构核心及运行库构建。
- [x] 双架构 FPK 打包。
- [x] ELF 自动化检查。
- [x] 多架构 Rich 管理中心。
- [x] Git Commit 独立构建。
- [x] 双架构发布归档。
- [x] AMD64 真机基础验证。
- [x] GitHub main 合并。
- [ ] AMD64 完整业务验收。
- [ ] ARM64 真机验收。

### RC7 — 工程质量优化计划

- [ ] 统一版本管理与架构管理入口。
- [ ] 构建缓存有效性及来源检查。
- [ ] 全局构建互斥机制。
- [ ] 生命周期日志管理优化。
- [ ] 构建产物路径自动识别。
- [ ] 统一 SHA256 校验机制。
- [ ] 发布目录整体校验。
- [ ] 双架构可复现构建。
- [ ] 严格依赖版本锁定。
- [ ] ARM64 原生构建宿主。
- [ ] GitHub Actions 自动化构建。
- [ ] 自动发布报告及版本说明。
- [ ] 正式签名及许可证审核。

## 版本发布记录

| 版本标签 | 主要功能 |
| :--- | :--- |
| v4.1.4-3-rc3 | 独立构建环境及产物比较 |
| v4.1.4-3-rc4 | 确定性 FPK 归档实验 |
| v4.1.4-3-rc4.1 | 工程文档完善 |
| v4.1.4-4-rc1 | 新版候选基线 |
| v4.1.4-4-rc5 | 组件版本管理及 Rich UI |
| v4.1.4-5-rc6 | 多架构独立构建及发布归档 |

详细版本记录请查看 [CHANGELOG.md](CHANGELOG.md)。

## 界面截图

项目计划提供以下实际运行截图：

| 截图 | 内容 |
| :--- | :--- |
| Web Dashboard | TrguiNG EE 下载管理界面 |
| Install Wizard | 飞牛安装向导 |
| Config Wizard | 应用配置向导 |
| Version Manager | Rich 组件版本管理中心 |
| Multiarch Manager | Rich 多架构管理中心 |
| fnOS App Center | 飞牛应用中心 |

截图资源保存至 [docs/images](docs/images/)。

尚未添加实际截图时，不引用不存在的图片资源。

## 贡献与问题反馈

欢迎通过 GitHub Issues 提交问题。

建议反馈时提供：

- fnOS 版本。
- CPU 架构。
- FPK 版本。
- GLIBC 版本。
- Python 版本。
- 问题复现步骤。
- 相关运行日志或构建日志。

请删除日志中的密码、认证令牌、私有 Tracker 地址
以及其他敏感信息。

### 开发原则

- 优先保持上游核心的独立性。
- 不随意修改核心业务代码。
- 组件更新必须通过来源及完整性校验。
- 不允许不同架构的 ELF 文件混用。
- 发布产物必须具有可追踪的源码提交。
- 用户配置与下载数据应受到保护。
- 已验证能力与待验证能力应明确区分。
- 不将未经真机验证的安装包标记为稳定版。

## 许可证与致谢

本项目是 Transmission 与 TrguiNG EE 的
飞牛应用适配及构建集成工程，并非上游官方发行版本。

Transmission、TrguiNG EE、第三方动态库及相关组件
的版权和许可证分别归其原始项目及权利人所有。

当前工程包含部分上游及运行库许可证材料。

完整许可证合规审核、源码提供义务评估及正式签名
仍需在正式对外发行前完成。

请参阅对应上游项目的许可证及发布说明。

### 致谢

- [Transmission](https://github.com/transmission/transmission)
- [TrguiNG EE](https://github.com/ManuZhu0728/TrguiNG)
- 飞牛 fnOS
- [Debian](https://www.debian.org/)
- [QEMU](https://www.qemu.org/)
- [Python Rich](https://github.com/Textualize/rich)

---

<div align="center">

**Transmission EE for fnOS**

Maintained by **Miaoist**

Native FPK · Multi-Architecture · Engineering First

</div>

## 当前测试构建：4.1.4-8

- Transmission：4.1.4
- TrguiNG：v1.5.1-ee
- 支持架构：AMD64 / ARM64
- 构建类型：RC7.1 本地测试版本
- 飞牛 OS 实机安装兼容性仍待验证
- 自动崩溃恢复保持关闭

### 4.1.4-9 fnOS compatibility hotfix

- Support native fnOS package data root permissions.
- Support upgrades from legacy Transmission EE runtimes.
- Preserve lifecycle locking and private transaction records.
- Keep automatic recovery disabled.
- Native fnOS acceptance remains pending.
