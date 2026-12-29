# 挂载外接存储（folder-bind）

一个飞牛 NAS（fnOS）第三方应用：用图形界面把外接硬盘整盘，或硬盘里的任意文件夹，绑定挂载到飞牛「我的文件」中，并支持开机自动恢复。

> 应用中心显示名：**挂载外接存储**
> 内部标识（不可改）：`folder-bind`
> 当前版本：**1.1.5**
>
> 本应用源于一次真实故障处置：一块有物理坏道的直通机械盘导致 fnOS 无法开机，数据召回并隔离坏道后，为把这块盘干净地挂进「我的文件」而开发。完整来龙去脉见 [实战复盘：从坏道隔离到 PVE 直通 fnOS](../docs/bad-sector-to-fnos-guide.md)。

## 功能

- **列出外接硬盘**：自动识别 `/vol00` 下 fnOS 已挂载的外置分区（文件系统、容量）。
- **浏览目录**：点进硬盘层层浏览，可返回上级，选择某个子文件夹。
- **两种挂载模式**：
  - 挂载整个硬盘
  - 挂载所选文件夹（bind mount 子目录，例如 `/vol00/WDC WD10SPZX-22Z10T0/备份`）
- **自定义挂载名**：可手动设置；未手动改过时，选整盘自动填硬盘名、选文件夹自动填文件夹名，跟随选择同步。
- **开机自动恢复**：基于 systemd 服务，重启后按保存的规则自动重新挂载。
- **规则管理**：查看所有挂载规则、状态与实际来源；支持「卸载」（取消挂载但保留规则）与「删除」（取消挂载并移除生成的空目录）。
- **安全**：不格式化、不改分区；只删空的挂载点目录，硬盘里的数据永不删除。

## 界面

打开桌面图标是一张网页，分四步：选择外接硬盘 → 浏览并选择文件夹 → 挂载设置（模式 + 源路径 + 显示名） → 已挂载规则表。

## 安装

从 [GitHub Releases](https://github.com/PlanetEditorX/fnOS/releases) 下载最新 `folder-bind-v<版本>` 中的 `.fpk` 资产（安装包不入库，仅随 Release 发布；当前最新 v1.1.5）。

在 fnOS 应用中心选择「本地安装 / 安装 FPK」，选中该文件安装即可。安装后应用以 root 权限运行（需要执行 mount）。

## 自动发版与从源码打包

发版由仓库根的 [`.github/workflows/folder-bind-build.yml`](../.github/workflows/folder-bind-build.yml) 负责：在 Actions 页手动点 **Run workflow**，会自动依次递增 `manifest` 版本号、构建 `.fpk`、打 `folder-bind-v<版本>` tag 并发布 Release。

本地打包只需在 `folder-bind` 目录执行：

```bash
bash build.sh        # 生成 app.tgz 与 folder-bind-<版本>.fpk，并回写 manifest 的 checksum
```

`build.sh` 复现了 fnOS 自带 `fnpack build --nosign` 的产物结构（也可在 fnOS 机器上直接执行 `fnpack build --nosign`）。目录结构遵循 fnpack 约定：

```
folder-bind/
├── manifest              # 应用清单（名称、版本、显示名）
├── ICON.PNG / ICON_256.PNG  # 应用图标（64 / 256）
├── build.sh              # 打包脚本（生成 app.tgz 与 .fpk）
├── app/
│   ├── helper.sh         # 开机恢复挂载的辅助脚本
│   └── ui/
│       ├── config        # UI 入口配置（标题、图标、CGI URL）
│       ├── index.cgi     # 后端：设备枚举、目录浏览、规则增删改、挂载操作
│       ├── images/       # UI 图标
│       └── www/index.html  # 前端页面
├── cmd/                  # 应用生命周期脚本（install/uninstall/main 等）
└── config/               # 权限与资源声明
```

## 实现要点

- 挂载用 `mount --bind`，并对挂载点 `make-private` 避免挂载传播导致卸载困难。
- 判断「是否已挂载」用 `mountpoint -q` 精确判断挂载点本身（不能用 `findmnt --target`，它对已卸载目录仍返回父卷，会误判）。
- CGI 输出统一走 `sys.stdout.buffer` 并显式 flush，避免文本层/二进制层混用导致 header 与 body 顺序颠倒（网关会解析成 bogus header，页面空白）。
- 安装脚本会建立根级 `ui` 软链：`/var/apps/folder-bind/ui -> target/ui`，fnOS 第三方 CGI 网关按 `<应用>/ui/index.cgi` 定位入口。
- 挂载名正则过滤单引号等危险字符，shell 命令统一用 `'%s'` 包裹，防止注入；空格安全。

## 配置与状态文件

| 路径 | 说明 |
|---|---|
| `/etc/folder-bind.rules.json` | 挂载规则列表（权威数据源） |
| `/etc/folder-bind.conf` | 单条活动配置（向后兼容） |
| `/usr/local/sbin/folder-bind-helper.sh` | 开机恢复脚本 |
| `/etc/systemd/system/folder-bind.service` | 开机自启服务 |

## 注意

本应用只负责把已有外接存储挂载进「我的文件」，不会改变磁盘本身的可靠性。若硬盘 SMART 出现坏道/待映射扇区增长，请仍将重要数据另外备份，不要只依赖这块盘。
