# fnOS 工具与插件

飞牛 NAS（fnOS）相关的自用脚本与第三方应用集合。

## 目录

| 子目录 | 说明 |
|---|---|
| [`folder-bind/`](folder-bind/) | **挂载外接存储** — 带图形界面的第三方应用，把外接硬盘整盘或某个文件夹挂载到飞牛「我的文件」，支持自定义名称、开机自动恢复。含源码，安装包见 GitHub Releases（最新 v1.1.5）。 |
| [`tailscale-guard/`](tailscale-guard/) | **Tailscale 看门狗** — 探测局域网哨兵设备在线状态，自动启停 Tailscale，支持网页配置、生效时段与阈值防抖。含源码，安装包见 GitHub Releases（最新 v1.1.7）。 |
| [`docs/`](docs/) | 实战文档与复盘。 |

## 实战复盘

- **[从硬盘坏道隔离，到 PVE 直通 fnOS 的完整流程](docs/bad-sector-to-fnos-guide.md)** — 一次真实故障的全过程：机械盘坏道导致 fnOS 卡在「等待存储池就绪」无法开机，经过应急恢复开机、精确定位坏道、只读召回数据、全盘扫描、分区位移屏蔽坏道、PVE 整控直通接回、fnOS 挂载进「我的文件」，并由此催生 `folder-bind` 应用。含每一步的命令、参数取值、踩坑记录与经验教训。

## 说明

- 各子目录各自独立，包含自己的源码、README 与 `build.sh`；安装包不入库，仅随 GitHub Release 发布。
- 发版统一在 Actions 页手动触发（**Run workflow**），版本号自动依次递增，详见 `.github/workflows/` 下各应用工作流。
- 插件基于 fnOS 的 `fnpack` 打包约定（`build.sh` 可在任意 Linux 环境复现），详情见各子目录 README。
