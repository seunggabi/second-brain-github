# Contributing

You need Git and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run --locked python -m unittest -v
```

Tests use an in-memory GitHub and synthetic notes. Never use real notes or credentials in tests, issues or screenshots.

Keep pull requests small, add a test for changed behavior and write product text in simple English. For larger changes, open an issue first.

## Tested versions

The job summary of each CI run lists the exact versions.

| System | Python | What runs |
| --- | --- | --- |
| Ubuntu and macOS | 3.11, 3.14 and the default of uv | All tests |
| Windows Server 2025 | 3.11 and 3.14 | `test_compat`: installed folder, stdio start, create, read, update and delete. Setup is not tested, and Windows is not supported |

Completion is tried in bash, zsh, fish and PowerShell where the shell is installed.
