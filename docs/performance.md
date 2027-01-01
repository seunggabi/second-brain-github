# Dashboard with many notes

```sh
uv run python -m tests.check_browser large_library
```

The check makes the same synthetic notes on every run, in libraries of 200, 1000 and 5000 notes, and opens, searches and scrolls each one.

**Budget:** no view has more than 4000 elements, whatever the number of notes. Every list shows one batch and a "Show more" button. The check also makes sure that the next batch keeps the selected notes and the keyboard focus.

Times and memory are only printed, because they depend on the computer and its load. Compare them by hand when you change how a list is drawn.

| Notes | Open | Search | Scroll to the end | Memory of the page | Most elements |
| --- | --- | --- | --- | --- | --- |
| 200 | 0.07 s | 0.06 s | 31 ms | 6 MB | 2814 |
| 1000 | 0.16 s | 0.10 s | 48 ms | 10 MB | 3741 |
| 5000 | 0.74 s | 0.81 s | 24 ms | 21 MB | 3744 |

Measured once on 2026-12-31 on a busy Mac with Chromium, a fake GitHub and a stand-in for the search model. A real first load also downloads the notes, and a real model needs time for each new note.

# Setup time

The goal is under one minute. Measured with `setup --yes --clients cursor`, a fake GitHub and an empty home whose path has no space. Downloads of uv packages are real.

| Run | Time |
| --- | --- |
| Cold: empty home and caches | 28.7 s |
| Warm: the same command again | 1.3 s |

Measured once on 2026-12-31 on a Mac with a load average of 65. The line speed was not measured. The search model is not part of setup: it downloads on first use.

A setup that fails stops early. Measured with the same command in a path with spaces, a fake GitHub and a stand-in for uv, so nothing was downloaded:

| Failure | Time until the message |
| --- | --- |
| uv is missing | 0.1 s |
| The account is not signed in | 0.4 s |
| Several accounts and no choice | 0.4 s |
| No account is signed in | 0.5 s |
| The server does not start, and the old settings are restored | 0.8 s |

Measured once on 2027-01-01 on a Mac with a load average of 33. Setup itself does not write down how long it took.
