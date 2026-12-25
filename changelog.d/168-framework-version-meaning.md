### Fixed

- ManifestResponse `framework_version` is the tool binary's version, not the CLI framework's: `manifest-response.json` no longer describes it as "the CLI framework or tool binary", and both files now say that a `CommandEntry`'s `introduced_in`, `deprecated_in`, and `removed_in` compare against it, so a CLI no longer fills it with its framework's version and breaks that comparison. Description only; the field's name, type, and `required` are unchanged, and `schema_version` stays 3.22 (#168)
