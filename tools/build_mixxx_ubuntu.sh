#!/usr/bin/env bash
# 在 Ubuntu / Debian 上下載 Mixxx 2.5.6、套用 k-means DJ 的 patch、編譯。
#
# 用法（在 kmeans-dj 專案資料夾裡執行）：
#     bash tools/build_mixxx_ubuntu.sh            # 原始碼放在 ~/mixxx-kmeans
#     bash tools/build_mixxx_ubuntu.sh ~/src/mixxx
#
# 環境變數：
#     SKIP_DEPS=1   不安裝相依套件（已經裝過時）
#     BUILD=0       只下載、套 patch、設定，不編譯
#     JOBS=4        平行編譯數（預設 = CPU 核心數）
#
# 編譯選項和在 Ubuntu 24.04 上實際測試成功的一樣。關掉的功能（Engine DJ 匯出、
# 網路廣播、黑膠控制、筆電電量顯示、實驗性 QML 介面）都和這個專案無關，關掉可以少裝
# 套件、少下載東西、編譯快一點。
set -euo pipefail

MIXXX_VERSION=2.5.6
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATCH="$PROJECT_DIR/mixxx-patch/kmeans-dj-bridge.patch"
DEST="${1:-$HOME/mixxx-kmeans}"
JOBS="${JOBS:-$(nproc)}"

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

[ -f "$PATCH" ] || { echo "找不到 patch：$PATCH" >&2; exit 1; }

step "下載 Mixxx $MIXXX_VERSION 原始碼到 $DEST"
if [ -d "$DEST/.git" ]; then
    echo "已經下載過，沿用。"
else
    git clone --depth 1 --branch "$MIXXX_VERSION" https://github.com/mixxxdj/mixxx.git "$DEST"
fi
cd "$DEST"

step "套用 k-means DJ patch"
if git apply --check "$PATCH" 2>/dev/null; then
    git apply "$PATCH"
    echo "已套用。"
elif git apply --reverse --check "$PATCH" 2>/dev/null; then
    echo "這個 patch 已經套用過了。"
else
    echo "patch 套不上去：可能套過舊版的 patch。先執行下面兩行還原，再重跑這個腳本：" >&2
    echo "    cd $DEST && git checkout -- . && git clean -fd src/kmeansdj" >&2
    exit 1
fi

if [ "${SKIP_DEPS:-0}" != "1" ]; then
    step "安裝編譯用的相依套件（會要求 sudo 密碼）"
    tools/debian_buildenv.sh setup
fi

step "設定編譯（CMake）"
cmake -S . -B build -G Ninja \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DBUILD_TESTING=OFF -DBUILD_BENCH=OFF \
    -DENGINEPRIME=OFF -DBROADCAST=OFF -DVINYLCONTROL=OFF -DBATTERY=OFF \
    -DQML=OFF -DKEYFINDER=OFF

if [ "${BUILD:-1}" = "0" ]; then
    echo "BUILD=0：只設定不編譯。"
    exit 0
fi

step "編譯（$JOBS 個平行工作；第一次大約 20～60 分鐘）"
cmake --build build --target mixxx -j "$JOBS"

step "完成"
echo "執行改過的 Mixxx："
echo "    $DEST/build/mixxx --developer"
echo "日誌裡應該會看到：KmeansDjBridge listening for commands on 127.0.0.1: 9101"
