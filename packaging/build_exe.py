"""Build dist/fabtop.exe: one file with Python and every dependency inside, for machines without Python.

usage: pip install . pyinstaller && python packaging/build_exe.py
"""

from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

import mssql_python
import PyInstaller.__main__

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# mssql-python finds its compiled bindings by listing its own folder, and loads the ODBC driver
# from mssql_python_odbc / mssql_py_core by name. PyInstaller sees neither, so add them by hand.
package_dir = Path(mssql_python.__file__).parent
bindings = glob.glob(str(package_dir / "ddbc_bindings.*.pyd")) + glob.glob(str(package_dir / "ddbc_bindings.*.so"))
if not bindings:
    sys.exit(f"no ddbc_bindings binary in {package_dir}")

args = [
    str(HERE / "fabtop_exe.py"),
    "--name", "fabtop",
    "--onefile",
    "--console",
    "--noconfirm",
    "--clean",
    "--distpath", str(ROOT / "dist"),
    "--workpath", str(ROOT / "build" / "pyinstaller"),
    "--specpath", str(ROOT / "build" / "pyinstaller"),
    "--collect-data", "fabtop",
    "--collect-all", "mssql_python",
    "--collect-all", "mssql_python_odbc",
    "--collect-all", "mssql_py_core",
]
for path in bindings:
    args += ["--add-binary", f"{path}{os.pathsep}mssql_python"]

PyInstaller.__main__.run(args)
