"""The entry point of the frozen program (PyInstaller).

The same as «python -m meshfix_studio»: main() also handles the probe
child process of the 3D view («--foamview-probe»), because sys.executable
of a frozen program is the program itself.
"""

import os
import sys

os.environ.setdefault("QT_API", "pyside6")

if __name__ == "__main__":
    if sys.argv[1:2] == ["--foamview-probe"]:
        # The probe child process needs only foamview.level, not the
        # window and its imports (about 1 s for each probe).
        from foamview import level
        sys.exit(level.probe_main(sys.argv[2:]))
    from meshfix_studio.splash import start
    start(sys.argv)
