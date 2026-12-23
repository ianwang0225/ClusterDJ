"""k-means DJ 插件安裝器。

一次做完：
  1. 把 mixxx-patch/kmeans-dj-bridge.patch 套到 Mixxx 原始碼（已經是這版就跳過）
  2. 編譯 Mixxx（只重編改到的檔案）
  3. 把後端、網頁和專用的 Python 環境裝到 mixxx.exe 旁邊的 kmeansdj 資料夾
  4. 把舊的分析快取搬到 Mixxx 的設定資料夾

裝好之後打開 Mixxx，後端會自動啟動；這個 kmeans-dj 資料夾可以刪掉
（原始碼在 GitHub 上，要開發時再 clone）。

用法（Windows 請直接雙擊 install-windows.bat）：
    python tools/install.py [--mixxx C:\\mixxx] [--yes] [--skip-build] ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATCH = ROOT / "mixxx-patch" / "kmeans-dj-bridge.patch"
PLUGIN_DIRS = ("backend", "frontend")
PLUGIN_FILES = ("requirements.txt",)
CACHES = ("energy_cache.json", "structure_cache.json", "genre_cache.json")
IS_WIN = os.name == "nt"


class InstallError(Exception):
    pass


# ---------------------------------------------------------------- 小工具

def say(text: str = "") -> None:
    print(text, flush=True)


def step(n: int, total: int, title: str) -> None:
    say()
    say(f"==== {n}/{total} {title} ====")


def run(cmd, cwd=None, check=True, capture=False, shell=False) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, cwd=cwd, shell=shell, text=True, encoding="utf-8", errors="replace",
                         stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.STDOUT if capture else None)
    if check and res.returncode != 0:
        shown = cmd if isinstance(cmd, str) else " ".join(str(c) for c in cmd)
        detail = f"\n{res.stdout.strip()}" if capture and res.stdout else ""
        raise InstallError(f"指令失敗（代碼 {res.returncode}）：{shown}{detail}")
    return res


def confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        say(f"{question} → 是（--yes）")
        return True
    try:
        answer = input(f"{question} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def file_hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:10]


def default_settings_dir() -> Path:
    if IS_WIN:
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Mixxx"
    return Path.home() / ".mixxx"


def mixxx_running() -> bool:
    if not IS_WIN:
        return False
    res = run(["tasklist", "/FI", "IMAGENAME eq mixxx.exe"], check=False, capture=True)
    return "mixxx.exe" in (res.stdout or "").lower()


# ---------------------------------------------------------------- 1. patch

def new_files_in_patch() -> list[str]:
    """patch 裡新增的檔案（還原時要一起拿掉）。"""
    files, prev = [], ""
    for line in PATCH.read_text(encoding="utf-8").splitlines():
        if line.startswith("+++ b/") and prev.startswith("--- /dev/null"):
            files.append(line[6:])
        prev = line
    return files


def apply_patch(mixxx: Path, base: str, assume_yes: bool) -> None:
    def git(*args, **kw):
        return run(["git", "-C", str(mixxx), *args], **kw)

    if not (mixxx / ".git").exists():
        raise InstallError(f"{mixxx} 不是 git 資料夾。請用 --mixxx 指定 Mixxx 原始碼的位置。")
    if git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False, capture=True).returncode:
        raise InstallError(f"Mixxx 原始碼裡找不到版本 {base}。用 --base 指定你 clone 的版本。")
    patch = str(PATCH)

    if git("apply", "--reverse", "--check", "--whitespace=nowarn", patch, check=False, capture=True).returncode == 0:
        say("Mixxx 原始碼已經是這一版 patch，不用再套。")
        return

    branch = git("symbolic-ref", "--quiet", "--short", "HEAD", check=False, capture=True).stdout.strip()
    dirty = git("status", "--porcelain", capture=True).stdout.rstrip()
    if dirty:
        say("Mixxx 原始碼裡有還沒 commit 的修改（多半是舊版 patch）：")
        for line in dirty.splitlines()[:30]:
            say(f"    {line}")
        if not confirm("要先把這些修改備份到 git stash，再套新版 patch 嗎？", assume_yes):
            raise InstallError("已取消。Mixxx 原始碼沒有被改動。")
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        git("stash", "push", "--include-untracked", "-m", f"kmeans-dj installer backup {stamp}")
        say("已備份（要找回來：在 Mixxx 資料夾執行 git stash list / git stash pop）。")

    if git("apply", "--check", "--whitespace=nowarn", patch, check=False, capture=True).returncode != 0:
        # 分支上 commit 過舊版 patch：先還原成基準版本，再整份套上新版
        say(f"把原始碼還原成 {base}，再套新版 patch …")
        git("restore", f"--source={base}", "--staged", "--worktree", "--", ".")
        for rel in new_files_in_patch():
            p = mixxx / rel
            if p.exists():
                p.unlink()
        res = git("apply", "--check", "--whitespace=nowarn", patch, check=False, capture=True)
        if res.returncode != 0:
            raise InstallError(f"patch 套不上去：\n{res.stdout}")
    git("apply", "--whitespace=nowarn", patch)
    say("patch 已套用。")

    if branch:
        git("add", "-A", "--", "CMakeLists.txt", "src", "res")
        if git("diff", "--cached", "--quiet", check=False).returncode != 0:
            git("commit", "-q", "-m", f"k-means DJ patch {file_hash(PATCH)}")
            say(f"已在分支 {branch} 上 commit。")


# ---------------------------------------------------------------- 2. 編譯

def find_vcvars() -> Path:
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = pf86 / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    roots = []
    if vswhere.exists():
        res = run([str(vswhere), "-latest", "-products", "*", "-property", "installationPath"],
                  check=False, capture=True)
        roots += [Path(line.strip()) for line in (res.stdout or "").splitlines() if line.strip()]
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    roots += sorted((pf / "Microsoft Visual Studio").glob("*/*"), reverse=True)
    for root in roots:
        vcvars = root / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
        if vcvars.exists():
            return vcvars
    raise InstallError("找不到 Visual Studio（vcvarsall.bat）。")


def build(build_dir: Path, vcvars_ver: str) -> None:
    if not (build_dir / "CMakeCache.txt").exists():
        raise InstallError(
            f"{build_dir} 還沒設定過。第一次請照 mixxx-patch/README.md 的步驟 3、4b 設定並編譯，"
            "之後就可以用這個安裝器。")
    if IS_WIN:
        vcvars = find_vcvars()
        tools = vcvars.parents[2] / "Tools" / "MSVC"
        if vcvars_ver and not list(tools.glob(f"{vcvars_ver}*")):
            raise InstallError(
                f"Visual Studio 裡沒有 MSVC {vcvars_ver} 工具組（Mixxx 2.5 的 Qt 需要它）。\n"
                "請在 Visual Studio Installer →「個別元件」勾選「MSVC v143 - VS 2022 C++ x64/x86 建置工具」。")
        say(f"Visual Studio：{vcvars.parents[3]}（工具組 {vcvars_ver}）")
        ver = f" -vcvars_ver={vcvars_ver}" if vcvars_ver else ""
        cmd = f'call "{vcvars}" x64{ver} >nul && cmake --build "{build_dir}" --target mixxx'
        run(cmd, shell=True)
    else:
        run(["cmake", "--build", str(build_dir), "--target", "mixxx", "-j", str(os.cpu_count() or 2)])
    exe = build_dir / ("mixxx.exe" if IS_WIN else "mixxx")
    if not exe.exists():
        raise InstallError(f"編譯結束了，但找不到 {exe}。")
    say(f"編譯完成：{exe}")


# ---------------------------------------------------------------- 3. 後端

def venv_python(env: Path) -> Path:
    return env / ("Scripts/python.exe" if IS_WIN else "bin/python3")


def install_plugin(build_dir: Path, base_python: str) -> Path:
    plugin = build_dir / "kmeansdj"
    plugin.mkdir(parents=True, exist_ok=True)
    env = plugin / "python"
    py = venv_python(env)
    if not py.exists():
        say(f"建立 Python 環境：{env}")
        run([base_python, "-m", "venv", str(env)])

    req = ROOT / "requirements.txt"
    marker = env / ".kmeansdj-requirements"
    want = file_hash(req)
    if not marker.exists() or marker.read_text().strip() != want:
        say("安裝 Python 套件（numpy、scipy、librosa…）；第一次要下載幾百 MB，請稍等。")
        run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "pip"])
        run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req)])
        marker.write_text(want)
    else:
        say("Python 套件已經是最新的。")

    # 程式碼整份換掉（Python 環境保留）
    for name in PLUGIN_DIRS:
        dst = plugin / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / name, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in PLUGIN_FILES:
        shutil.copy2(ROOT / name, plugin / name)
    (plugin / "VERSION.json").write_text(json.dumps({
        "patch": file_hash(PATCH),
        "installed": dt.datetime.now().isoformat(timespec="seconds"),
        "from": str(ROOT),
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    say("檢查後端能不能啟動 …")
    res = run([str(py), "-c", "import backend.server, librosa, onnxruntime; print('ok')"], cwd=plugin,
              check=False, capture=True)
    if res.returncode != 0 or "ok" not in res.stdout:
        raise InstallError(f"後端載入失敗：\n{res.stdout}")
    # 曲風用的聲音模型（約 18 MB）；下載失敗也沒關係，曲風分析會只用 MusicBrainz
    res = run([str(py), "-m", "backend.genre", "--download"], cwd=plugin, check=False, capture=True)
    if res.returncode == 0:
        say("曲風模型已就緒（Discogs-EffNet，授權 CC BY-NC-SA 4.0，非商業用途）。")
    else:
        say("曲風模型下載失敗，曲風分析會只用 MusicBrainz（網路）。之後再跑一次安裝器會重試。")
        say("    " + (res.stdout or "").strip().splitlines()[-1] if res.stdout else "")
    say(f"後端已安裝：{plugin}")
    return plugin


# ---------------------------------------------------------------- 4. 快取

def migrate_caches(settings: Path) -> None:
    dst_dir = settings / "kmeansdj"
    dst_dir.mkdir(parents=True, exist_ok=True)
    moved = False
    for name in CACHES:
        src = ROOT / name
        if not src.exists():
            continue
        dst = dst_dir / name
        try:
            old = json.loads(src.read_text(encoding="utf-8"))
            cur = json.loads(dst.read_text(encoding="utf-8")) if dst.exists() else {}
        except (OSError, ValueError) as e:
            say(f"略過 {name}：{e}")
            continue
        added = len(set(old) - set(cur))
        old.update(cur)  # 設定資料夾裡已經有的比較新
        dst.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        say(f"{name}：併入 {added} 筆 → {dst}")
        moved = True
    if not moved:
        say("沒有舊的分析快取要搬。")


# ---------------------------------------------------------------- 主程式

def main() -> int:
    ap = argparse.ArgumentParser(description="k-means DJ 插件安裝器")
    ap.add_argument("--mixxx", default=r"C:\mixxx" if IS_WIN else str(Path.home() / "mixxx-kmeans"),
                    help="Mixxx 原始碼資料夾（預設 C:\\mixxx）")
    ap.add_argument("--build-dir", help="編譯資料夾（預設 <mixxx>\\build\\kmeans）")
    ap.add_argument("--base", default="2.5.6", help="patch 的基準版本（預設 2.5.6）")
    ap.add_argument("--settings", help="Mixxx 設定資料夾（預設 %%LOCALAPPDATA%%\\Mixxx）")
    ap.add_argument("--python", default=sys.executable, help="建立插件 Python 環境用的 Python")
    ap.add_argument("--vcvars-ver", default="14.44", help="MSVC 工具組版本（預設 14.44）")
    ap.add_argument("--yes", action="store_true", help="所有問題都回答「是」")
    ap.add_argument("--skip-patch", action="store_true")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--skip-plugin", action="store_true")
    args = ap.parse_args()

    mixxx = Path(args.mixxx).resolve()
    build_dir = (Path(args.build_dir) if args.build_dir else mixxx / "build" / "kmeans").resolve()
    settings = (Path(args.settings) if args.settings else default_settings_dir()).resolve()
    say("k-means DJ 插件安裝器")
    say(f"  Mixxx 原始碼：{mixxx}")
    say(f"  編譯資料夾：  {build_dir}")
    say(f"  Mixxx 設定：  {settings}")
    try:
        if not PATCH.exists():
            raise InstallError(f"找不到 {PATCH}")
        if mixxx_running() and not args.skip_build:
            raise InstallError("Mixxx 還開著。請先關掉 Mixxx（後端會跟著關），再執行安裝器。")
        total = 4
        step(1, total, "套用 Mixxx patch")
        if args.skip_patch:
            say("略過（--skip-patch）")
        else:
            apply_patch(mixxx, args.base, args.yes)
        step(2, total, "編譯 Mixxx")
        if args.skip_build:
            say("略過（--skip-build）")
        else:
            build(build_dir, args.vcvars_ver if IS_WIN else "")
        step(3, total, "安裝後端")
        if args.skip_plugin:
            say("略過（--skip-plugin）")
        else:
            install_plugin(build_dir, args.python)
        step(4, total, "搬移分析快取")
        migrate_caches(settings)
    except InstallError as e:
        say()
        say(f"安裝失敗：{e}")
        return 1
    say()
    say("安裝完成！打開 Mixxx，後端會自動啟動：")
    say(f"    {build_dir / ('mixxx.exe' if IS_WIN else 'mixxx')}")
    say("3D 網頁：http://127.0.0.1:8000（或按 K-MEANS 面板上的「3D」）")
    say("這個 kmeans-dj 資料夾現在可以刪掉了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
