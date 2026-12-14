#!/bin/bash
# 从项目根目录执行：bash script/pack.sh
#
# 交付形态：**exe 与 payload/ 同级**，一起打进 zip。
# 不在 exe 里塞 payload —— 1.7 GB 的 onefile 每次启动都要解包到 %TEMP%，
# 既慢又要求等量空闲空间；现在 exe 只有九兆多，payload 直接当文件读。
#
# 构建在 `tmp/dist/` 里做，校验存在后再原子发布到 `releases/`：
# 同一个目录里既有 `NAME.exe` 又有 `NAME/`（打包目录）时，直接让 PyInstaller 写发布目录
# 会出现「刚建好的 exe 在 mv 时已经不在」的现象（原因未定，隔离构建目录即可绕开）。

set -e
cd "$(dirname "$0")/.."

# VERSION 文件是 CRLF：带上 \r 会让 exe 被建成含回车符的名字，必须剥掉
VERSION=$(tr -d "\r\n" < VERSION)
RELEASE_DIR=releases
BUILD_DIST=tmp/dist
NAME="IMHHW_Content_Restoration_Patch_Installer_${VERSION}"
BUNDLE="${RELEASE_DIR}/${NAME}"
ZIP="${RELEASE_DIR}/${NAME}.zip"

mkdir -p "$RELEASE_DIR"
rm -rf build "$BUILD_DIST" *.spec

# 1) 只打安装器逻辑（arcbuild / VERSION / icon），不带 payload
mamba run -n GalRev pyinstaller \
    --onefile \
    --noconfirm \
    --add-data "tool/arcbuild.py;." \
    --add-data "VERSION;." \
    --add-data "resource/icon.ico;." \
    --icon "resource/icon.ico" \
    --name "${NAME}" \
    --distpath "${BUILD_DIST}" \
    --clean \
    tool/install.py

test -f "${BUILD_DIST}/${NAME}.exe" \
    || { echo "构建失败：找不到 ${BUILD_DIST}/${NAME}.exe" >&2; exit 1; }

# 2) 发布：先清旧，再组装 exe + payload
rm -rf "${BUNDLE}" "${ZIP}"
mkdir -p "${BUNDLE}"
cp "${BUILD_DIST}/${NAME}.exe" "${BUNDLE}/${NAME}.exe"
cp -r payload "${BUNDLE}/payload"
test -f "${BUNDLE}/${NAME}.exe" && test -f "${BUNDLE}/payload/METADATA.json" \
    || { echo "组装失败：${BUNDLE} 内容不完整" >&2; exit 1; }

# 3) 打包发布件
mamba run -n GalRev python -m zipfile -c "${ZIP}" "${BUNDLE}"

echo
echo "发布件：${ZIP}"
du -sh "${BUNDLE}/payload" "${ZIP}" 2>/dev/null || true
