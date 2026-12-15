"""程序在哪儿：PyInstaller 打包成 exe 以后，可写的东西（data/ 数据目录、config.ini、日志、随包带着的 KuroCat）
要挨着 exe 放（安装目录）；从源码跑的时候，就挨着代码放（项目目录）。
"""
import os
import sys


def base_dir():
    """可写的根目录：exe 旁边，或者代码所在的项目目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))
