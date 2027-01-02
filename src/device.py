"""What this computer last read from GitHub, beside what is there now. The local copy already holds both, so nothing else is stored or sent."""
from datetime import datetime

import limits
import outbox
import store


def state():
    """Compare the commit of the local copy with GitHub. It reads no note, so the copy keeps its commit and time."""
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    repo = store.repository()
    try:
        # First, because an account that lost its access gets the error and not what was read before.
        head, offline = store.repository_info(repo)["defaultBranchRef"]["target"]["oid"], False
    except (store.Offline, limits.RateLimited):
        head, offline = None, True
    cached = store.read_cache(repo)
    mine = cached["head"] if cached else ""
    found = dict(state="offline" if offline else "unknown" if not mine else "current" if mine == head else relation(repo, mine, head), checked_at=now,
                 # Counted now, so it cannot be out of date.
                 not_sent=sum(r["state"] in ("waiting", "unclear") for r in outbox.waiting()))
    if mine:
        read = datetime.fromtimestamp(store.cache_path(repo).stat().st_mtime).astimezone()
        found.update(revision=mine, last_read=read.isoformat(timespec="seconds"))
    return dict(found, **(dict(revision_on_github=head) if head else {}))


def relation(repo, mine, head):
    try:
        ahead = store.api(f"repos/{repo}/compare/{mine}...{head}?per_page=1")["status"] == "ahead"
    except (store.Offline, limits.RateLimited):
        return "unknown"
    except RuntimeError as error:
        if not getattr(error, "missing", False):
            raise
        # GitHub no longer has the commit, so the history was written again.
        ahead = False
    return "behind" if ahead else "diverged"


def clear():
    """Remove the local copy, and with it the revision and the time. The next read makes a new one."""
    store.cache_path(store.repository()).unlink(missing_ok=True)
    return dict(status="The local copy was removed. The next read makes a new one.")
