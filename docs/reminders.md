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

Each [profile](cli.md#profiles-for-several-accounts) has its own schedule. Run `setup` once for each, with `BRAIN_PROFILE` set.

Add `--weekly` to also get one notification a week when digests wait for a yes or notes may be out of date. It shows only a count. Look at them under **This week** and **Needs a look** in the dashboard. Nothing is changed or written for you.

A scheduler does not see the variables of your terminal, such as `GH_TOKEN`. Sign in with `gh auth login` so that scheduled runs can read your notes. If `gh` has several accounts, set `BRAIN_GH_USER` to the one that reads your notes before you run `setup`. If a scheduled run shows nothing, run `reminders.py` by hand to see the error.

On Windows, `setup` refuses paths and values that contain `&`, `|`, `<`, `>`, `^`, `%` or a quote.

A computer that is asleep or switched off shows nothing. The next run announces what became due in the meantime.

| System | Needs |
| --- | --- |
| macOS | `osascript`, included. Allow notifications for Script Editor if none appear. |
| Linux | `notify-send`, usually from the `libnotify` package, and a running desktop session. |
| Windows | Windows PowerShell, included. |

## Dates in the text of a note

A note without a due date shows the dates that its text names when you open it in the dashboard, such as `by March 5`, `3월 5일`, `내일` or `next Friday`. Pick one to set the due date.

- A date without a year is the next one. "Tomorrow" counts from the day the note was made, or from the date of an added line. After you rewrite a note, check the day that is offered.
- `3/4` and `next Friday` have more than one meaning, so you choose the day.
- Reminders work by day. A time in the text is not used.
- To put a note off, use **Snooze**. To change or remove its due date, use **Edit**.

## Phone and browser push

Push notifications are not supported. A browser gets them only from a server that it can reach over HTTPS at any time, and this program has no such server: the dashboard runs on your computer only while you use it. A push would also need a public address, stored subscriptions with their keys, and a way to test and revoke them.
