# Dashboard with many notes

```sh
uv run python check_browser.py large_library
```

The check makes the same synthetic notes on every run, in libraries of 200, 1000 and 5000 notes, and opens, searches and scrolls each one.

**Budget:** no view has more than 3500 elements, whatever the number of notes. Every list shows one batch and a "Show more" button. The check also makes sure that the next batch keeps the selected notes and the keyboard focus.

Times and memory are only printed, because they depend on the computer and its load. Compare them by hand when you change how a list is drawn.

| Notes | Open | Search | Scroll to the end | Memory of the page | Most elements |
| --- | --- | --- | --- | --- | --- |
| 200 | 0.06 s | 0.22 s | 34 ms | 5 MB | 2258 |
| 1000 | 0.17 s | 0.09 s | 35 ms | 9 MB | 3082 |
| 5000 | 0.55 s | 0.79 s | 28 ms | 18 MB | 3101 |

Measured once on 2026-12-31 on a busy Mac with Chromium, a fake GitHub and a stand-in for the search model. A real first load also downloads the notes, and a real model needs time for each new note.
