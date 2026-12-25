# REQ-F-049: Async Command Handler Enforcement

**Tier:** Framework-Automatic | **Priority:** P1

**Source:** [§40 `parse()` vs `parseAsync()` Silent Race Condition](../challenges/01-critical-ecosystem-runtime-agent-specific/40-high-async-race-condition.md)

**Addresses:** Severity: High / Token Spend: Medium / Time: High / Context: Low

---

## Description

The framework MUST accept both synchronous and async command handlers. It MUST always await an async handler to completion, whatever entry point runs it: a synchronous entry point (such as Commander's `parse()`) that cannot await the handler is a framework defect, not a caller mistake. A handler that returns an awaitable the framework will not await MUST produce an error response, never a success. The framework MUST detect async work that a handler started and did not await (a coroutine never awaited, a task still pending when the handler returns) as far as the language's runtime exposes it, for both kinds of handler, and report it as an error rather than `ok: true`. The framework MUST NOT call `process.exit()` (Node.js) or `sys.exit()` (Python) until all command handlers and their registered cleanup hooks have resolved. Partial async execution that leads to silent data loss is a framework-level defect.

Refusing synchronous handlers does not prevent this failure: a sync handler that calls an async function without `await` returns `ok: true` with nothing done, exactly as an async handler run through a synchronous entry point does. The guarantee therefore rests on awaiting and on detecting unawaited work, not on the handler's kind.

## Acceptance Criteria

- Sync and async handlers both register without a warning or error
- An async handler is awaited to completion whichever entry point runs it
- A handler that returns an awaitable the framework will not await produces `ok: false`, a non-zero exit code and a structured `error.code`, never a success
- Async work a handler started and did not await (a coroutine never awaited, a task still pending when the handler returns) is detected, as far as the language's runtime exposes it, for both sync and async handlers, and the response reports it as an error, not `ok: true`
- `process.exit(0)` is called only after all async command teardown hooks have resolved
- A command that performs async I/O completes all writes before exiting

---

## Schema

**Types:** [`response-envelope.md`](../schemas/response-envelope.md)

When a command starts a long-running async job and returns immediately, `data.job` carries the job identifier and polling instructions.

---

## Wire Format

`tool <cmd>` → async job response (exit 0, job still in progress):

```json
{
  "ok": true,
  "data": {
    "job": {
      "job_id": "job-a1b2c3d4",
      "status_command": "tool jobs status --id job-a1b2c3d4",
      "poll_interval_ms": 2000
    }
  },
  "error": null,
  "warnings": [],
  "meta": { "exit_code": 0, "duration_ms": 12 }
}
```

---

## Example

Framework-Automatic: no command author action needed. The framework awaits async handlers, runs sync handlers as they are, checks for unawaited work when a handler returns, and awaits cleanup hooks before exit.

```
# Async handler: awaited to completion whatever entry point runs it
async def deploy_handler(args):
    await upload_artifacts(args.target)
    await notify_slack(args.channel)

register command "deploy": handler=deploy_handler

# Sync handler: registers without a warning and runs as it is
def status_handler(args):
    return read_status_file(args.target)

register command "status": handler=status_handler

# Sync handler that forgets an await: notify_slack() returns a coroutine nobody awaits
def publish_handler(args):
    write_release_notes(args.target)
    notify_slack(args.channel)        # missing await

register command "publish": handler=publish_handler

# Framework guarantees:
# 1. an async handler is awaited, never fired and forgotten
# 2. a coroutine never awaited or a task still pending when the handler returns is an error
# 3. process.exit() is deferred until the handler and its teardown hooks resolve
# 4. cleanup hooks registered via framework.on_teardown() are awaited
```

`tool publish --target v1.4.0 --channel releases` → the release notes are written but the notification never ran, so the framework reports an error instead of `ok: true`:

```json
{
  "ok": false,
  "data": null,
  "error": {
    "code": "PARTIAL_FAILURE",
    "message": "Handler returned while async work it started was never awaited",
    "context": { "unawaited": ["notify_slack"] },
    "retryable": false
  },
  "warnings": [],
  "meta": { "exit_code": 3, "duration_ms": 18 }
}
```

---

## Related

| Requirement | Tier | Relationship |
|-------------|------|--------------|
| [REQ-F-013](f-013-sigterm-handler-installation.md) | F | Composes: SIGTERM handler must also await async teardown hooks before exit |
| [REQ-F-030](f-030-child-process-session-tracking.md) | F | Composes: child process cleanup is an async teardown operation awaited by this requirement |
| [REQ-F-039](f-039-duration-tracking-in-response-meta.md) | F | Composes: `meta.duration_ms` measures wall time including async operations |
| [REQ-C-013](c-013-error-responses-include-code-and-message.md) | C | Composes: async failures emit structured JSON error responses |
