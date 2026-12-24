### Added

- `guides/python-argparse.md`: how to meet Levels 1 and 2 with `argparse` and the standard library, one short technique per requirement, with an example that passes the conformance kit. `cli-agent-implement` reads it when the target is Python with `argparse` or must have no dependencies, and its verify step now runs the kit (#146)

### Fixed

- The no-args row in `guides/index.md` no longer calls `required=True` the argparse default; the default is `required=False`, which prints nothing on a bare call (#146)
