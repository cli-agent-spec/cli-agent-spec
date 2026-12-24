# Guide: The No-Args Entry Point

> **The principle:** A multi-command CLI must exit 0 and show its root help when invoked with no arguments. This is the agent's first-contact probe — every agent-compatibility feature is unreachable if the entry point fails.

Agents do not start with `--help`. They run the bare binary first. It is cheaper, faster, and tells them whether the tool is accessible before committing tokens to per-command discovery. A non-zero exit on that probe short-circuits the entire session. The agent logs a failure, may retry, and may give up — never reaching the `--schema` flag, the JSON output mode, or the structured error codes that the CLI author built.


---

## The Discovery Gap

A CLI can invest in advanced agent features and still be unreachable. The bare-invocation probe is the first thing an agent runs — if it fails, nothing else matters:

```
$ poly
usage: poly [-h] [--schema] [--output FORMAT] [--json] [-v] COMMAND ...
poly: error: the following arguments are required: COMMAND
exit code: 2
```

`poly` has `--schema`, `--output FORMAT`, and `--json` — none of it reachable. Contrast with:

```
$ polymarket
Polymarket CLI

Usage: polymarket [OPTIONS] <COMMAND>

Commands:
  markets  Interact with markets
  events   Interact with events
  clob     Interact with the CLOB
  wallet   Manage wallet and authentication
  ...

Options:
  -o, --output <OUTPUT>  [default: table] [possible values: table, json]
  -h, --help
```

`polymarket` has no `--schema` flag. Agents can still discover and use it because the entry point works.

Discovery layers are orthogonal. Both dimensions matter. The entry point is the prerequisite.

---

## The Two argparse Anti-Patterns

`add_subparsers()` defaults to `required=False`. On bare invocation, argparse returns silently with no output — the caller receives `Namespace(command=None)` and no error. This is itself a failure for agents, who expect a command list.

**Anti-pattern 1 — default: returns silently with no output**

```python
parser = argparse.ArgumentParser()
subparsers = parser.add_subparsers(dest="command")  # required=False by default
args = parser.parse_args()
# bare invocation: parse_args() returns Namespace(command=None), prints nothing
# calling args.func(args) here raises AttributeError — no set_defaults handler exists
```

Argparse prints nothing and returns to the caller. The agent receives no command list, no usage. If the dispatch code then calls `args.func(args)` without a registered default, the program crashes with `AttributeError`. Either way, discovery fails — silently or noisily, depending on the dispatch code, which is harder to diagnose than an explicit error.

**Anti-pattern 2 — explicit `required=True`: exits 2**

```python
parser = argparse.ArgumentParser()
subparsers = parser.add_subparsers(dest="command", required=True)
# bare invocation → exit 2, "the following arguments are required: command"
# (lowercase — argparse uses the dest value in the error message)
```

A deliberate choice to force users to provide a subcommand. Reasonable for human callers; fatal for agents. The non-zero exit causes the agent to classify the tool as broken before discovering a single command.

Both break the entry-point contract. The fix addresses both.

---

## The Fix for CLI Authors

The bare call prints the same help as `--help`, so it uses the same streams, the ones [REQ-F-048](../requirements/f-048-help-output-routing-to-stderr-in-non-tty-mode.md) sets:

| stdout is | Help text | stdout carries |
|-----------|-----------|----------------|
| A TTY | stdout | The help text |
| Not a TTY (pipe, file, agent) | stderr | One JSON object, nothing else |

An agent that parses stdout as JSON then never meets prose there, and the help is still one stream away. The examples print the smallest object REQ-F-048 allows; a CLI that emits the [response envelope](../schemas/response-envelope.md) adds its other fields. `schema_ref` names the command that prints the schema, so the tool must accept `--schema`.

### argparse

`required=False` alone silently does nothing: the default handler prints the help. Overriding `print_help()` routes it for the bare call and for `--help`, on the root and on every subcommand.

```python
import argparse, json, sys

class Parser(argparse.ArgumentParser):
    def print_help(self, file=None):
        if file is not None or sys.stdout.isatty():
            super().print_help(file)
            return
        super().print_help(sys.stderr)
        meta = {"help": True, "schema_ref": f"{self.prog} --schema"}
        print(json.dumps({"ok": True, "data": None, "meta": meta}))

parser = Parser(description="my-tool — brief description")
subparsers = parser.add_subparsers(dest="command", required=False)

# register subcommands here

def _root(args):
    parser.print_help()
    sys.exit(0)

parser.set_defaults(func=_root)

args = parser.parse_args()
args.func(args)
```

### Click

Click's `invoke_without_command=True` runs the group's body on the bare call. This covers the bare call only: Click's own `--help` still prints to stdout and needs the same routing.

```python
import json, sys
import click

@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx):
    if ctx.invoked_subcommand is None:
        is_tty = sys.stdout.isatty()
        click.echo(ctx.get_help(), err=not is_tty)
        if not is_tty:
            meta = {"help": True, "schema_ref": f"{ctx.command_path} --schema"}
            click.echo(json.dumps({"ok": True, "data": None, "meta": meta}))
        # exit 0 is implicit
```

### clap (Rust)

Make the subcommand an `Option` and print the help when it is `None`. Don't use `arg_required_else_help = true`: it prints the help to stderr and exits `2`. This covers the bare call only: clap's own `--help` still prints to stdout and needs the same routing.

```rust
use std::io::{self, IsTerminal};
use clap::{CommandFactory, Parser, Subcommand};

#[derive(Parser)]
struct Cli {
    #[command(subcommand)]
    command: Option<Commands>,
}

fn print_root_help() -> io::Result<()> {
    let mut cmd = Cli::command();
    if io::stdout().is_terminal() {
        return cmd.print_help();
    }
    eprint!("{}", cmd.render_help());
    println!(r#"{{"ok":true,"data":null,"meta":{{"help":true,"schema_ref":"{} --schema"}}}}"#, cmd.get_name());
    Ok(())
}

fn main() -> io::Result<()> {
    match Cli::parse().command {
        None => print_root_help(),
        Some(command) => run(command),
    }
}
```

### Cobra (Go)

Cobra calls the root command's `Run` or `RunE` when no subcommand is given. Set it to print help, and wrap the root's help function: every subcommand inherits it, so `--help` is routed too. Unlike `--help`, the bare call runs `cobra.OnInitialize` and `PersistentPreRun` hooks, so keep config and credential setup out of them.

```go
import (
    "fmt"
    "os"

    "github.com/spf13/cobra"
    "golang.org/x/term"
)

var rootCmd = &cobra.Command{
    Use:   "my-tool",
    Short: "Brief description",
    Run: func(cmd *cobra.Command, args []string) {
        cmd.Help()
    },
}

func init() {
    printHelp := rootCmd.HelpFunc()
    rootCmd.SetHelpFunc(func(cmd *cobra.Command, args []string) {
        if term.IsTerminal(int(os.Stdout.Fd())) {
            printHelp(cmd, args)
            return
        }
        cmd.SetOut(os.Stderr)
        printHelp(cmd, args)
        fmt.Printf(`{"ok":true,"data":null,"meta":{"help":true,"schema_ref":"%s --schema"}}`+"\n", cmd.CommandPath())
    })
}
```

---

## Structuring the Help Output

Exit 0 with a subcommand list is the floor, not the ceiling. The help output is the first screen a human reads — and often the last they consult before deciding whether the tool fits their workflow. Structure it to answer three questions in order: what does this do, where do I start, and where do I go next.

**Group commands by role, not alphabet**

Alphabetical ordering exposes implementation detail. Role-based grouping encodes priority. A `CORE COMMANDS` group signals "start here"; `ADDITIONAL COMMANDS` signals "you'll find this later"; `HELP TOPICS` signals "concepts, not commands." The grouping lets a reader form a mental model before reading a single description.

```
CORE COMMANDS
  issue:    Manage issues
  pr:       Manage pull requests
  repo:     Manage repositories

ADDITIONAL COMMANDS
  alias:    Create command shortcuts
  config:   Manage configuration

HELP TOPICS
  exit-codes:    Exit codes used by this tool
  formatting:    Formatting options for JSON output
  environment:   Environment variables that can be used with this tool
```

**Provide curated examples, not abstract syntax**

Abstract usage syntax (`tool <command> [flags]`) describes the grammar. Examples demonstrate the idiom. Provide 2–4 examples that span distinct domains and represent the most common real workflows — not a complete inventory.

```
EXAMPLES
  $ gh issue create
  $ gh repo clone owner/repo
  $ gh pr checkout 321
```

Three examples, three domains. A reader immediately grasps the scope of the tool without reading the full command list.

**Make help topics first-class**

Concepts like exit codes, output formats, and environment variables are often buried in man pages or online documentation. Listing them by name in the root help makes them discoverable in one invocation. An agent that sees `exit-codes` as a named topic knows to run `tool help exit-codes` before guessing. A human knows where to look before reaching for a browser.

---

## Verification Checklist for CLI Authors

Three checks that must all pass before a CLI is considered agent-accessible:

| Check | Command | Expected result |
|-------|---------|-----------------|
| Bare invocation in a terminal | `your-tool` | Exit 0, subcommand list on stdout |
| Clean environment | `HOME=/tmp/empty your-tool` | Exit 0, no files created, no network calls |
| Non-TTY stdout | `your-tool 2>help.txt >out.json; echo $?` | Prints `0`; `out.json` is valid JSON with no help text, `help.txt` holds the subcommand list |

The clean environment check is not optional — REQ-F-068 requires that the empty-invocation path follows the same purity guarantees as `--help`. No config directory creation, no schema migration, no credential check.

The non-TTY check is the one an agent sees: with the streams of REQ-F-048, the help is on stderr there and stdout stays parseable.

---

## For Agent Builders

Agents cannot control whether the CLIs they use follow this spec. The defensive first-contact probe handles both the clean case and the error case, and finds the help whether the CLI prints it on stdout or, with the streams of REQ-F-048, on stderr with JSON on stdout:

```python
import json, re, subprocess

def find_commands(result: subprocess.CompletedProcess) -> list[str]:
    find = re.compile(r'^\s{2,4}(\w[\w-]*):?\s', re.MULTILINE).findall
    try:
        json.loads(result.stdout)
    except json.JSONDecodeError:
        return find(result.stdout) or find(result.stderr)
    return find(result.stderr)  # JSON on stdout: the help is on stderr (REQ-F-048)

def probe_cli(tool: str) -> dict:
    # Attempt 1 — bare invocation
    result = subprocess.run(
        [tool],
        capture_output=True, text=True,
        stdin=subprocess.DEVNULL,  # never inherit agent stdin (§50)
        timeout=10,
    )
    commands = find_commands(result)
    if result.returncode == 0 and commands:
        return {"ok": True, "commands": commands, "source": "bare"}

    # Attempt 2 — explicit --help flag
    fallback = subprocess.run(
        [tool, "--help"],
        capture_output=True, text=True,
        stdin=subprocess.DEVNULL,
        timeout=10,
    )
    if fallback.returncode == 0:
        return {"ok": True, "commands": find_commands(fallback), "source": "help_flag"}

    return {"ok": False, "commands": [], "source": "none"}
```

`stdin=subprocess.DEVNULL` must be set on every invocation — not just the probe. Without it, the subprocess inherits the agent's own stdin. Any tool that silently falls back to stdin (§50) will consume it, corrupting the agent's input stream.

**Limitation:** The pattern reads any indented word as a command, so a description or a usage line can add a false one; check a name with `<tool> <command> --help` before relying on it. The `--help` fallback is not guaranteed. Some tools run credential or config checks before argument parsing and exit non-zero even on `--help`. If both probes fail, classify the tool as "unknown interface" and surface the failure to the caller rather than proceeding with guessed invocations.

---

## For AI Agents

Use this decision table when encountering an unfamiliar CLI:

| Step | Command | Exit 0 + output? | Next step |
|------|---------|-----------------|-----------|
| 1 | `<tool>` | Yes, help text on stdout | Parse subcommand list from stdout; try `--schema` |
| 1 | `<tool>` | Yes, JSON on stdout and help text on stderr | Parse subcommand list from stderr; try `--schema` |
| 1 | `<tool>` | No, or no subcommand list on either stream | Try step 2 |
| 2 | `<tool> --help` | Yes | Parse subcommand list, from stderr when stdout is JSON; try `--schema` |
| 2 | `<tool> --help` | No | Tool is not usable; stop |
| 3 | `<tool> --schema --format json` | Yes, valid JSON | Use as authoritative schema |
| 3 | `<tool> --schema --format json` | No | Fall back to per-command `--help` |

Additional signals to watch for:

- Exit 0 with no output on bare invocation: go directly to `--help`
- `meta.help: true` in the JSON on stdout: the help is on stderr, so capture stderr on every probe and don't add `2>/dev/null`
- A `shell` or `repl` entry in the subcommand list: REPL risk (§37) — never invoke these subcommands without a TTY
- Non-zero exit on `--help`: tool runs initialization before argument parsing — treat as partially broken; try per-command `<tool> <command> --help` directly

---

## Related

| Document | Relationship |
|----------|-------------|
| [§21 Schema & Help Discoverability](../challenges/06-high-errors-and-discoverability/21-medium-schema-discoverability.md) | Enforces: bare-invocation exit 0 now a prerequisite to §21 scoring |
| [§1 Exit Codes & Status Signaling](../challenges/04-critical-output-and-parsing/01-critical-exit-codes.md) | Enforces: exit-code contract that bare invocation must satisfy |
| [§52 Recursive Command Tree Discovery Cost](../challenges/01-critical-ecosystem-runtime-agent-specific/52-medium-command-tree-discovery.md) | Composes: schema export assumes entry-point works |
| [§37 REPL / Interactive Mode Accidental Triggering](../challenges/01-critical-ecosystem-runtime-agent-specific/37-critical-repl-triggering.md) | Composes: `shell` subcommands visible in root help pose REPL risk |
| [§50 Stdin Consumption Deadlock](../challenges/01-critical-ecosystem-runtime-agent-specific/50-critical-stdin-deadlock.md) | Provides: reason `stdin=DEVNULL` is required in the probe pattern |
| [REQ-F-068](../requirements/f-068-help-and-version-flag-purity.md) | Enforces: empty-invocation purity — no side effects, exit 0 |
| [REQ-F-048](../requirements/f-048-help-output-routing-to-stderr-in-non-tty-mode.md) | Enforces: help on stderr and JSON on stdout when stdout is not a TTY |
| [REQ-F-009](../requirements/f-009-non-interactive-mode-auto-detection.md) | Provides: non-TTY detection that governs the empty-invocation path |
| [research/argparse.md](../research/argparse.md) | Sources: required-subcommand anti-pattern documented in framework research |
