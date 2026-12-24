### Fixed

- REQ-C-032's `--help` criterion required help on stdout in every case, which contradicted REQ-F-048 (P0). It now refers to REQ-F-048 for where help goes and adds no new rule (#153)
- The agent examples that read `--help` or root help in §10, §21, §37, §47, §52, §73, §74 and §78 read stdout and stderr together, so they find the flags and commands of a CLI that follows REQ-F-048 and prints help on stderr in a pipe. §73's CI check also passes the flag to `grep` after `--`; without it `grep` read the flag as its own option and flags that exist were reported as missing (#153)
- §3, with its Commander.js example, and `challenges/checklist.md` say where help goes in a TTY and in a pipe, as REQ-F-048 does (#153)
