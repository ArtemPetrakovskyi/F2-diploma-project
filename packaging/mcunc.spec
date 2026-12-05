# PyInstaller: один каталог (onedir) з двома виконуваними файлами на спільних бібліотеках:
#   MCUncertainty.exe — Desktop GUI (без консолі); з аргументом --engine запускає Compute Engine;
#   mcunc.exe        — CLI (консоль): run / reproduce / validate / export / serve / info / plugin.
# Збирання: pyinstaller --noconfirm --clean packaging/mcunc.spec
# ruff: noqa
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

datas = []
for pkg in ("mcunc", "celpy", "lark", "protovalidate", "reportlab"):
    datas += collect_data_files(pkg)
for dist in ("mcunc", "protovalidate", "protobuf", "cel-python", "numpy", "scipy", "PySide6"):
    try:
        datas += copy_metadata(dist)
    except Exception:
        pass
hidden = (collect_submodules("mcunc") + collect_submodules("celpy") + collect_submodules("protovalidate")
          + collect_submodules("buf") + ["google.protobuf.json_format"])
excludes = ["tkinter", "matplotlib", "IPython", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
            "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtPdf"]


def analysis(script):
    return Analysis([script], pathex=["../src"], datas=datas, hiddenimports=hidden, excludes=excludes,
                    noarchive=False)


gui = analysis("mcunc_gui.py")
cli = analysis("mcunc_cli.py")
gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="MCUncertainty", console=False,
              icon="mcunc.ico", upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="mcunc", console=True, icon="mcunc.ico",
              upx=False)
coll = COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, upx=False, name="MCUncertainty")
