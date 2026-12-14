#!/bin/bash
# folder-bind helper：开机时按 rules.json 恢复全部绑定挂载
RULES="/etc/folder-bind.rules.json"
[ -f "$RULES" ] || exit 0

# 等待 /vol1 与 /vol00 就绪
for i in $(seq 1 180); do
    mountpoint -q /vol1 2>/dev/null && break
    sleep 2
done

python3 - "$RULES" <<'PY'
import sys, json, os, subprocess
rules = json.load(open(sys.argv[1], encoding="utf-8"))
for r in rules:
    src, dst = r.get("src",""), r.get("dst","")
    if not src or not dst or not os.path.isdir(src):
        continue
    # 等待源目录出现（外接盘可能较慢）
    for _ in range(90):
        if os.path.isdir(src): break
        import time; time.sleep(2)
    os.makedirs(dst, exist_ok=True)
    # mountpoint 精确判断：findmnt --target 会返回父卷导致误判已挂载
    rc = subprocess.run("mountpoint -q '%s' 2>/dev/null" % dst,
                        shell=True, capture_output=True, text=True)
    if rc.returncode == 0:
        continue  # 该目录本身已是挂载点，跳过
    subprocess.run("mount --bind '%s' '%s'" % (src, dst), shell=True)
    subprocess.run("mount --make-private '%s'" % dst, shell=True)
PY
exit 0
