import sys

if sys.platform != "win32":
    sys.exit("Musync only runs on Windows.")

from .app import main

sys.exit(main())
