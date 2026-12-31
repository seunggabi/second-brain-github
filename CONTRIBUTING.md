# Contributing

You need Git, Node.js 18.3 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
uv run --locked python -m unittest -v
npm test
```

Tests use an in-memory GitHub and synthetic notes. Never use real notes or credentials in tests, issues or screenshots.

Keep pull requests small, add a test for changed behavior and write product text in simple English. For larger changes, open an issue first.
