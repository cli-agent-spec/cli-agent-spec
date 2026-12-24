### Fixed

- REQ-O-046's CI script passes `--` to `grep` before the flag it looks for, so a flag that `--help` lists is found; without it `grep` read the flag as its own option, exited `2`, and the script reported every documented flag as missing (#155)
