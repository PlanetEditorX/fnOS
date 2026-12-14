# 实战复盘：从硬盘坏道隔离，到 PVE 直通 fnOS 的完整流程

本文记录了一次真实故障处置的全过程：一块直通进飞牛 NAS（fnOS）的 1TB 机械硬盘出现物理坏道，导致 fnOS 卡在「等待存储池就绪」无法开机。处置路径为 **应急恢复开机 → 精确定位坏道 → 只读召回数据 → 全盘扫描 → 分区位移屏蔽坏道 → PVE 直通接回 → fnOS 挂载进「我的文件」**，并由此催生了本仓库的 [folder-bind](../folder-bind/) 应用。

> 涉及的主机
>
> | 角色 | 地址 | 说明 |
> |---|---|---|
> | PVE 宿主 | `192.168.1.166` | Proxmox VE 9.2.2，内核 7.0.2-6-pve |
> | fnOS 虚拟机 | `192.168.1.10` | PVE 上的 VM 104，64G 系统盘 + 256G 数据盘 + 直通 1TB 机械盘 |
>
> 故障盘：`WDC WD10SPZX-22Z10T0`，1TB，5400rpm 2.5 寸， Western Digital Blue Mobile（**SMR**），通电约 42436 小时（≈4.84 年）。

---

## 一、故障现象与根因

### 现象

`192.168.1.10`（fnOS）无法开机，控制台卡在：

```
Waiting for the storage pool to be ready
```

### 根因链

1. VM 104 通过 `hostpci1: 0000:00:17` **整控直通** Intel Alder Lake-S SATA 控制器，其上挂着那块 1TB 机械盘（唯一分区 `sda1`）。
2. 坏道位于 **sector 2056–2071（连续 16 扇区 / 8KB）**，恰好落在 `sda1` 起始 LBA 2048 之后的分区元数据区，覆盖了 **mdadm superblock 1.2（标准偏移 4096 字节）**。
3. 内核报 `Buffer I/O error on dev sda1, logical block 1` → 超级块读不出 → fnOS 存储池不就绪 → 开机卡死。
4. SMART 佐证：`Current_Pending_Sector=10`、`Raw_Read_Error_Rate` 曾跌破阈值、`ATA Error Count=20402`，且有多次 `auto reallocate failed`。

**关键认知**：`auto reallocate failed` 并非「备用扇区耗尽」（`Reallocated_Sector_Ct=0`，一个都没成功重映射过），而是 SMR 固件策略叠加物理损伤，连重映射都被拒绝。用 `dd` 向坏扇区写入返回 `Input/output error`、0 字节写入，确认是物理介质损伤，**不可修复**。

---

## 二、应急恢复开机（方案 A）

目标：先让 fnOS 起来，再从容处理硬盘。

```bash
# 1. 备份 VM 配置（可随时还原：cp 回 /etc/pve/qemu-server/104.conf）
cp /etc/pve/qemu-server/104.conf /root/104.conf.bak-20261214-1259

# 2. 关机 → 摘掉整控直通 → 开机
qm shutdown 104
qm set 104 --delete hostpci1
qm start 104
```

- iGPU 直通 `hostpci0: 0000:00:02.1` 保留，硬件转码不受影响。
- 结果：fnOS 正常启动，Web（5666）恢复 HTTP 200。

**两个经验**：

- TUI 里按 `Ctrl+C` 可以跳过「等待存储池就绪」的卡死界面。
- fnOS 的 Web 服务初始化需要 4–5 分钟，刚开机就测会得到 HTTP 000，别误判为故障；启动期 TUI 底部的 `permission refresh failed (error 4)` 也会在就绪后自愈。

---

## 三、精确定位坏道

摘掉直通后，硬盘回到宿主。为不中断 VM，可把 SATA 控制器从 `vfio-pci` 临时切回 `ahci`（重启后会自动被 vfio 重新接管）：

```bash
echo -n 0000:00:17.0 > /sys/bus/pci/drivers/vfio-pci/unbind
echo -n 0000:00:17.0 > /sys/bus/pci/drivers/ahci/bind
```

定位结论：

- GPT 分区，`sda1` 起始 LBA 2048，类型 GUID 为 **Linux RAID**（fnOS 用 md 组存储池）。
- 精确坏区：`sector 2056–2071`，落在 `sda1` 内偏移 4096–12287 字节，正好压住 mdadm superblock 1.2。
- 写入实测失败，确认为物理坏道。

> 工具坑：本机内核 7.0.2-6-pve 上 `badblocks` 会把设备块数误判成极少而报 `invalid starting block`，不可用；改用 `dd` 逐扇区探测。

---

## 四、数据召回（只读挂载，绕开坏道）

**核心洞察**：坏道虽然在 md 超级块上，但**没有触及文件系统本体**。通过搜索 btrfs 签名定位到 md 的数据偏移：

- 签名在 `@136380480` 与 `@203423808`（相差 64MiB，镜像布局）
- 反推出 md `data_offset = 136314880`（130 MiB）

于是用 offset loop 设备**只读**挂载，绕过坏掉的超级块：

```bash
losetup --offset 136314880 --read-only --find --show /dev/sda1
mount -o ro /dev/loop1 /mnt/recover
```

- btrfs UUID `61bb9350-…`，932G / 已用 305G，**全部可读，坏道零影响**。
- 全程坚持 `ro`：SMR 盘上做 btrfs CoW 删除会产生大量随机写，最容易诱发新坏道。
- 另起一个临时 HTTP 服务供人工浏览目录：`systemd-run --unit=recover-http python3 -m http.server 8080`。

用户确认这块盘只放下载/备份、数据不重要，但仍要求先看清内容。最终按用户勾选的规则用 `rsync` 拷出约 **117G**，并逐项校验（相册 2107、音乐 1534、直播 90、备份 122318 文件全部对账通过）；明确排除了 docker `overlay2`/`image` 缓存、已下线虚拟机的 PVE 备份等约 78% 的冗余数据。

---

## 五、全盘扫描与分区位移屏蔽坏道

### 全盘扫描

自写扫描器（分级 / 大块 / O_DIRECT，规避 `badblocks` 与页缓存问题）跑完全盘 916,153 MB，耗时约 3 小时：

- 共 **4 处坏区，合计 8.09 MiB**：`1.00–1.01 MB`、`729.59–729.67 MB`、`17930.46 MB(4KB)`、`37828–37836 MB(8MB)`。
- 最大坏区 LBA ≈ 77,488,135。
- 结论修正：并非「前段坏、后段好」，而是整盘缓慢退化；前段集中多半是元数据热点 + SMR 写放大所致。

### 分区位移方案（P1）

用户选定 **512 MiB 安全缓冲**（约为最大损伤宽度的 64 倍）。此前其余坏区都在 40GiB 以内，于是把新分区整体后移，**主动弃用前 40 GiB**：

```bash
sgdisk -b /root/sda-gpt-backup-20261214.bin /dev/sda   # 先备份原 GPT
sgdisk -d 1 /dev/sda
sgdisk -n 1:83886080:0 -t 1:fd00 /dev/sda             # 起点 sector 83,886,080 = 40 GiB
sgdisk -p /dev/sda
```

- 新 P1：起点 sector `83,886,080`（40 GiB），容量约 **891.5 GiB**，类型 `FD00`（Linux RAID）。
- 只建 **1 个分区**：坏区位置随机会使切分只降低方差、不改期望，反而多一个 md 超级块弱点。
- 验证：最大坏道 LBA `77,488,135 < 83,886,080`，**全部隔离在分区之外**；头尾读写测速正常。
- 记录 GPT 头指纹 `sha256=376adb09…d8166d1086`，用于日后确认 fnOS 是否又重分区。

---

## 六、PVE 直通接回 fnOS

```bash
qm shutdown 104 --timeout 60
qm set 104 --hostpci1 0000:00:17
qm start 104
```

- `sda` 从宿主消失，说明 vfio-pci 已接管。
- KVM 提示 `BAR dma-buf failed`、`Cannot reset device` 属 AHCI 直通常见警告，不影响使用。
- fnOS 起来后 Web 5666 恢复 200，这次**没有**再卡「等待存储池」——因为坏道已被隔离。

guest 内视图：

| 设备 | 容量 | 说明 |
|---|---|---|
| `sdb` | 64G | 系统 |
| `sda` | 256G | 主存储池（md0 → LVM → btrfs `/vol1`） |
| `sdc` | 931.5G | 那块机械盘；`sdc1` 891.5G，尚未挂载 |

---

## 七、fnOS 内的挂载与「我的文件」

### 为什么不走「创建存储空间」

fnOS 的「创建存储池 / 存储空间」向导会**整盘重新分区**（默认从 LBA 2048 起），正好会覆盖精心做的位移、踩回坏道。因此放弃该向导，改走「挂载为外接存储」。

### 步骤

```bash
# 1. 在隔离后的分区上建 ext4（fnOS 能识别）
mkfs.ext4 -F -L DATA -m 1 /dev/sdc1
# UUID = cd3d669a-4783-4bff-b95b-23959f6fadd4，GPT 指纹未变

# 2. 让 resmon 重新扫描磁盘信息（否则 UI 不显示"挂载"项）
systemctl restart resmon_service
```

- 之后在 UI 里把该盘挂载为外接存储，落到 `/vol00/WDC WD10SPZX-22Z10T0`。
- 用 `mount --bind` 把它接进「我的文件」：`/vol1/1000/DATA`（后按用户要求改名 `下载盘`），并 `chown 1000:1001`、`mount --make-private`（避免挂载传播导致卸载时 target is busy）。
- 开机自愈：最初用一次性 systemd unit 等待并恢复 bind；后来被本仓库的 [folder-bind](../folder-bind/) 应用统一接管。

### 由此产生的 folder-bind 应用

上面这套 bind 需求（整盘、或盘里某个文件夹，自定义名字，开机恢复）没有现成的 fnOS 应用满足——公开仓库 `ixuan789/fnos-automount` 只能挂整个分区、不支持子文件夹。于是用 fnOS 自带的 `fnpack` 打包工具做了带图形界面的 [folder-bind](../folder-bind/)，把「选择外接盘 / 浏览子目录 / 自定义挂载名 / 开机恢复 / 规则管理」全部做成网页操作。

---

## 八、经验教训清单

1. **坏道压在 md superblock 上会让 NAS 卡开机**，但文件系统本体可能完好——用 offset loop 只读挂载可绕过超级块救数据。
2. **SMR 盘损坏后不要抱侥幸**：`Reallocated=0` 说明固件连重映射都失败，坏道会扩散；物理坏道不可软件修复。
3. **只读是抢救铁律**：SMR + CoW 文件系统的写/删操作极易诱发新坏道。
4. **分区位移能屏蔽已知坏道**：弃用前 40GiB，512MiB 缓冲，验证最大坏道 LBA 小于新分区起点。
5. **别用 fnOS 的建池向导**：它会从 LBA 2048 重分区，覆盖位移成果；改用外接存储 + bind mount。
6. **判断 bind mount 是否挂载，用 `mountpoint -q`**，不要用 `findmnt --target` 看 SOURCE 非空——卸载后目录回落父卷，后者会误判成「仍挂载」。
7. **fnOS 第三方 CGI 应用**：输出 header 与 body 必须走同一个输出层并显式 flush，否则网关按 bogus header 解析导致页面空白；根级 `ui/` 需就位。
8. **不要对 fnOS 系统二进制跑 `--help` 试探**（如 `trim_http_cgi`）——它可能被当参数忽略而启动真实服务、覆盖 socket，导致整个 Web 502。
9. **改 fnOS 数据库前先看同表字段格式**：`entry.title` 存的是 JSON 字符串，必须带引号；一条非法 JSON 会让整个桌面 app 列表解析崩溃。
10. 这块盘只是被「隔离坏道后继续使用」，**并未变得可靠**：SMART 的 Pending 仍在增长，只适合放不重要的数据，并定期复查 SMART。

---

## 九、相关文件与产物

| 项目 | 位置 / 值 |
|---|---|
| VM 104 配置备份 | PVE `/root/104.conf.bak-20261214-1259` |
| 原 GPT 备份 | PVE `/root/sda-gpt-backup-20261214.bin` |
| 数据召回目录 | PVE `/root/recover-export/`（约 117G，校验通过） |
| 新分区 | `sdc1` = sector 83886080 起，891.5GiB，type FD00 |
| ext4 UUID | `cd3d669a-4783-4bff-b95b-23959f6fadd4` |
| fnOS 外接挂载点 | `/vol00/WDC WD10SPZX-22Z10T0` |
| 「我的文件」入口 | `/vol1/1000/下载盘` |
| 挂载管理应用 | [folder-bind](../folder-bind/)（本仓库子目录） |
