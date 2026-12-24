# Guide: Levels 1 and 2 with argparse

> **The principle:** `argparse` parses arguments and leaves every other promise to you. Give the process one place that writes stdout, one class that every parser shares, and one table that declares each command, and the standard library is enough for [Levels 1 and 2](../requirements/levels.md).

Read this when a Python CLI already uses `argparse`, or must run with no third-party packages. It shows techniques, not new rules: the requirements it names apply to every language, and their files stay the source of truth. Nothing here is a library to install or vendor. Take the technique a CLI lacks and write it in that CLI's own terms.

The Python blocks build one small CLI, `notes`, with a read command and a destructive one. Joined in order they are a complete program, which is how [the claim at the end](#check-it-with-the-conformance-kit) was tested.

---

## The argparse defaults that break agents

| Default | What an agent sees | Fix | Serves |
|---------|--------------------|-----|--------|
| A usage error prints prose to stderr | Exit `2` and an empty stdout | Override `error()` | REQ-F-002, REQ-F-004 |
| `--help` prints prose to stdout | JSON parsing fails | Override `print_help()` | REQ-F-048 |
| A bare call returns silently (`required=False`), or exits `2` (`required=True`) | The first probe finds nothing | `required=False`, then print root help | REQ-F-068 |
| A subparser's default overwrites a global option given before the command | `--format json list` prints plain text, exit `0` | `default=argparse.SUPPRESS` on every parser | REQ-F-079, [§69](../challenges/01-critical-ecosystem-runtime-agent-specific/69-high-argument-order-ambiguity.md) |
| `allow_abbrev=True` | A guessed `--confirm` binds to `--confirm-destructive` | `allow_abbrev=False` | Related to [§35](../challenges/01-critical-ecosystem-runtime-agent-specific/35-high-hallucination-inputs.md) |
| `color=True` on Python 3.14 and later | Escape codes in help on a terminal, or in a pipe when `FORCE_COLOR` is set | `color=False` | REQ-F-007 |
| A repeated option keeps its last value | One of two conflicting values is dropped silently | An action that remembers the first | REQ-F-067 |

---

## Declare every exit code

An `IntEnum` gives each code a name, and a declaration per command says what each one means there (REQ-F-001, REQ-C-001). An agent retries on `retryable`, so the invariant is checked when the table is built, not when a run fails.

```python
import enum
from dataclasses import asdict, dataclass
from typing import Literal


class ExitCode(enum.IntEnum):
    SUCCESS = 0
    GENERAL_ERROR = 1
    ARG_ERROR = 2
    PARTIAL_FAILURE = 3
    PRECONDITION = 4
    NOT_FOUND = 5
    CONFLICT = 6
    PERMISSION_DENIED = 7
    AUTH_REQUIRED = 8
    PAYMENT_REQUIRED = 9
    TIMEOUT = 10
    RATE_LIMITED = 11
    UNAVAILABLE = 12
    REDIRECTED = 13
    INCOMPLETE = 14
    SIGINT = 130   # signal handlers only
    SIGTERM = 143  # signal handlers only


@dataclass(frozen=True)
class Exit:
    description: str
    side_effects: Literal["none", "partial", "complete"] = "none"
    retryable: bool = False

    def __post_init__(self) -> None:
        if self.retryable and self.side_effects != "none":
            raise ValueError("retryable requires side_effects 'none'")


# What any command can hit; each command adds its own and narrows these
BASE_EXITS = {
    ExitCode.SUCCESS: Exit("Command completed", "complete"),
    ExitCode.GENERAL_ERROR: Exit("Unexpected failure; the traceback is on stderr", "partial"),
    ExitCode.ARG_ERROR: Exit("Input rejected before anything ran"),
    ExitCode.TIMEOUT: Exit("Command exceeded --timeout", "partial"),
    ExitCode.SIGINT: Exit("Cancelled by SIGINT", "partial"),
    ExitCode.SIGTERM: Exit("Cancelled by SIGTERM", "partial"),
}
```

---

## Write stdout in one place

Everything the process says on stdout goes through one `send()`: a result, an error, help, a timeout, a crash. That is what makes "exactly one envelope" true on every path in JSON mode, which is the default whenever stdout is not a terminal (REQ-F-003, REQ-F-004, REQ-F-006, REQ-C-013). `--format` picks another representation for the result (REQ-O-001); an error is still an envelope in a pipe, whatever the format. The lock matters because a timer thread can answer while the main thread is still working; whoever takes it first owns the answer.

```python
import json
import os
import re
import sys
import threading
import time
import traceback
from typing import Any

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\^_])|[\x1b\r]")


class CliError(Exception):
    """detail: fix_required, suggestion, context or errors, as in ErrorDetail."""

    def __init__(self, code: str, message: str, exit_code: ExitCode, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.exit_code, self.detail = code, message, exit_code, detail


def clean(value: Any) -> Any:
    """Strip terminal escapes from every string, whichever library produced it."""
    if isinstance(value, str):
        return ANSI.sub("", value)
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    return [clean(item) for item in value] if isinstance(value, (list, tuple)) else value


class Reply:
    """The one answer this process gives."""

    def __init__(self) -> None:
        machine = not sys.stdout.isatty() or os.environ.get("CI") or "NO_COLOR" in os.environ
        self.format = "json" if machine else "plain"
        self.exits = BASE_EXITS
        self.meta: dict[str, Any] = {}
        self.started = time.monotonic()
        self.lock = threading.Lock()

    def send(self, code: ExitCode, data: Any = None, error: CliError | None = None, **meta: Any) -> None:
        detail: dict[str, Any] | None = None
        if error:
            phase = "validation" if code is ExitCode.ARG_ERROR else "execution"
            detail = {"code": error.code, "message": error.message, "phase": phase}
            detail |= {"retryable": self.exits[code].retryable} | error.detail
        timing = {"exit_code": int(code), "duration_ms": int((time.monotonic() - self.started) * 1000)}
        envelope = {"ok": code == 0, "data": data, "error": detail, "warnings": [], "meta": timing | self.meta | meta}
        text = self.render(clean(envelope))
        if not self.lock.acquire(blocking=False):
            threading.Event().wait()  # another thread is answering and ends the process
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except BrokenPipeError:  # `tool list | head -1`: the reader left, which is no error (REQ-F-014)
            os._exit(0)
        except (OSError, ValueError):  # stdout cannot take the answer, so a second one cannot help
            traceback.print_exc()
            os._exit(ExitCode.GENERAL_ERROR)

    def render(self, envelope: dict[str, Any]) -> str:
        data, error = envelope["data"], envelope["error"]
        if error and self.format in ("plain", "tsv"):
            try:
                print(f"error [{error['code']}]: {error['message']}", file=sys.stderr, flush=True)
            except BrokenPipeError:  # nobody reads stderr: drop the line, the envelope still answers
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
            if sys.stdout.isatty():
                return ""
        if self.format == "json" or error or data is None:
            return json.dumps(envelope, sort_keys=True, allow_nan=False) + "\n"
        rows = data if isinstance(data, list) else [data]
        if self.format == "jsonl":
            return "".join(json.dumps(row, sort_keys=True, allow_nan=False) + "\n" for row in rows)
        separator = "\t" if self.format == "tsv" else " "
        lines = [[v if isinstance(v, str) else json.dumps(v) for v in row.values()] for row in rows]
        if self.format == "tsv" and rows:
            lines.insert(0, list(rows[0]))  # the header row
        return "".join(separator.join(" ".join(cell.split()) for cell in line) + "\n" for line in lines)


reply = Reply()
```

- The text is built before the lock is taken, so a value that is not serializable, or an exit code the command never declared, still ends in a valid crash envelope
- `json.dumps` keeps its default `ensure_ascii=True`: the output is the same bytes under any locale, and a stray byte in `argv` cannot fail the write (REQ-F-005)
- Progress and logs go to `sys.stderr`. Nothing else in the CLI calls `print()` without `file=sys.stderr`

---

## Share one parser class

Subparsers are created with the root's class, so one subclass fixes every parser in the tree. Set the constructor options there too, where a new subcommand cannot forget them.

```python
import argparse
from typing import NoReturn


class AgentParser(argparse.ArgumentParser):
    def __init__(self, **options: Any) -> None:
        options.setdefault("allow_abbrev", False)
        if sys.version_info >= (3, 14):
            options.setdefault("color", False)
            options.setdefault("suggest_on_error", True)
        if not sys.stdout.isatty():  # no wrapping to COLUMNS when no person reads it (REQ-F-056)
            options.setdefault("formatter_class", lambda prog: argparse.HelpFormatter(prog, width=10_000))
        super().__init__(**options)

    def error(self, message: str) -> NoReturn:
        raise CliError(
            "INVALID_ARGUMENT",
            message[:1].upper() + message[1:] + ".",
            ExitCode.ARG_ERROR,
            fix_required="Correct the arguments",
            suggestion=f"Run `{self.prog} --help` for the accepted arguments",
        )

    def print_help(self, file: Any = None) -> None:
        if sys.stdout.isatty():
            sys.stdout.write(self.format_help())
            return
        try:
            sys.stderr.write(self.format_help())
            sys.stderr.flush()
        except BrokenPipeError:  # nobody reads stderr: drop the text, still answer on stdout (REQ-F-014)
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
        reply.send(ExitCode.SUCCESS, help=True, schema_ref=f"{self.prog} --schema")
```

`--help` calls `print_help()`, and so does the bare call below, so both follow REQ-F-048: a person at a terminal reads the text on stdout, and an agent gets the text on stderr and an envelope on stdout.

---

## Put global options on every parser

`parents=` registers the same option on the root and on each subcommand, so `notes --format json list` and `notes list --format json` both parse. Without `default=argparse.SUPPRESS`, the subcommand's default then replaces the value given before it (REQ-F-079).

The parsers share one `Action` object, so the action can remember a value across the whole command line and refuse a conflicting repeat (REQ-F-067). It also hands the format to `reply` at once: a usage error later in the same call is then answered in the format the caller asked for.

```python
class Once(argparse.Action):
    given: Any = None

    def __call__(self, parser: Any, namespace: Any, values: Any, option_string: str | None = None) -> None:
        if self.given not in (None, values):
            raise argparse.ArgumentError(self, f"given twice with different values: {self.given}, {values}")
        self.given = values
        setattr(namespace, self.dest, values)
        setattr(reply, self.dest, values)


class Show(argparse.Action):
    """Answer from the parser alone, before any command code runs (REQ-F-068)."""

    def __call__(self, parser: Any, namespace: Any, values: Any, option_string: str | None = None) -> None:
        assert callable(self.const)
        reply.send(ExitCode.SUCCESS, self.const())
        sys.exit(0)


common = AgentParser(add_help=False)
common.add_argument(
    "--format",
    choices=["json", "jsonl", "tsv", "plain"],
    default=argparse.SUPPRESS,
    action=Once,
    help="Output representation; json when stdout is not a terminal",
)
```

`argparse` rejects a local flag that reuses a global name: `add_argument("--format")` on a subcommand raises `ArgumentError` while the parser is built, as REQ-F-079 asks.

---

## Report every bad value at once

A `type=` callable that raises stops `argparse` at the first bad value, so an agent with two mistakes pays for two failed calls. Return the failure instead of raising it, then report all of them after parsing (REQ-F-015, REQ-C-006).

```python
from collections.abc import Callable


@dataclass(frozen=True)
class Invalid:
    message: str


def checked(convert: Callable[[str], Any]) -> Callable[[str], Any]:
    def parse(raw: str) -> Any:
        try:
            return convert(raw)
        except ValueError as error:
            return Invalid(str(error))

    return parse


def reject_invalid(args: argparse.Namespace) -> None:
    errors = [{"field": k, "message": v.message} for k, v in vars(args).items() if isinstance(v, Invalid)]
    if errors:
        summary = "; ".join(f"{e['field']}: {e['message']}" for e in errors)
        raise CliError("ARG_ERROR", f"Validation failed: {summary}.", ExitCode.ARG_ERROR,
                       errors=errors, fix_required="Correct each field in errors")


class Tag(str):
    """A value object: it validates itself, so no handler sees a bad tag."""

    def __new__(cls, raw: str) -> "Tag":
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", raw):
            raise ValueError(f"must be a lowercase slug such as work, got {raw!r}")
        return super().__new__(cls, raw)


def whole_number(raw: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", raw):
        raise ValueError(f"must be a whole number, 0 or more, got {raw!r}")
    return int(raw)


tag, count = checked(Tag), checked(whole_number)
```

An allowlist pattern such as `Tag`'s also rejects the inputs agents hallucinate, such as `../`, `%2e` and `?x=1`, without listing them (REQ-F-045).

**Limitation:** `argparse` itself still stops at an unknown flag, a missing required argument or a value outside `choices=`, so one of those is reported before the values are. Its message names all missing arguments together. REQ-F-015 asks for every error in one response, so a call that mixes those mistakes falls short of it. Validating a closed set of values through `checked()` instead of `choices=` removes one of the three cases.

---

## Declare each command in one call

One function registers a command and refuses to do it without a danger level, its exit codes and a timeout (REQ-C-001, REQ-C-002, REQ-F-011). A destructive command gets its two safety flags here, so its author cannot forget them (REQ-C-004, REQ-O-021). `--schema` returns the declaration.

```python
JSON_TYPES: dict[Any, str] = {count: "integer"}


def flag_entry(action: argparse.Action) -> dict[str, Any]:
    kind = "boolean" if action.nargs == 0 else "enum" if action.choices else JSON_TYPES.get(action.type, "string")
    entry = {"type": kind, "required": action.required, "description": action.help or action.dest}
    if action.choices:
        entry["enum_values"] = list(action.choices)
    return entry if action.default in (None, argparse.SUPPRESS) else entry | {"default": action.default}


def command(
    commands: Any,
    name: str,
    run: Callable[[argparse.Namespace], Any],
    *,
    summary: str,
    danger_level: Literal["safe", "mutating", "destructive"],
    exits: dict[ExitCode, Exit],
    timeout_seconds: int = 30,
) -> AgentParser:
    parser: AgentParser = commands.add_parser(name, help=summary, description=summary, parents=[common])
    declared = BASE_EXITS | exits
    parser.set_defaults(run=run, exits=declared)

    def schema() -> dict[str, Any]:
        return {
            "command": name,
            "danger_level": danger_level,
            "requires_confirmation": danger_level == "destructive",
            "required_scopes": [],
            "flags": {a.option_strings[-1].lstrip("-"): flag_entry(a) for a in parser._actions if a.option_strings},
            "positionals": [{"name": a.dest, **flag_entry(a)} for a in parser._actions if not a.option_strings],
            "exit_codes": {str(int(code)): {"name": code.name, **asdict(exit)} for code, exit in declared.items()},
        }

    parser.add_argument("--schema", action=Show, nargs=0, const=schema, default=argparse.SUPPRESS,
                        help="Print this command's declaration as JSON")
    parser.add_argument("--timeout", type=count, default=timeout_seconds, metavar="SECONDS",
                        help="Wall-clock limit; 0 for none")
    if danger_level == "destructive":
        parser.add_argument("--dry-run", action="store_true", help="Preview the change and make none")
        parser.add_argument("--confirm-destructive", action="store_true", help="Required to make the change")
    return parser
```

`_actions` is private but has been stable since `argparse` was added; it is the only way to read a parser's arguments back.

---

## Bound every run, and answer when cut short

A timer thread enforces the timeout, so it fires even while the main thread is blocked on I/O (REQ-F-011, REQ-F-012). It ends the process with `os._exit()`, which skips `finally` blocks. A second timer covers the reader that keeps the pipe open and never reads: the answer cannot be written then, and the process must still end.

A signal raises an exception in the main thread instead. `with` and `finally` blocks then run as the command's cleanup, before the answer is written (REQ-F-013, REQ-F-069). `Cancelled` derives from `BaseException` for the reason `KeyboardInterrupt` does: no `except Exception` along the way swallows it.

```python
import signal


def start_timeout(seconds: int) -> None:
    reply.meta["timeout_ms"] = seconds * 1000

    def expire() -> None:
        last_resort = threading.Timer(2, os._exit, [int(ExitCode.TIMEOUT)])
        last_resort.daemon = True
        last_resort.start()
        reply.send(ExitCode.TIMEOUT, error=CliError(
            "TIMEOUT", f"The command exceeded its timeout of {seconds}s.", ExitCode.TIMEOUT,
            suggestion="Rerun with a larger --timeout"))
        os._exit(ExitCode.TIMEOUT)

    if seconds:
        timer = threading.Timer(seconds, expire)
        timer.daemon = True
        timer.start()


class Cancelled(BaseException):
    pass


def on_signal(signum: int, frame: Any) -> None:
    if reply.lock.locked():  # the answer is being written: let it finish, die on a second signal
        signal.signal(signum, signal.SIG_DFL)
        return
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, lambda *_: os._exit(ExitCode.SIGINT))
    raise Cancelled(signum)


def on_crash(kind: type[BaseException], error: BaseException, trace: Any) -> None:
    traceback.print_exception(kind, error, trace, file=sys.stderr)
    reply.send(ExitCode.GENERAL_ERROR, error=CliError(
        "INTERNAL_ERROR", f"The command failed with an unexpected {kind.__name__}.", ExitCode.GENERAL_ERROR,
        suggestion="Report this with the traceback from stderr"))
    os._exit(ExitCode.GENERAL_ERROR)


def prepare_process() -> None:
    os.environ.update(PAGER="cat", GIT_PAGER="cat", MANPAGER="cat", LESS="-F -X -R", MORE="", PYTHONUNBUFFERED="1")
    no_color = ("NO_COLOR", "CI", "GITHUB_ACTIONS", "JENKINS_URL")
    if any(name in os.environ for name in no_color) or os.environ.get("TERM") == "dumb":
        os.environ["NO_COLOR"] = "1"
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        os.environ.update(EDITOR="true", VISUAL="true")
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)  # type: ignore[union-attr]
    sys.excepthook = on_crash
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
```

`prepare_process()` runs once, first. What it puts in the environment reaches every child process: no pager and no editor opens under an agent (REQ-F-008, REQ-F-010, REQ-F-046, REQ-F-053, REQ-F-055). `sys.excepthook` turns a bug into an envelope without an `except Exception` that would hide it.

---

## Write the commands

A handler takes the parsed arguments and returns plain data. It raises `CliError` for a failure it knows, and never prints.

```python
import hashlib
from pathlib import Path

STORE = Path(os.environ.get("NOTES_FILE", Path.home() / ".notes.json"))


def load() -> list[dict[str, str]]:
    notes: list[dict[str, str]] = json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else []
    return notes


def page(items: list[Any], args: argparse.Namespace, query: str) -> list[Any]:
    digest = hashlib.sha256(query.encode()).hexdigest()[:12]
    start, _, bound_to = (f"0.{digest}" if args.cursor is None else args.cursor).partition(".")
    if bound_to != digest or not re.fullmatch(r"[0-9]{1,9}", start):
        raise CliError("INVALID_CURSOR", "The cursor is malformed or belongs to another query.", ExitCode.ARG_ERROR,
                       fix_required="Rerun without --cursor to start from the first page")
    asked = items[int(start):int(start) + args.limit if args.limit else None]
    shown, cap = asked, int(os.environ.get("NOTES_MAX_OUTPUT_BYTES", 1_048_576)) - 4096  # room for the envelope
    while len(shown) > 1 and len(json.dumps(shown)) > cap:
        shown = shown[:len(shown) // 2]
    end = int(start) + len(shown)
    more = end < len(items)
    cursor = f"{end}.{digest}" if more else None
    reply.meta["pagination"] = {"total": len(items), "returned": len(shown), "truncated": more, "has_more": more,
                                "next_cursor": cursor}
    if len(shown) < len(asked):
        reply.meta |= {"truncated": True, "total_count": len(items), "returned_count": len(shown),
                       "truncation_hint": f"--limit {len(shown)} --cursor {cursor}"}
    return shown


def list_notes(args: argparse.Namespace) -> list[dict[str, str]]:
    return page([n for n in load() if args.tag in (None, n["tag"])], args, query=f"list tag={args.tag}")


def delete_notes(args: argparse.Namespace) -> dict[str, Any]:
    notes = load()
    ids = [n["id"] for n in notes if n["tag"] == args.tag]
    affected = {"notes": ids, "reversible": False}
    if args.dry_run:
        return {"effect": "would_delete", "would_affect": affected}
    if not args.confirm_destructive:
        raise CliError("CONFIRMATION_REQUIRED", "This command deletes notes and needs confirmation.", ExitCode.ARG_ERROR,
                       fix_required="Review context.would_affect, then pass --confirm-destructive",
                       context={"would_affect": affected, "danger_level": "destructive"})
    reply.meta["confirmed"] = True
    if ids:
        partial = STORE.with_suffix(".tmp")
        partial.write_text(json.dumps([n for n in notes if n["tag"] != args.tag]), encoding="utf-8")
        partial.replace(STORE)  # atomic: an interrupted run leaves the old file whole
    return {"effect": "deleted" if ids else "noop", "notes": ids}
```

- Every page carries `meta.pagination`, the last one too, and the cursor names the query it came from, so it cannot continue a different one (REQ-F-018, REQ-F-019, REQ-O-003)
- A page over 1 MiB is cut to whole items, and the cursor continues from the cut (REQ-F-052)
- A refusal shows what the command would have done, so the agent decides with the impact in hand (REQ-O-021)
- `effect` says what happened; a rerun after a lost response answers `noop` (REQ-C-003)

---

## Parse first, then run

Build the parser and parse before any file, network or credential access: `--help`, `--version`, `--schema` and the bare call then work in an empty environment (REQ-F-068). `add_subparsers()` leaves a bare call to you, so print root help for it.

```python
def build_parser() -> AgentParser:
    root = AgentParser(prog="notes", description="Keep short tagged notes", parents=[common])
    root.add_argument("--version", "-V", action=Show, nargs=0, default=argparse.SUPPRESS, help="Print the version",
                      const=lambda: {"name": "notes", "version": "1.0.0"})
    commands = root.add_subparsers(dest="command", metavar="COMMAND", required=False)
    root.add_argument("--schema", action=Show, nargs=0, default=argparse.SUPPRESS, help="Print the command names as JSON",
                      const=lambda: {"commands": sorted(commands.choices)})

    read_only = {
        ExitCode.SUCCESS: Exit("Notes returned"),
        ExitCode.TIMEOUT: Exit("Command exceeded --timeout; it writes nothing", retryable=True),
    }
    listing = command(commands, "list", list_notes, summary="List notes", danger_level="safe", exits=read_only)
    listing.add_argument("tag", nargs="?", type=tag, help="Only notes with this tag")
    listing.add_argument("--limit", type=count, default=20, help="Items per page (default 20); 0 for all")
    listing.add_argument("--cursor", help="meta.pagination.next_cursor of the previous page")

    done = {ExitCode.SUCCESS: Exit("Notes deleted, or the deletion previewed", "complete")}
    delete = command(commands, "delete", delete_notes, summary="Delete every note with a tag",
                     danger_level="destructive", exits=done)
    delete.add_argument("--tag", type=tag, required=True, help="Tag of the notes to delete")
    return root


def answer() -> ExitCode:
    parser = build_parser()
    try:
        args = parser.parse_args()
        if args.command is None:
            parser.print_help()
            return ExitCode.SUCCESS
        reject_invalid(args)
        reply.exits = args.exits
        start_timeout(args.timeout)
        reply.send(ExitCode.SUCCESS, args.run(args))
        return ExitCode.SUCCESS
    except CliError as error:
        reply.send(error.exit_code, error=error)
        return error.exit_code


def main() -> NoReturn:
    prepare_process()
    try:
        code = answer()
    except Cancelled as cancelled:
        name = signal.Signals(cancelled.args[0]).name
        code = ExitCode[name]
        reply.send(code, {"partial": True}, CliError("CANCELLED", f"The command was cancelled by {name}.", code,
                                                     context={"signal": name}))
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, signal.SIG_IGN)  # answered: a late signal must not change the exit code
    sys.exit(code)


if __name__ == "__main__":
    main()
```

---

## Types without Pydantic

The spec's schemas generate standard-library dataclasses, as the [codegen guide](../schemas/codegen-guide.md) describes:

```bash
datamodel-codegen --input schemas/response-envelope.json --input-file-type jsonschema \
  --output envelope.py --output-model-type dataclasses.dataclass
```

The generator is a development tool: commit its output, and the CLI still has no runtime dependency. Dataclasses check nothing at runtime, so patterns and ranges from the schema are lost. Drop the optional fields that are `None` before serializing, since the schema expects them absent rather than `null`.

---

## What the example does not need

`notes` calls no network, no subprocess and no credential. Level 2 also covers a CLI that does; each row applies only then.

| When the CLI | Do this | Serves |
|--------------|---------|--------|
| Returns one value that can be large by itself | Cut that value at the 1 MiB cap too; the example cuts only between items | REQ-F-052 |
| Has a mutating command | Accept `--idempotency-key` on it | REQ-C-002, REQ-C-007 |
| Starts a subprocess | `subprocess.run([...])` with a list, never `shell=True`; reject shell metacharacters in arguments; check every stage of a pipeline | REQ-F-044, REQ-F-062, REQ-F-065 |
| Calls the network | Pass a finite timeout to every call, and add `--connect-timeout` | REQ-C-012 |
| Reads stdin | Declare it, cap the read at 64 KiB, and accept `--input-file` | REQ-F-054 |
| Would prompt or open a shell | Exit `4` when stdin is not a terminal; accept `--yes` and `--non-interactive` | REQ-F-009, REQ-F-047, REQ-C-005 |
| Would open a browser or a window | Return the URL in `data.open_url`, and set `meta.headless: true` on every response in a headless environment | REQ-F-057 |
| Authenticates | Read the token from a named environment variable, accept `--headless` and `--token-env-var`, fill `required_scopes`, and provide `check-permissions` | REQ-C-021, REQ-C-029, REQ-O-033, REQ-O-047 |
| Has a debug or verbose mode | Redact secrets there as in normal output | REQ-F-051 |
| Starts work that outlives the call | Return a job descriptor with the exact status and cancel commands | REQ-C-022 |
| Writes configuration | Declare the scope, and require `--global` for a global write | REQ-C-025 |
| Has a command too risky to run by default | Preview unless `--live` or the declared confirm flag is given | REQ-O-048 |

---

## Check it with the conformance kit

Save the Python blocks above, in order, as `notes.py`, and put this `profile.json` next to it:

```json
{
  "schema_version": "1.0",
  "tool": "notes (argparse guide)",
  "command": ["python3", "notes.py"],
  "timeout_seconds": 10,
  "argument_order": {
    "command_path": ["list"],
    "local_args": ["--limit", "3"],
    "global_flag": "--format",
    "value": "json",
    "alternate_value": "plain",
    "positional": "work"
  },
  "probes": [
    { "name": "list notes", "argv": ["list"], "kind": "read" },
    { "name": "list work notes", "argv": ["list", "work", "--limit", "3"], "kind": "read" },
    { "name": "unknown flag", "argv": ["list", "--no-such-flag"], "kind": "invalid" },
    { "name": "two bad values", "argv": ["list", "../etc", "--limit", "x"], "kind": "invalid" },
    { "name": "missing tag", "argv": ["delete"], "kind": "invalid" },
    { "name": "delete work notes", "argv": ["delete", "--tag", "work"], "kind": "destructive", "dry_run_flag": "--dry-run" }
  ]
}
```

Add some data as `notes.json`. The kit checks that `--limit 3` changes the answer, so there must be more than three `work` notes:

```json
[
  { "id": "n1", "tag": "work", "text": "Call Ann" },
  { "id": "n2", "tag": "work", "text": "Send the invoice" },
  { "id": "n3", "tag": "home", "text": "Water the plants" },
  { "id": "n4", "tag": "work", "text": "Book the room" },
  { "id": "n5", "tag": "work", "text": "Review the draft" }
]
```

Run the kit from that folder, because the profile names `notes.py` relative to the working directory:

```bash
NOTES_FILE=notes.json uv run --project path/to/cli-agent-spec path/to/cli-agent-spec/conformance/run.py profile.json
```

On 2026-12-23 the kit of CLI Agent Spec 1.18.0 exited `0` with `level_1: pass` and `level_2: pass`, on Python 3.11, 3.14 and 3.15. `argument_order`, a Level 3 check, passed too. `level_3` was `incomplete`, because the profile declares no `manifest` command and no `stream` probe.

The kit checks what a machine can see from outside. It does not prove a level: signals, timeouts, redaction and the rows of the table above still need their acceptance criteria read against the code, as [Claiming a level](../requirements/levels.md#claiming-a-level) says. Nothing stops a later command from calling `print()`, so run the kit again after each new command.

---

## Related

| Document | Relationship |
|----------|--------------|
| [Conformance levels](../requirements/levels.md) | Sources: the requirements each level contains |
| [Conformance kit](../conformance/README.md) | Enforces: the checks the example passes |
| [The No-Args Entry Point](no-args-entry-point.md) | Extends: why the bare call must print root help and exit `0` |
| [Designing Errors for Autonomous Recovery](recoverable-errors.md) | Extends: how to fill `fix_required`, `suggestion` and `fix_command` |
| [Streaming vs Envelope Output](streaming-vs-envelope.md) | Extends: when a result should be a stream instead of one envelope |
| [research/argparse.md](../research/argparse.md) | Sources: what `argparse` does and does not handle by itself |
| [Schema codegen guide](../schemas/codegen-guide.md) | Provides: generated types for the envelope and exit codes |
| [§1 Exit Codes & Status Signaling](../challenges/04-critical-output-and-parsing/01-critical-exit-codes.md) · [§2 Output Format & Parseability](../challenges/04-critical-output-and-parsing/02-critical-output-format.md) · [§3 Stderr vs Stdout Discipline](../challenges/04-critical-output-and-parsing/03-high-stderr-stdout.md) · [§8 ANSI & Color Code Leakage](../challenges/04-critical-output-and-parsing/08-high-ansi-leakage.md) | Sources: the output failures one `send()` removes |
| [§11 Timeouts & Hanging Processes](../challenges/02-critical-execution-and-reliability/11-critical-timeouts.md) · [§16 Signal Handling & Graceful Cancellation](../challenges/02-critical-execution-and-reliability/16-high-signal-handling.md) | Sources: the failures the timer and the handlers remove |
| [§35 Agent Hallucination Input Patterns](../challenges/01-critical-ecosystem-runtime-agent-specific/35-high-hallucination-inputs.md) · [§69 Argument Order Ambiguity](../challenges/01-critical-ecosystem-runtime-agent-specific/69-high-argument-order-ambiguity.md) | Sources: abbreviations and misplaced global options |
| [§23 Side Effects & Destructive Operations](../challenges/03-critical-security/23-critical-destructive-ops.md) | Sources: why a destructive command previews and refuses |
