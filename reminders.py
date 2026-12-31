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
from datetime import date, timedelta
from pathlib import Path

if __name__ == "__main__" and "--profile" in sys.argv[1:-1]:
    # Windows gives every scheduled task the same variables, so the task itself names its profile.
    for _name in ("BRAIN_REPO", "BRAIN_GH_USER"):
        os.environ.pop(_name, None)
    os.environ["BRAIN_PROFILE"] = sys.argv[sys.argv.index("--profile") + 1]

import brain
import digest
import guard
import maintenance
import profiles
import store
import weekly

TITLE = "Second brain"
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
    """Return the overdue notes and those due today, by the same rules as brain.brief."""
    # One date for both steps, so a run across midnight cannot drop yesterday's notes and announce them again.
    on = brain.today()
    snapshot = store.load()
    agenda = brain.agenda(brain.unarchived(snapshot, [r for r in brain.live(snapshot) if brain.is_current(r, on)]), on)
    return agenda["overdue"] + [r for r in agenda["upcoming"] if r["due"] == on]


def message(rows, show_text):
    body = "1 note is due or overdue." if len(rows) == 1 else f"{len(rows)} notes are due or overdue."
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
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", POWERSHELL],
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
    keys = {f"{r['id']} {r['due']} {r.get('snoozed_until', '')}" for r in rows}
    # Keys dated after today mean the clock moved to an earlier time zone. Keep them to avoid a repeat.
    keys |= {k for k in seen if k.split()[1] > brain.today()}
    if keys == seen:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Created before notifying: if the folder cannot be written, fail instead of repeating on every run.
    # shortcut: two runs at the same moment can both notify, add a lock if schedulers ever overlap.
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(sorted(keys), file)
        fresh = keys - seen
        if fresh:
            notify(message(rows, show_text))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return len(rows) if fresh else 0


def remind_weekly():
    """Notify once a week when something waits for the weekly review. Return how many notes and projects, or 0. Only counts are shown."""
    today = date.fromisoformat(brain.today())
    monday = today - timedelta(days=today.weekday())
    path = store.cache_path(store.repository()).with_suffix(".weekly")
    try:
        last = path.read_text("utf-8")
    except (OSError, ValueError):
        last = ""
    # A later week means the clock moved to an earlier time zone.
    if last in (monday.isoformat(), (monday + timedelta(days=7)).isoformat()):
        return 0
    snapshot = store.load()
    proposals = [r for r in digest.kept(snapshot)
                 if r["status"] == "draft" and digest.is_proposal(r)]
    count = len(digest.stale(snapshot, "", today.isoformat())) + len(proposals)
    rows = brain.unarchived(snapshot, brain.live(snapshot))
    # Only the page also lists the projects without a digest. Most of them never want one, and this would repeat every week.
    due = sum(bool(d["last"]) for d in weekly.digests_due(snapshot, {r["project"] for r in rows}, today.isoformat()))
    if not count and not due:
        return 0
    waiting = [f"{'1 note waits' if count == 1 else f'{count} notes wait'} for you in the dashboard."] * bool(count)
    waiting += [f"{'1 project has' if due == 1 else f'{due} projects have'} enough changes for a new digest."] * bool(due)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Opened before notifying: if the file cannot be written, fail instead of repeating on every run.
    with open(path, "a", encoding="utf-8") as file:
        notify("Weekly review: " + " ".join(waiting))
        file.truncate(0)
        file.write(monday.isoformat())
    return count + due


def schedule(show_text=False, weekly=False, maintain=False):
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
    flags = ["--show-text"] * show_text + ["--weekly"] * weekly + ["--maintain"] * maintain
    note = "" if "BRAIN_GH_USER" in env else SIGN_IN + "\n\n"
    if sys.platform == "win32":
        if profile:
            flags += ["--profile", profile]
            env = {k: v for k, v in env.items() if k == "GH_CONFIG_DIR"}
        # cmd reads these as operators or variables, even inside the nested quotes of /TR.
        for value in (*env.values(), python, script):
            if set(value) & set('&|<>^%"\r\n'):
                raise ValueError(f"Setup cannot print a safe command for {value!r}. "
                                 'Use paths and values without & | < > ^ % or ".')
        quiet = Path(python).with_name("pythonw.exe")
        action = subprocess.list2cmdline([str(quiet) if quiet.exists() else python, script, *flags])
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
    parser.add_argument("--profile", default="", help="use this profile, as setup writes it for Windows")
    args = parser.parse_args(argv)
    try:
        if args.profile and args.profile != profiles.chosen():
            raise ValueError("Write the profile as: --profile NAME, or set BRAIN_PROFILE.")
        if args.command:
            print(schedule(args.show_text, args.weekly, args.maintain))
        else:
            try:
                remind(args.show_text)
                if args.weekly:
                    remind_weekly()
            finally:
                # Last, so that a problem here cannot hold back a reminder, and also after a notification that failed.
                if args.maintain:
                    maintenance.daily()
    except subprocess.SubprocessError:
        # The default message repeats the command, which holds the notification text.
        print("error: The notification could not be shown.", file=sys.stderr)
        return 1
    except FileNotFoundError as error:
        print(f"error: {error.filename or 'A required program'} was not found.", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
