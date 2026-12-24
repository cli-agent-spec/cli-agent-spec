### Fixed

- `guides/no-args-entry-point.md` no longer contradicts REQ-F-048: when stdout is not a TTY, the bare call's help goes to stderr and stdout carries only JSON, in the checklist and in the argparse, Click, clap and Cobra examples. `probe_cli()` and the "For AI Agents" table read the subcommands from stderr when stdout is JSON, and the clap example no longer uses `arg_required_else_help`, which exits `2` (#149)
