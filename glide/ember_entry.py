"""Start point of the installed Nora (PyInstaller). Two jobs in one program:
`Nora.exe`            opens the orb and panel;
`Nora.exe --freefall` runs the Freefall command line, which is how Nora starts her local brain."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "--freefall":
    sys.argv = ["freefall"] + sys.argv[2:]
    from freefall.cli import main

    raise SystemExit(main())

import ember_web

ember_web.main()
