"""编译带「股票」页签的 KuroCat，装到这台电脑上。要用 Anaconda 的 Python 运行。

    python kurocat_custom/build.py              取官方源码 → 打补丁 → 编译，产物放进 kurocat_custom/dist/
    python kurocat_custom/build.py install      关掉小猫，备份官方的 KuroCat.exe，换上编出来的
    python kurocat_custom/build.py restore      换回官方版

换上去、换回来（还有备份放在哪儿）都是 kurocat.py 里的 swap_exe 做的；pet.py --install-kurocat 也会优先装这里编出来的那一份。
源码、依赖和中间文件放在 E:\\kurocat-build（--build-dir 可改），几个 GB，不放进项目里。
C++ 编译器用的是免安装的一份（E:\\tools\\msvc-portable\\msvc，--msvc 可改）：不改系统、不需要管理员权限。
补丁改了什么见 patch.py。官方发布流程也是 npm run tauri -- build --no-bundle，这里和它一致。
这台电脑上编译一遍大约 10 分钟（前端几十秒，Rust 9 分钟）。
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJECT))

import patch  # noqa: E402

TAG = patch.TAG
REPO_URL = "https://github.com/qianyiai/KuroCat.git"
DIST = HERE / "dist"             # 编出来的 KuroCat.exe 和 BUILD.txt（大小、SHA-256）放这儿


def log(text):
    print(text, flush=True)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run(cmd, cwd, env=None):
    log("$ " + " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=str(cwd), env=env, check=True)


# ---------- 源码 ----------
def proxies():
    """系统里设置的代理（这台电脑上是 Clash），git 和 cargo 下载时用。"""
    out = {}
    for scheme, url in urllib.request.getproxies().items():
        if scheme in ("http", "https") and url:
            out[scheme + "_proxy"] = out[scheme.upper() + "_PROXY"] = url
    return out


def ensure_source(build_dir):
    repo = build_dir / "repo"
    if not (repo / ".git").exists():
        build_dir.mkdir(parents=True, exist_ok=True)
        log("下载 KuroCat %s 的源码…" % TAG)
        git = ["git", "-c", "http.proxy=%s" % proxies().get("https_proxy", "")]
        run(git + ["clone", "--depth", "1", "--branch", TAG, REPO_URL, "repo"], cwd=build_dir)
    return repo


def prepare(repo):
    """恢复成官方原样，再打补丁（这样反复运行也是对的）。"""
    run(["git", "checkout", "--", "."], cwd=repo)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()
    patch.apply(repo)
    return commit


# ---------- 编译器 ----------
def base_path():
    """编译时用的 PATH：系统目录，加上 Node 和 Rust，再加上编译器自己的目录。
    故意不带 Git Bash 的 usr\\bin，那里有一个和微软同名的 link.exe。"""
    root = os.environ.get("SystemRoot", r"C:\Windows")
    parts = [root + p for p in (r"\System32", "", r"\System32\Wbem", r"\System32\WindowsPowerShell\v1.0")]
    for exe in ("node.exe", "cargo.exe"):
        found = shutil.which(exe)
        if found:
            parts.append(str(Path(found).parent))
    return os.pathsep.join(dict.fromkeys(parts))


def toolchain_env(msvc):
    """按下载脚本生成的 setup_x64.bat 摆好环境变量（PATH、INCLUDE、LIB 等），再补上 Rust 和资源编译器要的几个。"""
    setup = msvc / "setup_x64.bat"
    if not setup.exists():
        raise SystemExit("没找到免安装的编译器：%s\n按 README 里的说明先下载，或者用 --msvc 指出它的 msvc 目录。" % setup)
    env = dict(os.environ)
    values = {"PATH": base_path()}
    for line in setup.read_text().splitlines():
        if line.startswith("set ") and "=" in line:
            name, value = line[4:].split("=", 1)
            value = value.replace("%~dp0", str(msvc) + os.sep)
            for key, done in list(values.items()):
                value = value.replace("%%%s%%" % key, done)
            values[name] = value
    env.update(values)
    env["VCINSTALLDIR"] = str(msvc / "VC") + os.sep
    env["WindowsSdkDir"] = str(msvc / "Windows Kits" / "10") + os.sep
    sdk_bin = Path(env["WindowsSdkDir"]) / "bin" / env["WindowsSDKVersion"].rstrip("\\") / "x64"
    env["WindowsSdkVerBinPath"] = str(sdk_bin) + os.sep
    if (sdk_bin / "rc.exe").exists():
        env["RC"] = str(sdk_bin / "rc.exe")            # 资源编译器，Tauri 打图标和清单要用
    return env


# ---------- 三个动作 ----------
def build(args):
    repo = ensure_source(Path(args.build_dir))
    commit = prepare(repo)
    if not (repo / "node_modules").exists():
        run(["npm.cmd", "ci"], cwd=repo)
    env = toolchain_env(Path(args.msvc))
    env.update(proxies())
    run(["npm.cmd", "run", "tauri", "--", "build", "--no-bundle"], cwd=repo, env=env)
    exe = repo / "src-tauri" / "target" / "release" / "KuroCat.exe"
    if not exe.exists():
        raise SystemExit("编译结束了，但没找到 %s" % exe)
    DIST.mkdir(exist_ok=True)
    shutil.copy2(exe, DIST / "KuroCat.exe")
    (DIST / "BUILD.txt").write_text(
        "KuroCat %s + 股票页签\n源码: %s (%s)\n大小: %d 字节\nSHA-256: %s\n编译时间: %s\n" % (
            TAG, commit, REPO_URL, (DIST / "KuroCat.exe").stat().st_size, sha256(DIST / "KuroCat.exe"),
            time.strftime("%Y-%m-%d %H:%M:%S")), encoding="utf-8")
    log("编好了：%s（%d 字节）\nSHA-256 %s\n装到电脑上：python kurocat_custom/build.py install" % (
        DIST / "KuroCat.exe", (DIST / "KuroCat.exe").stat().st_size, sha256(DIST / "KuroCat.exe")))


# ---------- 后两个动作 ----------
def install(args=None):
    """装到这台电脑上。没装过 KuroCat 的话 kurocat.install 会先走一遍官方安装包，再换成这一份。"""
    import kurocat
    if not (DIST / "KuroCat.exe").exists():
        raise SystemExit("还没有编译出来的 KuroCat.exe，先运行：python kurocat_custom/build.py")
    raise SystemExit(0 if kurocat.install(log) else 1)


def restore(args=None):
    """换回官方版：官方的那一份是 install 时留在 KuroCat.exe 旁边的。"""
    import kurocat
    backup = Path(kurocat.OFFICIAL_BACKUP)
    if not backup.exists():
        raise SystemExit("没找到备份：%s（没有被换过，或者备份被删了）" % backup)
    try:
        kurocat.swap_exe(backup)
    except OSError as e:
        raise SystemExit(str(e))
    kurocat.launch()
    log("已换回官方的 KuroCat %s。备份文件还留在 %s" % (TAG, backup))


def main():
    ap = argparse.ArgumentParser(description="编译带「股票」页签的 KuroCat")
    ap.add_argument("action", nargs="?", choices=("build", "install", "restore"), default="build")
    ap.add_argument("--build-dir", default="E:/kurocat-build", help="放源码和中间文件的目录")
    ap.add_argument("--msvc", default="E:/tools/msvc-portable/msvc", help="免安装的 C++ 编译器目录")
    args = ap.parse_args()
    {"build": build, "install": install, "restore": restore}[args.action](args)


if __name__ == "__main__":
    main()
