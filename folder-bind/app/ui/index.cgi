#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""folder-bind CGI 后端：枚举外接盘、浏览目录、管理绑定挂载规则。"""
import os, sys, json, subprocess, urllib.parse, re

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

CONF = "/etc/folder-bind.conf"          # 每行: SRC=...\tDST=...\tMODE=disk|folder
RULES = "/etc/folder-bind.rules.json"   # 规则列表 JSON
MOUNT_ROOT = "/vol1/1000"

def _write(data):
    """所有输出统一走 buffer 层，避免 text/buffer 两层缓冲顺序颠倒。"""
    if isinstance(data, str):
        data = data.encode("utf-8")
    sys.stdout.buffer.write(data)

def out(obj, ctype="application/json; charset=utf-8"):
    _write("Content-Type: %s\r\n\r\n" % ctype)
    _write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.buffer.flush()
    sys.exit(0)

def err(msg):
    out({"ok": False, "error": str(msg)})

def body_params():
    data = sys.stdin.read()
    return {k: v[0].strip() for k, v in urllib.parse.parse_qs(data, keep_blank_values=True).items()}

def query_params():
    qs = os.environ.get("QUERY_STRING", "")
    return {k: v[0] for k, v in urllib.parse.parse_qs(qs, keep_blank_values=True).items()}

def run(cmd):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:
        return 1, "", str(e)

def load_rules():
    try:
        with open(RULES, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def save_rules(rules):
    tmp = RULES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)
    os.replace(tmp, RULES)

# ---- 枚举外接设备（/vol00 下 fnOS 已识别的外置分区） ----
def api_devices():
    devices = []
    vol00 = "/vol00"
    try:
        names = sorted(os.listdir(vol00))
    except Exception:
        names = []
    for name in names:
        path = os.path.join(vol00, name)
        if not os.path.isdir(path):
            continue
        # 排除隐藏/系统目录
        if name.startswith('.'):
            continue
        rc, src, _ = run("findmnt -n -o SOURCE --target '%s' 2>/dev/null" % path)
        rc2, fstype, _ = run("findmnt -n -o FSTYPE --target '%s' 2>/dev/null" % path)
        rc3, size, _ = run("df -h --output=size --total '%s' 2>/dev/null | tail -1 | tr -d ' '" % path)
        is_mounted = os.path.ismount(path)
        devices.append({
            "name": name,
            "path": path,
            "source": src.strip() if rc == 0 else "",
            "fstype": fstype.strip() if rc2 == 0 else "",
            "size": size.strip() if rc3 == 0 else "",
            "mounted": is_mounted,
        })
    out({"ok": True, "devices": devices})

# ---- 浏览目录 ----
def api_browse():
    q = query_params()
    path = q.get("path", "/vol00")
    if not path.startswith("/"):
        err("非法路径")
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        out({"ok": True, "path": path, "entries": [], "error": "目录不存在或不可读"})
    entries = []
    try:
        for name in sorted(os.listdir(path)):
            if name.startswith('.'):
                continue
            full = os.path.join(path, name)
            try:
                isdir = os.path.isdir(full)
                size = "" if isdir else os.path.getsize(full)
            except Exception:
                isdir, size = False, ""
            entries.append({"name": name, "path": full, "isdir": isdir, "size": size})
    except Exception as e:
        out({"ok": True, "path": path, "entries": [], "error": str(e)})
    parent = os.path.dirname(path) if path != "/" else "/"
    out({"ok": True, "path": path, "parent": parent, "entries": entries})

# ---- 当前挂载规则 + 状态 ----
def api_state():
    rules = load_rules()
    for r in rules:
        dst = r.get("dst", "")
        # findmnt --target 会返回父卷(如 /vol1)，必须确认挂载点就是 dst 本身
        rc2 = run("mountpoint -q '%s'" % dst) if dst else (1, "", "")
        is_mounted = (rc2[0] == 0)
        rc, src, _ = run("findmnt -n -o SOURCE --target '%s' 2>/dev/null" % dst)
        r["mounted"] = is_mounted
        r["current_source"] = src.strip() if is_mounted and rc == 0 else ""
    out({"ok": True, "rules": rules})

# ---- 保存一条规则并执行挂载 ----
def api_apply():
    p = body_params()
    src = p.get("src", "").strip()
    name = p.get("name", "").strip()
    mode = p.get("mode", "folder").strip()  # disk | folder
    if not src or not src.startswith("/"):
        err("源路径非法")
    if not os.path.isdir(src):
        err("源目录不存在或不可读: " + src)
    if not name:
        name = os.path.basename(src.rstrip("/")) or "外接盘"
    # 清理目标名：只保留安全字符
    name = re.sub(r'[^\w\u4e00-\u9fff\- ]', '_', name).strip()
    if not name:
        name = "外接盘"
    dst = os.path.join(MOUNT_ROOT, name)
    rules = load_rules()
    # 若同名目标已存在规则，更新它；否则追加
    found = False
    for r in rules:
        if r.get("dst") == dst:
            r.update({"src": src, "dst": dst, "name": name, "mode": mode})
            found = True
            break
    if not found:
        rules.append({"src": src, "dst": dst, "name": name, "mode": mode})
    save_rules(rules)

    # 写 helper 所需的单条活动配置（保持向后兼容 /etc/folder-bind.conf）
    with open("/etc/folder-bind.conf", "w", encoding="utf-8") as f:
        f.write("SRC=%s\nDST=%s\n" % (repr(src), repr(dst)))

    # 立即挂载：若该目标本身已是挂载点先卸载（mountpoint 精确判断）
    mrc, _, _ = run("mountpoint -q '%s' 2>/dev/null" % dst)
    if mrc == 0:
        run("umount -l '%s' 2>/dev/null" % dst)
    os.makedirs(dst, exist_ok=True)
    rc, so, se = run("mount --bind '%s' '%s' 2>&1" % (src, dst))
    if rc != 0:
        err("挂载失败: " + (so + se).strip())
    run("mount --make-private '%s' 2>/dev/null" % dst)
    # 确保开机服务已启用并运行
    run("systemctl enable folder-bind.service >/dev/null 2>&1")
    run("systemctl restart folder-bind.service >/dev/null 2>&1")
    out({"ok": True, "dst": dst, "name": name})

# ---- 卸载一条规则（不删数据，不删规则） ----
def api_unmount():
    p = body_params()
    dst = p.get("dst", "").strip()
    if not dst or not dst.startswith(MOUNT_ROOT):
        err("非法目标")
    rc, so, se = run("umount -l '%s' 2>&1" % dst)
    # 同步 systemd：停掉服务（服务会尝试重挂，故仅当无规则时停用）
    out({"ok": True})

# ---- 删除一条规则 ----
def api_remove():
    p = body_params()
    dst = p.get("dst", "").strip()
    if not dst or not dst.startswith(MOUNT_ROOT + "/"):
        err("非法目标")
    rules = load_rules()
    rules = [r for r in rules if r.get("dst") != dst]
    save_rules(rules)
    run("umount -l '%s' 2>/dev/null" % dst)
    # 删除本应用创建的空挂载点目录。安全约束：
    #   1) 仅限 /vol1/1000 的直接子目录（禁止深层路径，避免误删用户目录）
    #   2) 必须先确认已不是挂载点（umount -l 后 mountpoint 立即失效）
    #   3) 用 rmdir 只删空目录；若目录里有文件则保留，绝不递归删除
    dir_removed = False
    sub = dst[len(MOUNT_ROOT) + 1:]
    if sub and "/" not in sub and os.path.isdir(dst):
        mrc, _, _ = run("mountpoint -q '%s' 2>/dev/null" % dst)
        if mrc != 0:
            rc, _, _ = run("rmdir '%s' 2>/dev/null" % dst)
            dir_removed = (rc == 0)
    out({"ok": True, "dir_removed": dir_removed})

# ---- 路由 ----
qs = os.environ.get("QUERY_STRING", "")
uri = os.environ.get("REQUEST_URI", qs)
method = os.environ.get("REQUEST_METHOD", "GET")

# 从 REQUEST_URI 中取 index.cgi 之后的路径
rel = "/"
if "index.cgi" in uri:
    rel = uri.split("index.cgi", 1)[1].split("?", 1)[0]
if not rel:
    rel = "/"

api = rel.rstrip("/")
if api == "/api/devices":
    api_devices()
elif api == "/api/browse":
    api_browse()
elif api == "/api/state":
    api_state()
elif api == "/api/apply":
    if method != "POST": err("method not allowed")
    api_apply()
elif api == "/api/unmount":
    if method != "POST": err("method not allowed")
    api_unmount()
elif api == "/api/remove":
    if method != "POST": err("method not allowed")
    api_remove()
else:
    # 静态页面
    www = "/var/apps/folder-bind/target/ui/www"
    if not os.path.isdir(www):
        www = "/var/apps/folder-bind/ui/www"
    if not os.path.isdir(www):
        www = "/vol1/@appcenter/folder-bind/www"
    if rel in ("/", ""):
        rel = "/index.html"
    target = os.path.normpath(os.path.join(www, rel.lstrip("/")))
    if not target.startswith(www) or not os.path.isfile(target):
        _write("Content-Type: text/plain; charset=utf-8\r\n\r\n404 Not Found: %s" % rel)
        sys.stdout.buffer.flush()
        sys.exit(0)
    ext = os.path.splitext(target)[1]
    mime = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml"}.get(ext, "application/octet-stream")
    _write("Content-Type: %s\r\n\r\n" % mime)
    with open(target, "rb") as f:
        _write(f.read())
    sys.stdout.buffer.flush()
