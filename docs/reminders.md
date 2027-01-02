# Reminders

Get one desktop notification when notes are due today or overdue. Nothing runs until you run it or schedule it yourself. Get the code and set `BRAIN_REPO` and `BRAIN_GH_USER` as described in [Command line](cli.md).

```sh
.venv/bin/python src/reminders.py
```

The notification shows only how many notes are due, because it can appear on a locked screen. To include the first line of up to three notes, add `--show-text`. Other users of a shared computer may be able to read that text while the notification command runs.

A task with a [time](cli.md#due-dates-with-a-time) is announced on its day and once more by the first run after its time, so with the hourly schedule up to an hour later. An event with a time is announced only on its day.

The same notes are not announced twice. A new one that becomes due, a changed due date or a finished snooze brings one new notification. Done, trashed and deprecated notes are left out.

A date can be the day of an event instead of a day to finish something by: `remember`, `append` and `update` take `when_kind` with `event`, and the dashboard offers both for a date in the text. An event is announced on its day as an event, is never overdue and passes by itself. An event that repeats is then shown and announced on its next date. A decision cannot be an event. The note keeps the tag `when:event`, so that every version of this program, exports and imports keep it. Versions without this feature treat the date as a due date. `when_kind` with `valid_until` stores the date as the end of what the note says. The kind `wake` of the original server, a plain reminder, is stored as a due date, because the original only keeps the word and treats the two alike. The word is not kept here, and without a kind the date is `due`.

## Run it every hour

```sh
.venv/bin/python src/reminders.py setup
```

This prints the launchd, cron or Task Scheduler setup for your system. It installs nothing. Add `--show-text` to schedule that variant.

Each [profile](cli.md#profiles-for-several-accounts) has its own schedule. Run `setup` once for each, with `BRAIN_PROFILE` set.

Add `--weekly` to also get one notification a week when digests wait for a yes, notes may be out of date or projects that already have a digest have enough changes for a new one. It shows only counts. Look at them under **This week** and **Needs a look** in the dashboard. Nothing is changed or written for you.

Add `--maintain` to also run the [daily check](#daily-check), and `--index` to check the local copy of your notes once a day. The flags can be combined, for example `reminders.py setup --weekly --maintain --index`.

A scheduler does not see the variables of your terminal, such as `GH_TOKEN`. Sign in with `gh auth login` so that scheduled runs can read your notes. If `gh` has several accounts, set `BRAIN_GH_USER` to the one that reads your notes before you run `setup`. If a scheduled run shows nothing, run `reminders.py` by hand to see the error.

On Windows, `setup` refuses paths and values that contain `&`, `|`, `<`, `>`, `^`, `%` or a quote.

A computer that is asleep or switched off shows nothing. The next run announces what became due in the meantime. See [Missed jobs](#missed-jobs).

| System | Needs |
| --- | --- |
| macOS | `osascript`, included. Allow notifications for Script Editor if none appear. |
| Linux | `notify-send`, usually from the `libnotify` package, and a running desktop session. |
| Windows | Windows PowerShell, included. |

## Daily check

```sh
.venv/bin/python src/maintenance.py
```

This counts what waits for you: links, patterns and summaries to confirm, notes that may be out of date, notes that name a day, notes [held for review](cli.md#review-held-notes) and projects that need a digest. It also says how many of them are new today. A plus sign after a number means that there can be more, because the lists have a limit. **This week** in the dashboard uses the last run.

- It changes no note and confirms nothing. Proposals stay out of search and recall until you say yes.
- It keeps one small file beside the local copy of your notes, one for each profile, with codes, days and counts. The file holds no text and no names.
- Running it again on the same day changes nothing unless your notes changed. On the first run nothing counts as new. A proposal that was gone for up to 30 days is not new again.
- With `--maintain` the hourly run does it once a day. After a failure, or when the computer was off, the next run does it. After 3 failures it is tried every 3 hours. It shows no notification.

## Missed jobs

```sh
.venv/bin/python src/reminders.py --status
.venv/bin/python src/reminders.py --weekly --maintain --index --dry-run
.venv/bin/python src/reminders.py --retry maintain
```

`--status` shows when each job last succeeded, when it can run next, how many items it counted and how often it failed. `--dry-run` shows which jobs would run now. Both only read a file on this computer. `--retry` runs one job now, also when it is done or waits.

| Job | Flag | Runs | What it does |
| --- | --- | --- | --- |
| `reminders` | always | on every call | Announces notes that became due |
| `weekly` | `--weekly` | until it was announced, once a week | Announces what waits for your review |
| `maintain` | `--maintain` | once a day | The daily check |
| `index` | `--index` | once a day | Compares the local copy of your notes with GitHub's checksums, fetches damaged parts again and computes the missing vectors if the search model is already here |

- After sleep or a stopped program, each missed job runs once, not once for each missed hour or day.
- Two runs at the same moment: one does the job and the other leaves it. This lock does not work on Windows. There, Task Scheduler does not start a task that still runs, but a run by hand can cross with it.
- A run that was stopped holds its job for at most 30 minutes. It counts as a failure.
- After 3 failures on one day `maintain` and `index` are tried every 3 hours for the rest of that day, or at once with `--retry`. The two notices are never held back by failures. Being offline does not count, and neither does a request limit of GitHub.
- Days follow the time zone of the computer. After a move to an earlier time zone a job does not run a second time for the same day.
- One small file for each notes repository, beside the local copy, holds job names, times and counts. If it is damaged, each job runs again, and what was already announced is not announced twice.
- No job changes a note. Sorting notes into projects or tags needs a language model, so no job does it.
- Vectors for search by meaning are kept only in the memory of each program, so there is no file of them to repair. No job downloads the search model.

## While the computer is off

GitHub Actions can run the same jobs in your private notes repository. It is off until you turn it on.

```sh
.venv/bin/python src/actions.py on
.venv/bin/python src/actions.py off
```

`on` shows the workflow file with its permissions and writes it only after you type `yes`. `off` removes the file and the branch with the list of jobs. A public repository is refused at setup and again at each run, but `off` works there too. If GitHub does not accept the file, allow your sign-in to write workflows with `gh auth refresh --hostname github.com --scopes workflow`.

| Job | What the workflow does |
| --- | --- |
| Due notes | Opens one issue for each due date of a note. A task with a time gets a second one after its time, which replaces the first. It closes the issue after you resolve, move, snooze or delete the note. |
| Weekly review | Opens one issue that says how many notes wait and how many projects need a digest. Which ones is under **This week** in the dashboard. It writes no digest, because that needs a model. |
| Notes from a phone | Saves the notes that you sent [as an issue](cli.md#notes-from-a-phone), comments on the issue and closes it. A note that is already due gets its own issue in the same run. |
| Daily check | Only counts. The dashboard shows the result after the next `reminders.py` run on your computer. |

- **GitHub mails the text of an issue to you and shows it in its app.** The title is the notice of a local reminder, such as "1 note is due or overdue." The text holds the due date and the ID of the note. It never holds the text of a note or the name of a project.
- If you close an issue yourself, the note stays due and the issue is not opened again. If the workflow closed it and the note becomes due again, for example because you reopen it, you get a new one.
- The log of a run shows only job names, results and counts. An error shows only its kind.
- The workflow may write to this repository and its issues, and to nothing else. `contents: write` is needed for the list of jobs and for new notes from a phone. GitHub cannot limit it further, so it would also allow changing other notes. No job does that.
- Only your own issues and those of the owner of the repository become notes there. The logins that you allowed with `phone_import --allow` count only on your computer.
- **The file names the GitHub login of the account that ran `on`**, because the workflow itself runs as an app. Everybody who can read the repository can read it. Only issues of that login count as your own text. What another owner wrote is text by others. Run `on` again after you change your login.
- The program comes from the public repository at one fixed commit, which the file names. It does not update by itself. Run `actions.py on` again to move to the newest commit of the main branch, and look at the file before you type `yes`.

### One list for both

While this is on, your computer and GitHub share one list: the file `jobs.json` on the branch `second-brain-jobs`. It holds job names, times, counts and codes, never note text, and shares no history with your notes. A job that one runner did is done for the other. Due notes go to the runner that comes first in each hour, so while your computer runs them, you get a notification there and no issue. A note that was announced on the computer can still get an issue later, while the computer is off, and the computer announces a note once more that already has an issue.

- If the list cannot be read, the shared jobs do not run. `actions.py on` repairs a damaged list.
- Days follow the time zone of the computer that ran `on`. Run it again after you move.
- `index` is not shared, because it checks the copy on one computer.
- On Windows, Python may not know the names of time zones. Then the shared jobs do not run there.
- Each run adds small commits to that branch.

### Minutes

Calculated, not measured: one run each hour is 744 runs in a month of 31 days. GitHub [rounds each job up to a full minute](https://docs.github.com/en/billing/reference/actions-runner-pricing), so that is 744 minutes if a run takes less than a minute, and 1,488 if it takes up to two. Compare that with the minutes that your plan includes for private repositories, which GitHub shows in your billing settings. GitHub can start a scheduled run late or skip one. The next run then does what was missed.

## Dates in the text of a note

A note without a due date shows the dates that its text names when you open it in the dashboard, such as `by March 5`, `3월 5일`, `내일` or `next Friday`. Pick one to set the due date. **This week** lists the newest notes that name a later day.

- A date without a year is the next one. "Tomorrow" counts from the day the note was made, or from the date of an added line. After you rewrite a note, check the day that is offered.
- `3/4` and `next Friday` have more than one meaning, so you choose the day.
- Reminders work by day. A time in the text is not used.
- To put a note off, use **Snooze**. To change or remove its due date, use **Edit**.

## Messages of your browser

A browser can show the reminders in place of the notification of your system. This is off until you click **Turn on in this browser** under **Settings** in the dashboard, and your browser asks for permission only after that click. It needs the [hourly schedule](#run-it-every-hour) too, and Node.js 18.3 or newer, which setup uses anyway.

- **The push service of your browser's maker carries each message**, for example that of Google, Mozilla or Apple. It is encrypted for your browser ([RFC 8291](https://www.rfc-editor.org/rfc/rfc8291)), so the service cannot read it. The service does see when a message is sent, its size, and the network address of your computer.
- A message says only that something is due. It never holds the text or the title of a note, or the name of a project, also with `--show-text`. Click it to see the notes in the dashboard, which has to be running. The link for signing in is not in the message, so without an open dashboard the page asks for it.
- **You are told once.** When a push service took the message, your system shows no notification, and the message shows only while the browser runs, or when it starts within a day. When no service took it in time, your system shows the notification as before. If the answer of a service gets lost after it took the message, you can see both.
- Every browser that you turn on shows the message. Up to ten can be on, and the setting counts for all [profiles](cli.md#profiles-for-several-accounts) of this computer. The weekly notice stays a notification of your system.
- **Send a test** sends one to this browser. **Turn off** also removes its address, and the private key goes with the last browser. A browser that its push service no longer knows is removed by itself.
- The key and the addresses of the browsers are in `~/.second-brain-github/push.json`, which only your user account can read. They are never in your notes repository, a log or an error message.
- Messages are sent only over HTTPS to a public address. An address of your computer or of a private network is refused, and no redirect is followed.
- If you start the dashboard on another port, turn it on there again: to a browser that is another site.
- **A phone cannot use this yet.** A browser takes push messages only on a page with an HTTPS address, or on the computer itself, and the dashboard answers only at `127.0.0.1`. An iPhone also needs a web app manifest, which the page does not have.
