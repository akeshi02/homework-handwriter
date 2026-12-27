"""Builds dist/Homework Handwriter with PyInstaller. Run it from this folder:  python build.py"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "Homework Handwriter"
SKIP = """torch torchvision scipy skimage sklearn pandas tkinter PyQt5 PyQt6 PySide6 PySide2 shiboken6 IPython jupyter notebook onnxruntime networkx yaml
pymupdf.layout pymupdf4llm fitz webview.platforms.qt webview.platforms.gtk webview.platforms.cocoa webview.platforms.android""".split()

env = dict(os.environ)
conda = os.path.join(sys.prefix, "Library", "bin")  # conda keeps some of Python's own DLLs here; without them the program fails on other PCs
if os.path.isdir(conda):
    env["PATH"] = conda + os.pathsep + env["PATH"]

command = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", NAME,
    "--icon", os.path.join(HERE, "icon.ico"), "--paths", os.path.join(HERE, "engine"),
    "--distpath", os.path.join(HERE, "dist"), "--workpath", os.path.join(HERE, "build"), "--specpath", os.path.join(HERE, "build"),
    "--add-data", f"{os.path.join(HERE, 'ui')}{os.pathsep}ui",
    "--add-data", f"{os.path.join(HERE, 'engine', 'bank.json')}{os.pathsep}engine",
    "--add-data", f"{os.path.join(HERE, 'engine', 'pengpt')}{os.pathsep}engine/pengpt",
    "--collect-binaries", "pymupdf", "--collect-all", "clr_loader", "--collect-all", "pythonnet",
]
for module in ("readers", "writer", "symbols", "slips", "sheet", "paperlook", "matplotlib.textpath", "matplotlib.font_manager", "clr", "webview.platforms.winforms", "webview.platforms.edgechromium"):
    command += ["--hidden-import", module]
for module in SKIP:
    command += ["--exclude-module", module]

sys.exit(subprocess.run(command + [os.path.join(HERE, "app.py")], env=env).returncode)
