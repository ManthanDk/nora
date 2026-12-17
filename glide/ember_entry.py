"""Start point of the installed Ember (PyInstaller). Two jobs in one program:
`Ember.exe`            opens the orb and panel;
`Ember.exe --freefall` runs the Freefall command line, which is how Ember starts her local brain."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "--freefall":
    sys.argv = ["freefall"] + sys.argv[2:]
    from freefall.cli import main

    raise SystemExit(main())

import ember_web

ember_web.main()
