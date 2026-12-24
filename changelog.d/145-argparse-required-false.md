### Fixed

- The argparse examples in REQ-F-079 and §69 call `add_subparsers(dest="command", required=False)` and print root help with exit `0` when no command is given, as REQ-F-068 requires, instead of exiting `2` with `the following arguments are required: command` (#145)
