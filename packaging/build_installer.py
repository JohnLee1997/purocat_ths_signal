"""编译安装包（packaging/installer.nsi）。要先跑过 packaging/build_exe.py（组装出 release/KuroCat股票版/）。

    python packaging/build_installer.py            找 makensis（PATH 里，或者 E:\\tools\\nsis\\nsis-3.10\\）编安装包
    python packaging/build_installer.py --nsis D:\\nsis\\makensis.exe    指定 makensis 在哪儿

产物：packaging/KuroCat股票版-安装包.exe。NSIS 3 从 https://nsis.sourceforge.io 下载（免安装的 zip 解开就能用）。
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "KuroCat股票版"
GUESSES = [r"E:\tools\nsis\nsis-3.10\makensis.exe", r"E:\tools\nsis\makensis.exe"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nsis", help="makensis.exe 在哪儿（不指定就在 PATH 和几个常见位置里找）")
    args = ap.parse_args()
    makensis = args.nsis or shutil.which("makensis") or next((p for p in GUESSES if os.path.exists(p)), None)
    if not makensis:
        raise SystemExit("没找到 makensis（NSIS 3）：从 https://nsis.sourceforge.io 下载免安装版，"
                         "解开后用 --nsis 指出 makensis.exe 在哪儿")
    if not (HERE / "release" / NAME / (NAME + ".exe")).exists():
        raise SystemExit("还没有打好的 exe：先在项目目录里运行 python packaging/build_exe.py")
    subprocess.run([makensis, "/INPUTCHARSET", "UTF8", "installer.nsi"], cwd=str(HERE), check=True)
    out = HERE / (NAME + "-安装包.exe")
    print("安装包：%s（%.1f MB）" % (out, out.stat().st_size / 1e6))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
