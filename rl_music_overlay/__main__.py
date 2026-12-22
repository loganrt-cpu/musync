import sys

if sys.platform != "win32":
    sys.exit("RL Music Overlay only runs on Windows.")

from .app import main

sys.exit(main())
