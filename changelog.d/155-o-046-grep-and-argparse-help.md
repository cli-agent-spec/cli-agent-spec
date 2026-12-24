### Fixed

- REQ-O-046's CI script passes `--` to `grep` before the flag it looks for, so a flag that `--help` lists is found; without it `grep` read the flag as its own option, so a flag `grep` doesn't know, such as `--dry-run`, was reported missing, and one it does know, such as `--version`, could pass unchecked (#155)
- `research/argparse.md` no longer calls help on stdout correct: argparse prints `--help` to stdout by default, which is right in a TTY only, and in a non-TTY a CLI routes it itself, as REQ-F-048 requires. Its summary counts now match its own table: 5 native, 6 partial, 22 missing instead of 6, 7, 20 (#155)
