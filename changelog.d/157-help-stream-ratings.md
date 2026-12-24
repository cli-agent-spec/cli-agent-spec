### Comparison matrix: §3 rates help on stdout the same for every framework (#157)

argparse, Cobra and clap print an explicit `--help` to stdout with no TTY check, as Commander.js does, so all four are now `~` for §3: `✓` needs help on stderr in a non-TTY with no author work (REQ-F-048). Scores move from 23.7% to 23.0% (argparse, now #9 behind Click), 38.2% to 37.5% (Cobra) and 38.8% to 38.2% (clap). `research/clap.md` now says which error kinds go to stdout (`DisplayHelp`, `DisplayVersion`) and which to stderr (every other kind, help on missing arguments included).
