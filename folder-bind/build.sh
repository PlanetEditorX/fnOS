#!/bin/bash
# =============================================================================
# folder-bind 构建脚本
# 在 GitHub Actions 上复现 fnpack build --nosign 的产物结构：
#   1) app.tgz                    —— 应用程序主体（app/ 内容 + fnpack 约定的附加目录/配置）
#   2) folder-bind-<版本>.fpk     —— fnOS 应用中心安装包
# 用法：在 folder-bind 目录执行 bash build.sh
# =============================================================================
set -e

APP="folder-bind"
VER=$(sed -n 's/^version[[:space:]]*=[[:space:]]*//p' manifest | tr -d '[:space:]')
[ -n "$VER" ] || { echo "manifest 中未找到 version"; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# 1) 组装 app.tgz：app/ 内容 + fnpack 附加的空目录与 config 文件
mkdir -p "$TMP/app"
cp -a app/. "$TMP/app/"
mkdir -p "$TMP/app/server" "$TMP/app/www" "$TMP/app/config"
cp -a config/. "$TMP/app/config/"
chmod 600 "$TMP/app/config/resource"
tar czf app.tgz -C "$TMP/app" $(cd "$TMP/app" && ls -A)

# 2) fnpack 会把 app.tgz 的 md5 写入 manifest 的 checksum 字段
SUM=$(md5sum app.tgz | awk '{print $1}')
if grep -q '^checksum[[:space:]]*=' manifest; then
  sed -i "s/^checksum[[:space:]]*=.*/checksum              = $SUM/" manifest
else
  printf 'checksum              = %s\n' "$SUM" >> manifest
fi

# 3) 打包 fpk：manifest/图标/系统钩子脚本 + 上面的 app.tgz
mkdir -p "$TMP/pkg/wizard"
cp -a app.tgz manifest ICON.PNG ICON_256.PNG cmd config "$TMP/pkg/"
chmod 600 "$TMP/pkg/config/resource"
tar czf "${APP}-${VER}.fpk" -C "$TMP/pkg" app.tgz manifest ICON.PNG ICON_256.PNG cmd config wizard

echo "构建完成: ${APP}-${VER}.fpk"
