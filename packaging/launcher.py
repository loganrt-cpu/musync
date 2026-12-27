import sys

while True:
    try:
        from musync.app import main

        break
    except ImportError as error:
        from musync import blocked

        if not blocked.handle(error):
            sys.exit(1)

sys.exit(main())
