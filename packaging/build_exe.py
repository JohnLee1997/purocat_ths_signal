"""把信号助手打包成 exe，拼出一份安装目录（installer.nsis 拿它做安装包）。用 Anaconda 的 Python 运行。

    python packaging/build_exe.py        PyInstaller 打包 pet.py → 组装 packaging/release/信号助手/

装出来的目录里有什么：
  KuroCat股票版.exe + _internal/  主程序（网页那两份文件 web/ 打在包里；数据、配置、日志写在 exe 旁边的 data/、config.ini）
  config.ini                   配置模板（没有的话第一次运行会自己写）
  kurocat_custom/dist/         编好的 KuroCat（带「股票」页签、托盘名「KuroCat股票版」），第一次运行会问一声装上它

要用哪个 Python 打：从源码跑用的 Anaconda 会把几百 MB 的 MKL 拖进去，装出来的包有 800 MB；
用一个干净环境（pip 装的 numpy、PyQt5）打只有 140 MB 上下：
  C:\\ProgramData\\anaconda3\\python.exe -m venv E:\\tools\\pyi-venv
  E:\\tools\\pyi-venv\\Scripts\\python.exe -m pip install pyinstaller pyqt5 numpy
  E:\\tools\\pyi-venv\\Scripts\\python.exe packaging\\build_exe.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
NAME = "KuroCat股票版"
ICON = HERE / "KuroCat股票版.ico"
RELEASE = HERE / "release" / NAME


def extra_binaries():
    """用从 Anaconda 派生的 venv 打包时，_ctypes 链的 ffi-8.dll 在基础环境的 Library\\bin 里，得一起打进去
    （干净的第方 Python 没有这个目录，就什么都不带）。"""
    base = Path(sys.base_prefix) / "Library" / "bin"
    out = []
    for name in ("ffi-8.dll", "ffi-7.dll", "ffi.dll", "libffi-8.dll", "libffi-7.dll"):
        found = base / name
        if found.exists():
            out += ["--add-binary", str(found) + os.pathsep + "."]
    return out


def main():
    if not ICON.exists():
        raise SystemExit("没有图标：%s" % ICON)
    dist = PROJECT / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    build = PROJECT / "build"
    if build.exists():
        shutil.rmtree(build)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
                    "--name", NAME, "--icon", str(ICON),
                    "--add-data", str(PROJECT / "web") + os.pathsep + "web"]
                   + extra_binaries()
                   + [str(PROJECT / "pet.py")], cwd=str(PROJECT), check=True)
    if RELEASE.exists():
        shutil.rmtree(RELEASE.parent)
    RELEASE.mkdir(parents=True)
    for item in (dist / NAME).iterdir():
        shutil.copy2(item, RELEASE / item.name) if item.is_file() else shutil.copytree(item, RELEASE / item.name)
    shutil.copy2(PROJECT / "config.ini", RELEASE / "config.ini")
    cat = RELEASE / "kurocat_custom" / "dist"
    cat.mkdir(parents=True)
    for item in (PROJECT / "kurocat_custom" / "dist").iterdir():
        shutil.copy2(item, cat / item.name)
    total = sum(f.stat().st_size for f in RELEASE.rglob("*") if f.is_file())
    print("组装好了：%s（%d 个文件，%.0f MB）" % (RELEASE, sum(1 for f in RELEASE.rglob("*") if f.is_file()), total / 1e6))


if __name__ == "__main__":
    main()
