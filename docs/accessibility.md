# Accessibility

## Automated

```sh
uv run playwright install chromium
uv run python -m tests.check_browser keyboard scan focus names
node --test --test-name-pattern "every question as a line" tests/setup.test.js
```

CI runs the first command in the `accessibility` job and writes the result to the job summary. The second is part of `npm test` in the `test` jobs.

| Check | What it covers |
| --- | --- |
| `keyboard` | Capture, search, edit, trash and restore with the keyboard only |
| `focus` | Focus returns after closing a note, redrawing and failures |
| `names` | History versions have names |
| `scan` | Control names, text contrast in light and dark, duplicate IDs and reduced motion, in the dashboard |
| the setup test | Setup in the terminal: typed lines answer the five questions of a first run (not those about an existing setup or uninstall), the choices are in the text, and with piped answers the output has no colour or redrawn line |

`scan` is a small scanner in `tests/check_browser.py`, not a full WCAG audit. It does not check roles, heading order, contrast of borders and focus rings, or the explorer page. The setup test does not cover the sign-in of `gh auth login`, which is GitHub CLI's own program.

## Manual screen reader checks

No automated check hears what a screen reader says. **Nobody has recorded these checks yet.** Use VoiceOver with Safari or NVDA with Firefox, and add a row below.

1. Save a note. The "Saved." message is announced.
2. Search. The number of results is announced.
3. Open a note. The dialog and its title are announced, and Escape returns to the list.
4. Move a note to the trash and restore it. Both messages are announced.
5. Save a note that contains a secret. The refusal is announced.
6. Run setup in a terminal. Each question and its choices are read before you answer.

| Date | Version | Screen reader and browser | Result |
| --- | --- | --- | --- |
