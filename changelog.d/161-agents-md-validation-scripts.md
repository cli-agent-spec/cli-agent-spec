### Fixed

- The AGENTS.md validation scripts in REQ-O-046 and §73 accept a correct AGENTS.md: they read the `cli-version` field and the flags with POSIX `sed` and `grep -E` instead of `grep -P`, which macOS and BSD `grep` reject, so REQ-O-046 no longer failed the version check with an empty version; §73 no longer keeps the trailing ` -->` of `<!-- cli-version: 2.1.0 -->` in the version; a Markdown table rule or a `---` rule is no longer read as a flag; and a missing version field or no flags found now fails the check rather than passing it unchecked (#161)
