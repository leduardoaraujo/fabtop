"""Entry point for the standalone fabtop.exe built by PyInstaller (see packaging/build_exe.py).

`fabtop.exe --check-bundle` tests the packaging: it loads the SQL driver and connects to a closed
local port. An error from the driver itself means the driver is inside the exe and loads.
"""

import sys


def check_bundle() -> None:
    import mssql_python

    try:
        mssql_python.connect("Server=tcp:127.0.0.1,1;Encrypt=no", timeout=5)
    except mssql_python.Error as e:
        print(f"bundle ok: the SQL driver loads ({type(e).__name__})")
        return
    sys.exit("bundle check: expected a connection error from the SQL driver")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-bundle"]:
        check_bundle()
    else:
        from fabtop.cli import main

        main()
