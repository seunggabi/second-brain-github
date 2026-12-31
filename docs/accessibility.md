# Accessibility

## Automated

```sh
uv run playwright install chromium
uv run python check_browser.py keyboard scan focus names
```

CI runs this command in the `accessibility` job and writes the result to the job summary.

| Check | What it covers |
| --- | --- |
| `keyboard` | Capture, search, edit, trash and restore with the keyboard only |
| `focus` | Focus returns after closing a note, redrawing and failures |
| `names` | History versions have names |
| `scan` | Control names, text contrast in light and dark, duplicate IDs and reduced motion, in the dashboard |

`scan` is a small scanner in `check_browser.py`, not a full WCAG audit. It does not check roles, heading order, contrast of borders and focus rings, or the explorer page. Setup runs in the terminal, so it is used with the keyboard by nature.

## Manual screen reader checks

No automated check hears what a screen reader says. **Nobody has recorded these checks yet.** Use VoiceOver with Safari or NVDA with Firefox, and add a row below.

1. Save a note. The "Saved." message is announced.
2. Search. The number of results is announced.
3. Open a note. The dialog and its title are announced, and Escape returns to the list.
4. Move a note to the trash and restore it. Both messages are announced.
5. Save a note that contains a secret. The refusal is announced.

| Date | Version | Screen reader and browser | Result |
| --- | --- | --- | --- |
