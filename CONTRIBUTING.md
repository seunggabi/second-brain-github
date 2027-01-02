# Contributing

You need Git, Node.js 18.3 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run --locked python -m unittest -v
npm test
```

`uv run --locked python -m tests.run_all` runs every test file and `npm test` several at once, as CI does. Run one file with `uv run --locked python -m unittest tests.test_store`, and the browser checks with `uv run python -m tests.check_browser`. Both run in a temporary home folder, so your own settings are not touched. `SBG_CHECK_SLOW=request` or `SBG_CHECK_SLOW=answer` before the browser checks holds each request or each answer of the page back by half a second.

A run that is stopped by a signal can leave its `second-brain-home-*` folder in the temporary folder of the system. You can delete it.

The tests that call `npm pack` may fail with an npm from a version manager that reads from your home folder, because they get a temporary one.

| Folder | What it holds |
| --- | --- |
| `src/` | The Python program and its pages. Setup copies these files next to each other, without `src/` |
| `bin/`, `lib/` | The setup command, in JavaScript |
| `tests/` | All tests and their recorded data |
| `benchmarks/`, `scripts/` | Measurements, the check against a real GitHub repository and the unsigned test archives |
| `docs/` | The guides |

A new file in `src/` also goes into `files` in `package.json`. A test fails without it.

Tests use an in-memory GitHub and synthetic notes. Never use real notes or credentials in tests, issues or screenshots.

Keep pull requests small, add a test for changed behavior and write product text in simple English. For larger changes, open an issue first.

## Tested versions

The job summary of each CI run lists the exact versions.

| System | Python | What runs |
| --- | --- | --- |
| Ubuntu and macOS | 3.11, 3.14 and the default of uv | All tests |
| Windows Server 2025 | 3.11 and 3.14 | `test_compat`: installed folder, stdio start, create, read, update and delete. `check_archives.js`: setup, upgrade, rollback and uninstall with fakes and Cursor only. Windows is not supported |

Completion is tried in bash, zsh, fish and PowerShell where the shell is installed.
