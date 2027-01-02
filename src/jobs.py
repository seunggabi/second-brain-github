"""Remember on this computer which scheduled jobs ran, so that a missed one runs once and two workers never share one.

The file holds job names, times and counts, never note text. Nothing here starts by itself: reminders.py calls it from the
scheduler that the user set up. A job key is JOB@PERIOD. It depends only on the job, the moment and the time zone, so
another runner that is given the same time zone gets the same key.

While jobs also run in GitHub Actions (actions.py), the truth is a file on its own branch of the data repository, written
only if nobody else wrote since it was read. The file here is then a copy for --status.
"""
import base64
import json
import os
import random
import re
import sys
import time as clock
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import limits
import maintenance
import store

# How often each job has to succeed. Reminders run on every call, because they remember themselves what they announced.
EVERY = dict(reminders="hour", weekly="week", maintain="day", index="day")
DAYS = dict(day=1, week=7)
# Shorter than the hour between two calls, so the next call can take over from a run that was stopped.
LEASE = timedelta(minutes=30)
RETRIES = 3
# After that a job is tried less often instead of never: what fails all night can work in the morning.
# Less than 3 hours, because it counts from the end of a run and would miss the hourly call by seconds.
PAUSE = timedelta(hours=2, minutes=45)
# A failure must not silence what only announces something.
NOTICES = ("reminders", "weekly")
LONGEST_WAIT = timedelta(days=1)
ERRORS = ("", "offline", "limited", "failed", "stopped")
# index repairs a file of this computer, so every computer needs its own run.
SHARE = ("reminders", "weekly", "maintain")
BRANCH, FILE = "second-brain-jobs", "jobs.json"
# "computer" or "actions". Each announces in its own way.
RUNNER = "computer"
SHARED = """query($owner:String!,$name:String!){repository(owner:$owner,name:$name){id visibility hasIssuesEnabled
ref(qualifiedName:"refs/heads/%s"){id target{oid ... on Commit{file(path:"%s"){object{... on Blob{text}}}}}}}}""" % (BRANCH, FILE)
# done is the key of the last success, and tried the local day that failed counts for.
EMPTY = dict(done="", tried="", success="", next="", wait="", failed=0, count=0, error="", by="", lease=None)


def now():
    return datetime.now(timezone.utc)


def stamp(at):
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def zone_name():
    """Return the name of the time zone of this computer, or its offset if the system does not tell the name."""
    for name in (os.environ.get("TZ", "").lstrip(":"), os.path.realpath("/etc/localtime").rpartition("zoneinfo/")[2]):
        try:
            if name and not name.startswith("/"):
                return ZoneInfo(name).key
        except (ValueError, OSError, KeyError):
            pass
    return datetime.now().astimezone().strftime("%z")


def period(job, at, zone=None):
    """Return the hour in UTC, so that a repeated hour in autumn stays two, or the local day, or the Monday of the week."""
    if EVERY[job] == "hour":
        return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%HZ")
    day = at.astimezone(zone).date()
    return (day - timedelta(days=day.weekday() * (EVERY[job] == "week"))).isoformat()


def today(at, zone=None):
    return at.astimezone(zone).date().isoformat()


def key(job, at, zone=None):
    return f"{job}@{period(job, at, zone)}"


def state_path():
    return store.cache_path(store.repository()).with_suffix(".schedule")


def usable(job, row):
    def moment(value):
        return value == "" or datetime.fromisoformat(value).tzinfo is not None

    def known(value):
        found, _, when = value.partition("@")
        return value == "" or found == job and (EVERY[job] == "hour" or date.fromisoformat(when).isoformat() == when)
    try:
        lease = row["lease"]
        return (set(row) == set(EMPTY) and known(row["done"]) and (row["tried"] == "" or date.fromisoformat(row["tried"])) and row["error"] in ERRORS and row["by"] in ("", "computer", "actions")
                and all(moment(row[k]) for k in ("success", "next", "wait"))
                and all(type(row[k]) is int and row[k] >= 0 for k in ("failed", "count"))
                and (lease is None or bool(re.fullmatch("[0-9a-f]{32}", lease["owner"]) and lease["until"] and moment(lease["until"]))))
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def read():
    """Return {zone, jobs}. A damaged part counts as never run: each job also remembers itself what it announced."""
    path = state_path()
    try:
        state = json.loads(path.read_text("utf-8"))
        rows, names = state["jobs"], {name: state.get(name) for name in ("zone", "shared")}
        return dict({name: value if isinstance(value, str) else "" for name, value in names.items()},
                    jobs={job: rows[job] if usable(job, rows.get(job)) else dict(EMPTY) for job in EVERY})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return dict(zone="", shared="", jobs={job: dict(EMPTY) for job in EVERY})


def ahead(value, at, limit):
    """Say whether a stored time is still to come. One too far away was written before the clock went back."""
    return bool(value) and at < datetime.fromisoformat(value) <= at + limit


def held(row, at):
    # Twice the limit: a clock that goes back a little must not let a second worker in.
    return bool(row["lease"]) and ahead(row["lease"]["until"], at, 2 * LEASE)


def finished(job, row, at, zone=None):
    if EVERY[job] == "hour":
        # On this runner reminders run on every call, but an hour that the other one took is done.
        return row["by"] not in ("", RUNNER) and row["done"] == key(job, at)
    if not row["done"]:
        return False
    current = date.fromisoformat(period(job, at, zone))
    # One period later means an earlier time zone. More than that means that the clock was wrong.
    return current <= date.fromisoformat(row["done"].partition("@")[2]) <= current + timedelta(days=DAYS[EVERY[job]])


def blocked(job, row, at, zone=None):
    """Return why a job does not run at this moment, or an empty text."""
    if held(row, at):
        return "running"
    if finished(job, row, at, zone):
        return "done"
    if EVERY[job] == "hour":
        return ""
    return "waiting" if ahead(row["wait"], at, LONGEST_WAIT) else ""


def next_run(job, row, at, zone=None):
    """Return the earliest moment at which the job can run again."""
    why = blocked(job, row, at, zone)
    if why in ("running", "waiting"):
        return datetime.fromisoformat(row["lease"]["until"] if why == "running" else row["wait"])
    if EVERY[job] == "hour":
        start = at.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        return start + timedelta(hours=1) if row["done"] == key(job, at) else at
    if not why:
        return at
    # The start of a local day, which is 23 or 25 hours away when the clock changes.
    start = datetime.combine(date.fromisoformat(row["done"].partition("@")[2]) + timedelta(days=DAYS[EVERY[job]]), time())
    return start.replace(tzinfo=zone) if zone else start.astimezone()


def shared():
    """Return {zone, jobs, maintenance, ...} from the data repository, or None when jobs run only on this computer.

    Anything else that keeps it from being read is an error, because the other runner may have done the job.
    """
    repo = store.repository()
    owner, name = repo.split("/")
    found = store.graphql(SHARED, owner=owner, name=name)["repository"]
    if not found or found["visibility"] != "PRIVATE":
        raise ValueError("Only private repositories are supported.")
    if not found.get("ref"):
        if RUNNER == "actions":
            raise ValueError("The jobs in GitHub Actions are off.")
        return None
    try:
        target = found["ref"]["target"]
        state = json.loads(target["file"]["object"]["text"])
        ZoneInfo(state["zone"])
        if not all(usable(job, state["jobs"][job]) for job in SHARE):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError("The shared list of jobs cannot be read here, so no shared job runs. Repair it with: "
                         "actions.py on") from None
    # Damaged counts are counted again. They must not keep the jobs from running.
    counts = state.get("maintenance")
    return dict(state, maintenance=counts if maintenance.usable(counts) else None, head=target["oid"], ref=found["ref"]["id"])


def put(found, state):
    """Replace the shared list, or raise Conflict if the other runner wrote since it was read."""
    state = {name: state[name] for name in ("zone", "jobs", "maintenance")}
    try:
        store.graphql(store.COMMIT, input=dict(
            branch=dict(repositoryNameWithOwner=store.repository(), branchName=BRANCH), message=dict(headline="Update jobs"),
            expectedHeadOid=found["head"],
            fileChanges=dict(additions=[dict(path=FILE, contents=base64.b64encode(store.dump(state).encode()).decode())])))
    except store.Unconfirmed:
        # The answer was lost. A lease has its own code, so an equal list can only be this one.
        now_there = shared()
        if not now_there or {name: now_there[name] for name in state} != state:
            raise


def change(job, step, ask=True):
    """Run step(row, at, zone) on the newest state of a job and save what it changed. Return its result."""
    with store.locked(state_path()):
        for attempt in range(store.RETRIES):
            local, asked = read(), ask and job in SHARE
            found = shared() if asked else None
            state, zone = (found, ZoneInfo(found["zone"])) if found else (local, None)
            row, at = state["jobs"][job], now()
            before = dict(row)
            if found and job == "maintain":
                mine = maintenance.read()
                theirs = found["maintenance"]
                if theirs and (not mine or mine["day"] < theirs["day"]):
                    # The other runner did it, so the page here shows its counts.
                    maintenance.save(maintenance.state_path(), theirs)
            result = step(row, at, zone)
            row["next"] = stamp(next_run(job, row, at, zone))
            if found:
                if job == "maintain" and row["success"] != before["success"]:
                    state["maintenance"] = maintenance.read()
                # Only a later "next" is not worth a commit.
                if dict(row, next="") != dict(before, next=""):
                    try:
                        put(found, state)
                    except store.Conflict:
                        if attempt == store.RETRIES - 1:
                            raise
                        clock.sleep(random.uniform(0, 0.2 * 2 ** min(attempt, 4)))
                        continue
                local["jobs"][job] = row
            maintenance.save(state_path(), dict(local, zone=zone_name(), shared=found["zone"] if found else "" if asked else local["shared"]))
            return result


def fail(job, row, at):
    row["failed"] += 1
    if job not in NOTICES and row["failed"] >= RETRIES:
        row["wait"] = stamp(at + PAUSE)


def claim(job, again=False):
    """Take the lease. Return (owner, "") or ("", why not). again starts a job that is done or waits."""
    def step(row, at, zone):
        if held(row, at):
            return "", "running"
        if row["lease"]:
            # That run never came back. It counts, or a job that crashes would start every hour.
            row.update(lease=None, error="stopped")
            fail(job, row, at)
        if again:
            row.update(done="", wait="", failed=0)
        elif why := blocked(job, row, at, zone):
            return "", why
        if row["tried"] != today(at, zone):
            row.update(tried=today(at, zone), failed=0)
        owner = uuid.uuid4().hex
        row.update(wait="", lease=dict(owner=owner, until=stamp(at + LEASE)))
        return owner, ""
    return change(job, step)


def release(job, owner, started=None, **result):
    """started is the moment at which a run that settled the job began."""
    def step(row, at, zone):
        # A run that took longer than its lease may have lost it to another worker.
        if row["lease"] and row["lease"]["owner"] == owner:
            row.update(result, lease=None)
            if result.get("error") == "failed":
                fail(job, row, at)
            if started:
                # The period in which it started: a run across midnight still leaves the new day to do.
                row.update(done=key(job, started, zone), by=RUNNER)
    with limits.foreground():
        change(job, step, ask=bool(read()["shared"]))


def attempt(job, action, again=False):
    """Run action() if the job is due. It returns (settled, count). Return how that went, and raise what it raised.

    An unsettled job had nothing to do yet and is asked again on the next call.
    """
    try:
        return _attempt(job, action, again)
    except store.Offline:
        # Only here: the data repository cannot be reached.
        change(job, lambda row, at, zone: row.update(error="offline"), ask=False)
        return "offline"
    except limits.RateLimited as error:
        if isinstance(error, limits.Deferred):
            # It names only numbers and a time, and the runner has to say why and until when.
            print(error, file=sys.stderr)
        return "limited"


def _attempt(job, action, again):
    started = now()
    # Reminders are what the user waits for, and again means that a person asked.
    optional = job != "reminders" and not again
    try:
        with limits.background(optional):
            owner, why = claim(job, again)
    except OSError:
        # A reminder keeps its own list of what it announced, so a problem with this file cannot hold it back.
        if EVERY[job] == "hour":
            action()
        raise
    if not owner:
        return why
    try:
        with limits.background(optional):
            settled, count = action()
    except store.Offline:
        release(job, owner, error="offline")
        raise
    except limits.RateLimited as error:
        release(job, owner, error="limited", wait=stamp(datetime.fromtimestamp(error.retry_at, timezone.utc)))
        raise
    except Exception:
        release(job, owner, error="failed")
        raise
    except BaseException:
        # Stopped by the user or the system in an orderly way.
        release(job, owner, error="stopped")
        raise
    release(job, owner, started if settled else None, error="", success=stamp(now()), count=count, failed=0)
    return "ran"


def status():
    """Return times and counts for each job. It reads only the local file."""
    state, at, out = read(), now(), []
    for job, row in state["jobs"].items():
        zone = ZoneInfo(state["shared"]) if state["shared"] and job in SHARE else None
        out.append(dict(job=job, key=key(job, at, zone), state=blocked(job, row, at, zone) or "due", success=row["success"],
                        next=stamp(next_run(job, row, at, zone)), failed=row["failed"] if row["tried"] == today(at, zone) else 0,
                        retries=RETRIES, count=row["count"], error=row["error"], by=row["by"]))
    return dict(zone=zone_name(), before=state["zone"], shared=state["shared"], jobs=out)
