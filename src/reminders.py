"""Show one desktop notification when notes become due. Run it from your own scheduler.

The notification holds only a count unless you pass --show-text.
"""
import argparse
import html
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

if __name__ == "__main__" and "--profile" in sys.argv[1:-1]:
    # Windows gives every scheduled task the same variables, so the task itself names its profile.
    for _name in ("BRAIN_REPO", "BRAIN_GH_USER"):
        os.environ.pop(_name, None)
    os.environ["BRAIN_PROFILE"] = sys.argv[sys.argv.index("--profile") + 1]
    if "--cache" in sys.argv[1:-1]:
        os.environ["BRAIN_CACHE_DIR"] = sys.argv[sys.argv.index("--cache") + 1]

import brain
import digest
import guard
import jobs
import maintenance
import profiles
import push
import store
import watch
import weekly

TITLE = "Second brain"
TASK_LENGTH = 261
SIGN_IN = ("Scheduled runs do not get GH_TOKEN. Sign in with: gh auth login. With several accounts, set "
           "BRAIN_GH_USER to the one that reads your notes and run setup again.")
# The text arrives in environment variables, so no note is ever part of the PowerShell source.
POWERSHELL = """Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Visible = $true
$icon.ShowBalloonTip(10000, $env:REMINDER_TITLE, $env:REMINDER_BODY, 'Info')
Start-Sleep -Seconds 10
$icon.Dispose()"""


def due_notes():
    """Return the overdue notes, those due today and the events of today, by the same rules as brain.brief."""
    # One date for both steps, so a run across midnight cannot drop yesterday's notes and announce them again.
    on = brain.today()
    snapshot = store.load()
    agenda = brain.agenda(brain.unarchived(snapshot, [r for r in brain.live(snapshot) if brain.is_current(r, on)]), on)
    return agenda["overdue"] + [r for r in agenda["upcoming"] if brain.tasks.day_here(r) == on]


def revision(row):
    """Name one due date of a note, without its text. It changes at the time of a note that has one, which reminds once more."""
    at = brain.tasks.due_at(row)
    passed = at and at < brain.tasks.now() and not brain.is_event(row)
    return f"{row['id']} {row['due']}{'T' + row['due_time'][:5] if passed else ''} {row.get('snoozed_until') or ''}"


def message(rows, show_text):
    events = sum(map(brain.is_event, rows))
    due = len(rows) - events
    body = " ".join([*["1 note is due or overdue." if due == 1 else f"{due} notes are due or overdue."] * bool(due),
                     *["1 event is today." if events == 1 else f"{events} events are today."] * bool(events)])
    if not show_text:
        return body
    lines = []
    for row in rows[:3]:
        line = guard.redact(row["text"].strip().split("\n")[0])
        lines.append(re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", " ", line)[:60])
    return "\n".join([body, *lines])


def notify(body):
    """Hand the text to the system as data: never through a shell or inside a script."""
    options = dict(check=True, capture_output=True, timeout=30)
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", "on run argv",
                        "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
                        "-e", "end run", "--", body, TITLE], **options)
    elif sys.platform == "win32":
        subprocess.run([store.program("powershell"), "-NoProfile", "-NonInteractive", "-Command", POWERSHELL],
                       env=dict(os.environ, REMINDER_TITLE=TITLE, REMINDER_BODY=body),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options)
    else:
        # Some notification servers read the body as markup. notify-send also expands escapes such as \074 to <.
        body = html.escape(body, quote=False).replace("\\", "\\\\")
        subprocess.run(["notify-send", "--", TITLE, body], **options)


def remind(show_text=False):
    """Notify if a note became due since the last notification. Return the number of due notes, or 0."""
    rows = due_notes()
    path = store.cache_path(store.repository()).with_suffix(".reminded")
    try:
        stored = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        stored = []
    # Anything but a list of our keys is ignored, so a damaged file cannot stop every run.
    seen = {k for k in stored if isinstance(k, str) and len(k.split()) > 1} if isinstance(stored, list) else set()
    # A new due date or a finished snooze makes a new key. The file holds no note text.
    keys = set(map(revision, rows))
    # Keys dated after today mean the clock moved to an earlier time zone. Keep them to avoid a repeat.
    keys |= {k for k in seen if k.split()[1][:10] > brain.today()}
    if keys == seen:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Created before notifying: if the folder cannot be written, fail instead of repeating on every run.
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(sorted(keys), file)
        fresh = keys - seen
        # One way or the other, never both.
        if fresh and not push.send(push.DUE):
            notify(message(rows, show_text))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return len(rows) if fresh else 0


def announced(today):
    """Say whether the weekly review was announced this week."""
    monday = today - timedelta(days=today.weekday())
    try:
        last = store.cache_path(store.repository()).with_suffix(".weekly").read_text("utf-8")
    except (OSError, ValueError):
        return False
    # A later week means the clock moved to an earlier time zone.
    return last in (monday.isoformat(), (monday + timedelta(days=7)).isoformat())


def remind_weekly():
    """Notify once a week when something waits for the weekly review. Return how many notes and projects, or 0. Only counts are shown."""
    today = date.fromisoformat(brain.today())
    monday = today - timedelta(days=today.weekday())
    path = store.cache_path(store.repository()).with_suffix(".weekly")
    if announced(today):
        return 0
    count, due, text = review(store.load(), today)
    if not text:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Opened before notifying: if the file cannot be written, fail instead of repeating on every run.
    with open(path, "a", encoding="utf-8") as file:
        notify(text)
        file.truncate(0)
        file.write(monday.isoformat())
    return count + len(due)


def review(snapshot, today):
    """Return how many notes wait, the digests that are due, and the notice with only their numbers, or an empty text."""
    proposals = [r for r in digest.kept(snapshot)
                 if r["status"] == "draft" and digest.is_proposal(r)]
    count = len(digest.stale(snapshot, "", today.isoformat())) + len(proposals)
    rows = brain.unarchived(snapshot, brain.live(snapshot))
    # Only the page also lists the projects without a digest. Most of them never want one, and this would repeat every week.
    due = [d for d in weekly.digests_due(snapshot, {r["project"] for r in rows}, today.isoformat()) if d["last"]]
    waiting = [f"{'1 note waits' if count == 1 else f'{count} notes wait'} for you in the dashboard."] * bool(count)
    waiting += [f"{'1 project has' if len(due) == 1 else f'{len(due)} projects have'} enough changes for a new digest."] * bool(due)
    return count, due, "Weekly review: " + " ".join(waiting) if waiting else ""


def actions(show_text=False, again=False):
    """Return what each job does, as (settled, count)."""
    def weekly_review():
        count = remind_weekly()
        # With nothing to say the week stays open, so what comes up on Wednesday is still announced.
        return bool(count) or announced(date.fromisoformat(brain.today())), count

    def maintain():
        maintenance.run() if again else maintenance.daily()
        return True, sum(maintenance.summary()["waiting"].values())
    return dict(reminders=lambda: (True, remind(show_text) + watch.announce()), weekly=weekly_review, maintain=maintain,
                index=lambda: (True, maintenance.check_index()))


def problem(error):
    if isinstance(error, subprocess.SubprocessError):
        # The default message repeats the command, which holds the notification text.
        return "The notification could not be shown."
    if isinstance(error, FileNotFoundError):
        return f"{error.filename or 'A required program'} was not found."
    return str(error)


def run(names, show_text=False, again=False):
    """Run the jobs that are due, each on its own, so that one that fails cannot hold back another. Return the exit code."""
    work, errors = actions(show_text, again), {}
    for name in names:
        try:
            how = jobs.attempt(name, work[name], again)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            errors[problem(error)] = None
            continue
        if how == "offline":
            print("GitHub was not reached. The next run tries again.", file=sys.stderr)
            break
        if again:
            print(f"{name}: {how}")
        elif name == "reminders" and how == "done":
            print("reminders: done in this hour by GitHub Actions", file=sys.stderr)
        elif how in ("limited", "waiting"):
            print(f"{name}: {how}. See reminders.py --status", file=sys.stderr)
    for text in errors:
        print(f"error: {text}", file=sys.stderr)
    return int(bool(errors))


def show(names=None):
    """Print times and counts of the jobs, or with names whether each would run now. It changes nothing."""
    def local(value):
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M") if value else "never"
    found = jobs.status()
    moved = f" (at the last run: {found['before']})" if found["before"] not in ("", found["zone"]) else ""
    print(f"Time zone: {found['zone']}{moved}")
    if found["shared"]:
        print(f"Shared with GitHub Actions in the time zone {found['shared']}, as of the last run here.")
    for row in found["jobs"]:
        if names is None:
            print(f"{row['job']}: {row['state']}, last success {local(row['success'])}, next {local(row['next'])}, "
                  f"count {row['count']}, failed {row['failed']}" + f" of {row['retries']}" * (row["job"] not in jobs.NOTICES) + f", last problem: {row['error']}" * bool(row["error"]))
        elif row["job"] in names:
            print(f"{row['key']}: " + ("would run" if row["state"] == "due" else f"{row['state']}, next {local(row['next'])}"))


def schedule(show_text=False, weekly=False, maintain=False, index=False):
    """Return instructions for running this every hour. Nothing is installed."""
    repo = store.repository()
    env = {name: os.environ[name] for name in ("BRAIN_PROFILE", "BRAIN_GH_USER", "BRAIN_CACHE_DIR", "GH_CONFIG_DIR")
           if os.environ.get(name)}
    # Schedulers start in another folder.
    for name in ("BRAIN_CACHE_DIR", "GH_CONFIG_DIR"):
        if name in env:
            env[name] = os.path.abspath(env[name])
    env = dict(BRAIN_REPO=repo, **env)
    python, script = sys.executable, str(Path(__file__).resolve())
    # Each profile gets its own schedule. One name for all would replace the schedule of the other profile.
    profile, own = profiles.chosen(), f"-{profiles.chosen()}" * bool(profiles.chosen())
    flags = ["--show-text"] * show_text + ["--weekly"] * weekly + ["--maintain"] * maintain + ["--index"] * index
    note = "" if "BRAIN_GH_USER" in env else SIGN_IN + "\n\n"
    if sys.platform == "win32":
        cache, usual = "", Path.home() / ".cache" / "second-brain-github" / "profiles" / profile
        if profile:
            # Also the usual folder: the schedule without a profile can set another BRAIN_CACHE_DIR for every task.
            cache = env.get("BRAIN_CACHE_DIR", str(usual))
            flags += ["--profile", profile, "--cache", cache]
            env = {k: v for k, v in env.items() if k == "GH_CONFIG_DIR"}
        # cmd reads these as operators or variables, even inside the nested quotes of /TR.
        for value in (*env.values(), python, script, *flags):
            if set(value) & set('&|<>^%"\r\n'):
                raise ValueError(f"Setup cannot print a safe command for {value!r}. "
                                 'Use paths and values without & | < > ^ % or ".')
        quiet = Path(python).with_name("pythonw.exe")
        program = [str(quiet) if quiet.exists() else python, script]
        action = subprocess.list2cmdline([*program, *flags])
        # Microsoft limits the path in /TR to 262 characters and does not say whether arguments count. Not tried on Windows.
        if len(action) > TASK_LENGTH and cache and Path(cache) == usual:
            # The task finds the usual folder without its name.
            note += ("This task leaves out the cache folder, because its command would be too long. "
                     "It uses the usual folder unless BRAIN_CACHE_DIR is set.\n\n")
            cache, action = "", subprocess.list2cmdline([*program, *flags[:-2]])
        if len(action) > TASK_LENGTH:
            raise ValueError(f"The command of this task has {len(action)} characters, and Windows may take only {TASK_LENGTH}. "
                             f"Python and the script take {len(subprocess.list2cmdline(program))}. "
                             + (f"The cache folder takes {len(cache)}. Choose fewer options or a shorter BRAIN_CACHE_DIR."
                                if cache else "Choose fewer options."))
        lines = [f"setx {name} {subprocess.list2cmdline([value])}" for name, value in env.items()]
        task = subprocess.list2cmdline(["schtasks", "/Create", "/SC", "HOURLY", "/TN", f"SecondBrainReminders{own}",
                                        "/TR", action])
        return note + "\n".join(["Run these in Command Prompt, then sign out and in so the task sees the variables:",
                          "", *lines, task, "", f"Remove it with: schtasks /Delete /TN SecondBrainReminders{own}"])
    # Schedulers start with a short PATH that usually misses gh.
    gh = shutil.which("gh")
    env["PATH"] = os.pathsep.join(dict.fromkeys(
        [*([str(Path(gh).parent)] if gh else []), "/usr/local/bin", "/usr/bin", "/bin"]))
    command = [python, script, *flags]
    if sys.platform != "darwin":
        for name in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS"):
            if os.environ.get(name):
                env[name] = os.environ[name]
    # A line break would add lines to the crontab or to the commands the user copies.
    for value in (*env.values(), python, script):
        if "\n" in value or "\r" in value:
            raise ValueError(f"Setup cannot use a value with a line break: {value!r}")
    if sys.platform == "darwin":
        plist = plistlib.dumps(dict(Label=f"local.second-brain.reminders{own}", ProgramArguments=command,
                                    EnvironmentVariables=env, StartInterval=3600, RunAtLoad=True,
                                    StandardErrorPath=str(Path.home() / f"Library/Logs/second-brain-reminders{own}.log")
                                    )).decode()
        target = f"~/Library/LaunchAgents/local.second-brain.reminders{own}.plist"
        return (f"{note}Save this as {target}\n\n{plist}\nStart it with: launchctl bootstrap gui/$(id -u) {target}\n"
                f"Stop it with: launchctl bootout gui/$(id -u) {target}")
    words = [f"{name}={shlex.quote(value)}" for name, value in env.items()] + [shlex.join(command)]
    # cron turns an unescaped % into a line break.
    line = "0 * * * * " + " ".join(words).replace("%", "\\%")
    return (f"{note}Run crontab -e and add this line. notify-send needs your desktop session to be running.\n\n{line}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="reminders.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("command", nargs="?", choices=["setup"], help="print how to schedule the reminders")
    parser.add_argument("--show-text", action="store_true",
                        help="include the first line of up to 3 notes, which can appear on a locked screen")
    parser.add_argument("--weekly", action="store_true",
                        help="also notify once a week when notes wait for your review")
    parser.add_argument("--maintain", action="store_true",
                        help="also count once a day what waits for you. No note is changed")
    parser.add_argument("--index", action="store_true",
                        help="also check once a day the local copy that searches use, and repair it")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="show which jobs would run now, and run none")
    mode.add_argument("--status", action="store_true", help="show times and counts of every job")
    mode.add_argument("--retry", choices=list(jobs.EVERY), help="run this job now, also when it is done or waits")
    parser.add_argument("--profile", default="", help="use this profile, as setup writes it for Windows")
    parser.add_argument("--cache", default="", help="use this folder for the local copies of --profile, as setup writes it for Windows")
    args = parser.parse_args(argv)
    try:
        if args.cache and os.path.abspath(args.cache) != os.path.abspath(os.environ.get("BRAIN_CACHE_DIR", "")):
            raise ValueError("Write the folder as: --profile NAME --cache FOLDER, or set BRAIN_CACHE_DIR.")
        if args.profile and args.profile != profiles.chosen():
            raise ValueError("Write the profile as: --profile NAME, or set BRAIN_PROFILE.")
        names = ["reminders"] + ["weekly"] * args.weekly + ["maintain"] * args.maintain + ["index"] * args.index
        if args.command:
            if args.dry_run or args.status or args.retry:
                raise ValueError("Use setup without --dry-run, --status and --retry.")
            print(schedule(args.show_text, args.weekly, args.maintain, args.index))
        elif args.status or args.dry_run:
            show(names if args.dry_run else None)
        else:
            return run([args.retry] if args.retry else names, args.show_text, bool(args.retry))
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {problem(error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
