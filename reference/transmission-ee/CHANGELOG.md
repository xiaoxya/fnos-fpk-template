# Changelog

## 4.1.4-9

- Fix native fnOS data-root permission compatibility.
- Add legacy upgrade preparation without requiring RC7.1 modules.
- Preserve existing settings, tasks and lifecycle locks.
- Add cross-version upgrade regression tests.
- Keep automatic recovery disabled.

## [4.1.4-8] - 2026-12-07

### Changed

- FPK package version updated to 4.1.4-8.
- Rebuild AMD64 and ARM64 installation packages.
- Preserve the validated RC7.1 transaction and lifecycle code.

### Validation

- Native fnOS installation compatibility remains pending.
- Packages are intended for local testing.
- This version bump does not itself fix the installation error.



## 4.1.4-3

- 增加生命周期互斥锁
- 增加中文性能预设下拉菜单
- 增加临时下载目录管理模式
- 增加跨文件系统检测
- 增加旧临时目录非空保护
- 增强配置事务及回滚
- 增加备份数量限制
- 增加配置恢复维护工具
- 整合多模式构建入口

## 4.1.4-2

- 增加安装后配置向导
- 增加性能预设
- 增加 RPC 防暴力破解
- 增加日志轮转
- 增加配置备份
- 更换应用图标

## 4.1.4-1

- 首个飞牛原生 FPK
- Transmission 4.1.4
- TrguiNG v1.5.1-ee
- Debian 12 ABI 兼容构建
- 自定义端口及账户认证

## 4.1.4-4 RC5

### Added
- 交互式版本管理中心
- Transmission 上游版本检测
- TrguiNG EE 上游版本检测
- fnpack 版本及下载配置管理
- FPK 修订号自动管理
- 版本配置备份及历史恢复
- 独立无缓存构建
- Rich 彩色终端界面
- Debian 12/13 Rich 自动安装脚本

### Improved
- versions.env 与 manifest 自动同步
- SHA256 资源完整性检查
- 交互式操作与构建日志分离
- True Color 终端渲染
- 96 字符终端布局限制
- 独立构建产物归档

### Tested
- 版本管理菜单
- 彩色终端界面
- 上游版本检测
- 当前版本配置校验
- 4.1.4-4 独立 FPK 构建

### Pending
- 新版 FPK 真机安装验证
- fnpack 官方在线下载地址验证
- 新版上游组件升级回归测试

## 4.1.4-5 RC6

### Added
- AMD64 and ARM64 multi-architecture builds.
- ARM64 Debian 12 QEMU build environment.
- Architecture-specific runtime library collection.
- ELF architecture validation.
- Architecture-specific FPK manifests.
- Multi-architecture Rich build management center.
- Git commit based isolated builds.
- Dual-architecture release archiving.
- Build provenance reports and SHA256SUMS.

### Verified
- AMD64 native isolated build.
- ARM64 QEMU isolated build.
- RPC regression tests on both architectures.
- FPK architecture and SHA256 verification.
- Dual-architecture release source consistency.

### Pending
- fnOS native device validation for 4.1.4-5.
- ARM64 native build host support.
- Multi-architecture reproducibility tests.
- GitHub Actions build automation.
- Package signing and complete license review.
