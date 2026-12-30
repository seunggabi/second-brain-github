# Reminders

Get one desktop notification when notes are due today or overdue. Nothing runs until you run it or schedule it yourself. Get the code and set `BRAIN_REPO` and `BRAIN_GH_USER` as described in [Command line](cli.md).

```sh
.venv/bin/python reminders.py
```

The notification shows only how many notes are due, because it can appear on a locked screen. To include the first line of up to three notes, add `--show-text`. Other users of a shared computer may be able to read that text while the notification command runs.

The same notes are not announced twice. A new one that becomes due, a changed due date or a finished snooze brings one new notification. Done, trashed and deprecated notes are left out.

## Run it every hour

```sh
.venv/bin/python reminders.py setup
```

This prints the launchd, cron or Task Scheduler setup for your system. It installs nothing. Add `--show-text` to schedule that variant.

A scheduler does not see the variables of your terminal, such as `GH_TOKEN`. Sign in with `gh auth login` so that scheduled runs can read your notes. If `gh` has several accounts, set `BRAIN_GH_USER` to the one that reads your notes before you run `setup`. If a scheduled run shows nothing, run `reminders.py` by hand to see the error.

On Windows, `setup` refuses paths and values that contain `&`, `|`, `<`, `>`, `^`, `%` or a quote.

A computer that is asleep or switched off shows nothing. The next run announces what became due in the meantime.

| System | Needs |
| --- | --- |
| macOS | `osascript`, included. Allow notifications for Script Editor if none appear. |
| Linux | `notify-send`, usually from the `libnotify` package, and a running desktop session. |
| Windows | Windows PowerShell, included. |

Phone and browser push notifications are not supported.
