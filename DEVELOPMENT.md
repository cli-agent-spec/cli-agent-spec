# Development rules

The coding rules for this repository. Every change follows them, whoever makes it: a person, Claude Code (`CLAUDE.md` imports this file) or another agent (`AGENTS.md` points here). Rules specific to this repository are at the end.

## Development environment

- **Command runner**: run Python through `uv run`, never a bare `python`
- **Python version**: a new project uses the latest stable Python (currently 3.15) when every dependency ships wheels for it; otherwise the newest version they all support. An existing project moves to it with a planned dependency bump, not a separate migration, and sets `encoding=` explicitly where file or subprocess I/O relied on the old locale default (UTF-8 is the default since 3.15)
- **Temporary files**: put them in the `tmp/` folder at the repository root, never anywhere else

## Code quality and exception handling

- **Fail fast**: never `except Exception` or a bare `except`, and never swallow an error
- **No placeholders**: never add a placeholder or `raise NotImplementedError`
- **Strict validation**: validation is strict and fails at once on malformed input

## Types and domain modeling

- **No primitive obsession**: domain concepts are strict value objects, not bare `str` or `int`
- **No wide types inside**: internal logic takes the base value object, never a wide union such as `date | str`; unions belong only at system boundaries (protocols, models, entry points)
- **Strict yet flexible at the boundary**: models and interfaces may accept a primitive in the type hint (`VO | str`) and coerce it to the value object. For mypy, write such unions under `TYPE_CHECKING` and name them with the namespace pattern (`VO.Input`), not a sibling name like `VOInput`
- **Minimal documentation**: keep examples and documentation snippets as simple as possible

## Dependency integrity

- **No monkeypatching**, in any form, tests included
- **Never edit `.venv`**: to try an unreleased version of a dependency, use a proper release, a local path dependency or a git dependency, never an edit to its installed copy

## GitHub

- **No new repositories**: never create a GitHub repository; the maintainer creates them
