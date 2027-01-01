"""What is excluded, asked in the way that the callers ask it (#261).

One table of made-up settings and questions. ask_...() below is the only part that knows which function answers, so the same
table can be put to the old code and to the new one. An answer that looks wrong is held too, and marked with ODD.

An answer names the callers only where they differ: "hidden: feed; shown: list name" means that feed.py says hidden.
"""
import ast
import json
import os
import re
import subprocess
import unicodedata
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

import brain
import dashboard
import feed
import excluded
import hook
import organize
import preferences
import profiles
import projects
import sources
import store
import weekly
from tests import test_hook

SRC = Path(__file__).resolve().parents[1] / "src"
SAID = test_hook.ONE + " " + test_hook.TWO
OLD = "2020-01-01T00:00:00+00:00"
# Before every note of a test, whatever the second is in which it runs.
YESTERDAY = (datetime.now().astimezone() - timedelta(days=1)).isoformat(timespec="seconds")


def grouped(answers):
    """Return the one answer of all callers, or who gave which."""
    found = {}
    for who, answer in answers.items():
        found.setdefault(answer, []).append(who)
    return next(iter(found)) if len(found) == 1 else "; ".join(f"{answer}: {' '.join(who)}" for answer, who in sorted(found.items()))


class World(test_hook.HookTest):
    """A made-up home folder. The questions go through the functions that the program itself calls."""

    def begin(self, row):
        excluded.searched.cache_clear()
        self.addCleanup(excluded.searched.cache_clear)
        quiet = patch.object(profiles, "_announced", True)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.turns = 0
        self.base = self.home / ".second-brain-github"
        self.base.mkdir()
        for path in ("reader", "work/acme", "work/acme/inner", "work/tools", "clients/zeta", "clients/deep/omega", *row.repositories):
            self.repository(path)
        for path in ("work/acme/docs", "clients/plain", *row.folders):
            (self.home / path).mkdir(parents=True, exist_ok=True)
        (self.home / "short").symlink_to(self.home / "work" / "acme")
        self.worktree(self.home / "trees" / "branch")
        (self.home / ".claude").mkdir(exist_ok=True)
        (self.home / ".claude" / "settings.json").write_text("hook.py --client claude --event end")
        self.note("reader", "Plain reader")
        for name, *aliases in row.named:
            self.note(name, f"Plain {name}")
            organize.set_project(name, "About it.", aliases=aliases, apply=True)
        self.write("shared", row.shared)
        if row.profile:
            (self.base / "profiles" / "work").mkdir(parents=True)
            os.environ.update(BRAIN_PROFILE="work", BRAIN_GH_USER="user")
        for step, value in row.steps:
            if step == "take out":
                dashboard.configure(dict(include=value))
            elif step == "add":
                preferences.change("excluded", add=[value], apply=True)
            elif step == "leave out":
                dashboard.configure(dict(exclude=value))
            elif step == "dangle":
                (dict(shared=self.base, own=hook.home())[value] / "hooks.json").symlink_to(self.home / "gone")
            elif step == "switch":
                dashboard.configure(dict(review=value))
            elif step == "rename":
                brain.move_project(*value, apply=True)
            elif step == "damage":
                (self.home / value).mkdir()
                (self.home / value / ".git").write_text("gitdir: ../nowhere")
            elif step == "blur":
                # A link that cannot be read, as realpath() of Python 3.13 and later takes it. Before, it raised an error.
                link, real = self.home / value, os.path.realpath
                link.symlink_to(self.home / "clients" / "zeta")

                def realpath(path, **way):
                    at = next((p for p in (Path(path), *Path(path).parents) if p.name == link.name and real(p.parent) == str(link.parent)), None)
                    return str(link / Path(path).relative_to(at)) if at else real(path, **way)
                blur = patch.object(os.path, "realpath", realpath)
                blur.start()
                self.addCleanup(blur.stop)
            elif step == "bare":
                store_of = self.home / f"{value}.git"
                self.worktree(self.home / "trees" / "side", "side", store_of)
                (store_of / "config").write_text("[core]\n\tbare = true\n")
            elif step == "link":
                for at, to in value:
                    # One that starts with a dot stays relative, and Path would drop the dot.
                    os.symlink(to if to.startswith(".") else self.home / to, self.home / at)
            elif step == "remove":
                # Out of the way, as a removed worktree or a disk that is not plugged in.
                (self.home / value).rename(self.home / f"away-{self.turn()}")
            elif step == "close":
                self.addCleanup((self.home / value).chmod, 0o700)
                (self.home / value).chmod(0)
            else:
                self.write(step, value)

    def write(self, which, value):
        file = dict(shared=self.base / "hooks.json", own=hook.home() / "hooks.json", record=hook.home() / "hooks.shared.json")[which]
        if value is None:
            file.unlink(missing_ok=True)
        else:
            file.write_text((value if isinstance(value, str) else json.dumps(value)).replace("HOME", str(self.home)), "utf-8")

    def note(self, project, text, *others):
        row = dict(store.new_entry(text, project), tags=[brain.MEMBER + name for name in others])
        store.mutate(lambda snapshot: (None, {row["id"]: row}))
        return row

    def failed(self, before):
        return bool(re.search(r"(?:Error|Waits) at", self.log_text()[before:]))

    def log_text(self):
        file = hook.home() / "hooks.log"
        return file.read_text("utf-8") if file.exists() else ""

    # ---- the questions ----

    def ask_recall(self, folder, project=None):
        """May a session in this folder get the notes of its project?"""
        text = f"Known {self.turn()}"
        self.note(project or Path(folder).name, text)
        before = len(self.log_text())
        with patch.object(hook.subprocess, "Popen"):
            shown = text in self.context(cwd=str(self.home / folder))
        return "yes" if shown else "error" if self.failed(before) else "no"

    def ask_log(self, folder):
        """Does the log say what to repair after a session could not start?"""
        before = len(self.log_text())
        with patch.object(hook.subprocess, "Popen"):
            self.context(cwd=str(self.home / folder))
        line = self.log_text()[before:]
        return "what to repair" if "is not valid" in line else "only the place" if line else "nothing"

    def ask_capture(self, folder):
        """Is a session in this folder saved?"""
        before, turn = len(self.log_text()), self.turn()
        typed = dict(test_hook.claude(f"{SAID} {turn}"), cwd=str(self.home / folder))
        rows = self.finish("claude", session_id=f"s{turn}", cwd=str(self.home / folder),
                           transcript_path=self.transcript("claude", typed, name=f"{turn}.jsonl"))
        return "yes" if any(f"{SAID} {turn}" in r["text"] for r in rows) else "error" if self.failed(before) else "no"

    def ask_hidden(self, name):
        """Is this project left out of what nobody asked for by its name? Six callers put the pieces together themselves."""
        both, own = self.note("reader", f"Also {self.turn()}", name), self.note(name, f"Own {self.turn()}")
        snapshot, out = store.load(), {}

        def said(read, names):
            try:
                return "hidden" if store.composed(name) in map(store.composed, read(names)) else "shown"
            except ValueError:
                return "unknown"
        out["list"] = said(lambda _: organize.left_out(snapshot), None)
        out["name"] = said(organize.excluded, {name})
        try:
            found, unsure = feed.current(["reader"])
            out["feed"] = "unknown" if both["id"] in unsure else "shown" if both["id"] in found else "hidden"
        except RuntimeError:
            out["feed"] = "unknown"
        with patch.object(hook.subprocess, "Popen"):
            context = self.context(cwd=str(self.home / "reader"))
        out["recall"] = "shown" if both["text"] in context else "hidden" if "Plain reader" in context else "unknown"
        # A second note after this one in the order of the week tells "hidden" and "unknown" apart.
        on = brain.today()
        first = dict(own, created_at=OLD, updated_at=OLD)
        rest = (dict(store.new_entry("Plain", "reader"), created_at=OLD, updated_at=OLD) for _ in iter(int, 1))
        monday = datetime.fromisoformat(on).date()
        monday = (monday - timedelta(days=monday.weekday())).isoformat()
        other = next(r for r in rest if weekly.key(monday, r["id"]) > weekly.key(monday, own["id"]))
        found = weekly.older(snapshot, [first, other], on)
        out["week"] = "unknown" if not found else "shown" if found["id"] == own["id"] else "hidden"
        store.recalls_path().unlink(missing_ok=True)
        brain.count_recalls(snapshot, [own, next(r for r in brain.live(snapshot) if r["text"] == "Plain reader")])
        counted = brain.activity.recalled(store.recalls_path()) or {}
        out["count"] = "shown" if own["id"] in counted else "hidden" if counted else "unknown"
        return grouped(out)

    def ask_waiting(self, project, folder="work/tools"):
        """What happens to a session that waits, by each way that can send or delete it?

        crowd: too many wait. A real session gets there only while the settings can be read.
        """
        out = {}
        for way in ("send", "discard", "crowd", "turn away", "review"):
            turn = self.turn()
            item = self.item(turn, project, folder)
            waiting = hook.home() / "hooks"
            waiting.mkdir(exist_ok=True)
            file = waiting / f"{turn:024x}.unsent"
            payload = dict(conversation_id=f"c{turn}", cursor_version="3", workspace_roots=[str(self.home / folder)])
            if way == "turn away":
                file = hook.session_files("cursor", payload)[2].with_suffix(".unsent")
            if way == "review":
                file = file.with_suffix(".review")
            file.write_text(json.dumps(item))
            os.utime(file, (turn, turn))
            extra = waiting / "f.unsent"
            if way == "send":
                hook.send_unsent()
            elif way == "crowd":
                # One that always counts, because a text with a secret waits for no doubt.
                extra.write_text(json.dumps(dict(item, text=test_hook.KEY, project="reader", folder=str(self.home / "reader"), folders=[str(self.home / "reader")])))
                with patch.object(hook, "UNSENT", 1):
                    hook.drop_unsent()
            elif way == "turn away":
                with patch.object(hook.subprocess, "Popen"):
                    self.call("cursor", "start", payload)
            else:
                try:
                    hook.discard_excluded()
                except (RuntimeError, ValueError):
                    pass
            if any(item["text"] == r["text"] for r in store.load().entries.values()):
                out[way] = "sent"
            elif not file.exists():
                out[way] = "asks the user" if way == "send" and file.with_suffix(".review").exists() else "deleted"
            elif way == "review":
                found = dashboard.captures(dict(names=True))
                listed = found["waiting"]
                out[way] = "listed without save" if any(i["excluded"] or i.get("unread") or i["key"] in found.get("refused", {}) for i in listed) else "stays" if listed else "not listed"
            else:
                out[way] = "stays"
            for left in (file, extra, file.with_suffix(".review")):
                left.unlink(missing_ok=True)
        return grouped(out)

    def ask_approve(self, project, folder="work/tools"):
        """May the user save a session that waits for review?"""
        turn = self.turn()
        file = hook.home() / "hooks" / f"{turn:024x}.review"
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps(self.item(turn, project, folder)))
        try:
            dashboard.settle_capture(dict(key=file.stem, text=f"Approved {turn}"))
        except (ValueError, RuntimeError) as error:
            return "unread" if "cannot be read" in str(error) else "excluded" if "excluded" in str(error) else "error"
        finally:
            file.unlink(missing_ok=True)
        return "saved" if any(r["text"] == f"Approved {turn}" for r in store.load().entries.values()) else "lost"

    def ask_list(self):
        """What do the page and the settings show as excluded, and with which notice?"""
        page, setting = dashboard.captures(), preferences.shown("excluded")
        out = {}
        for who, entries, problem, notice in (("page", page["exclude"], page["problem"], page.get("notice")),
                                              ("settings", setting["value"], setting.get("problem"), setting.get("note"))):
            about = "" if not notice else ", in doubt" if "counts again" in notice else ", shared file broken"
            out[who] = "broken" if problem else (" ".join(entries) or "nothing") + about
        return grouped(out).replace(str(self.home), "HOME")

    def ask_add(self, entry):
        """Do the page and the settings take this entry? The files are as before afterwards."""
        files, out = [hook.home() / n for n in ("hooks.json", "hooks.shared.json")], {}
        before = [f.read_bytes() if f.exists() else None for f in files]
        for who, add in (("page", lambda: dashboard.configure(dict(exclude=entry.replace("HOME", str(self.home))))),
                         ("settings", lambda: preferences.change("excluded", add=[entry.replace("HOME", str(self.home))], apply=True))):
            try:
                add()
                out[who] = "taken"
            except (ValueError, RuntimeError) as error:
                out[who] = "no such folder" if "does not exist" in str(error) else "refused"
            for file, data in zip(files, before):
                file.unlink(missing_ok=True) if data is None else file.write_bytes(data)
        return grouped(out)

    def ask_move(self, source, target):
        """Would a rename or a merge open notes that are left out?"""
        for name in (source, target):
            self.note(name, f"Plain {self.turn()}")
        found = brain.move_project(source, target)
        return ", ".join(k for k in ("exclusion", "exclusion_limit", "exclusion_spreads") if k in found) or "fine"

    def ask_rules(self, name):
        """Does the list of what each source may add name this project?"""
        self.note(name, f"Plain {self.turn()}")
        try:
            return "shown" if any(f["project"] == name for f in sources.show(["import:reader"])["flows"]) else "hidden"
        except ValueError:
            return "unknown"

    def ask_delete(self, name):
        """Does the preview of a deleted project say that the hooks leave out its name, and is the move refused?"""
        self.note(name, f"Plain {self.turn()}")
        found = projects.delete(name, "reader")
        return ("named" if found["settings"].get("excluded") else "unreadable" if "unreadable" in found["settings"] else "not named") + (
            ", refused" if found.get("refused") else "")

    def ask_together(self, client, *folders):
        """May a session of this client in these folders start, and what happens to what it has waiting?"""
        turn, paths = self.turn(), [str(self.home / f) for f in folders]
        ids = dict(conversation_id=f"c{turn}", workspace_roots=paths) if client == "cursor" else dict(session_id=f"c{turn}", cwd=paths[0])
        file = hook.session_files(client, ids)[2].with_suffix(".unsent")
        file.write_text(json.dumps(self.item(turn, "tools", "work/tools", client=client)))
        self.note(Path(folders[0]).name, f"Known {turn}")
        with patch.object(hook.subprocess, "Popen"):
            shown = bool(self.context(client, **ids))
        stays = file.exists()
        file.unlink(missing_ok=True)
        return f"{'yes' if shown else 'no'}, {'stays' if stays else 'deleted'}"

    def ask_goes_on(self, client, *folders):
        """What becomes of a waiting session that goes on in these folders, at the next try and after all can be read again?"""
        turn, paths, out = self.turn(), [str(self.home / f) for f in folders], []
        ids = dict(conversation_id=f"c{turn}", workspace_roots=paths) if client == "cursor" else dict(session_id=f"c{turn}", cwd=paths[0])
        file = hook.session_files(client, ids)[2].with_suffix(".unsent")
        file.write_text(json.dumps(self.item(turn, "tools", "work/tools", client=client)))
        closed = self.home / "locked"
        mode = closed.stat().st_mode & 0o777 if closed.exists() else None
        with patch.object(hook.subprocess, "Popen"), patch.object(hook, "capture_on", return_value=True):
            self.context(client, **ids)
            for mended in (False, True):
                if mended and mode is not None:
                    closed.chmod(0o700)
                if mended and (self.home / "damaged" / ".git").is_file():
                    (self.home / "damaged" / ".git").unlink()
                if file.exists():
                    hook.send_unsent()
                review = file.with_suffix(".review")
                out.append("waits" if file.exists() else "asks the user" if review.exists() else "saved" if any(r["text"] == f"{SAID} {turn}" for r in store.load().entries.values()) else "deleted")
        if mode is not None:
            closed.chmod(mode)
        if (self.home / "damaged").exists():
            (self.home / "damaged" / ".git").write_text("gitdir: ../nowhere")
        for left in (file, review):
            left.unlink(missing_ok=True)
        return ", then ".join(dict.fromkeys(out))

    def ask_moved(self, before, now):
        """Is a session saved that was in another folder before?"""
        turn = self.turn()
        typed = [dict(test_hook.claude(f"{SAID} {turn} {f}"), cwd=str(self.home / f)) for f in (before, now)]
        rows = self.finish("claude", session_id=f"s{turn}", cwd=str(self.home / now), transcript_path=self.transcript("claude", *typed, name=f"{turn}.jsonl"))
        return "yes" if any(f"{SAID} {turn}" in r["text"] for r in rows) else "no"

    def ask_second_folder(self, first, second):
        """What happens to a waiting Cursor session with two folders, by each way?"""
        out, waiting = {}, hook.home() / "hooks"
        waiting.mkdir(exist_ok=True)
        (self.home / ".cursor").mkdir(exist_ok=True)
        (self.home / ".cursor" / "hooks.json").write_text("hook.py --client cursor --event end")
        for way in ("send", "discard", "review", "approve"):
            turn = self.turn()
            file = waiting / (f"{turn:024x}" + (".unsent" if way in ("send", "discard") else ".review"))
            file.write_text(json.dumps(self.item(turn, "tools", first, second, client="cursor")))
            if way == "send":
                hook.send_unsent()
            elif way == "discard":
                hook.discard_excluded()
            elif way == "review":
                out[way] = "listed without save" if (listed := dashboard.captures()["waiting"][0])["excluded"] or listed.get("unread") else "listed with save"
            else:
                try:
                    dashboard.settle_capture(dict(key=file.stem, text=f"{SAID} {turn}"))
                except ValueError:
                    pass
            sent = any(f"{SAID} {turn}" in r["text"] for r in store.load().entries.values())
            asked = way == "send" and file.with_suffix(".review").exists()
            out.setdefault(way, "sent" if sent else "asks the user" if asked else "stays" if file.exists() else "deleted")
            for left in (file, file.with_suffix(".review")):
                left.unlink(missing_ok=True)
        return grouped(out)

    def item(self, turn, project, *folders, client="claude"):
        """Return a session as it waits on this computer."""
        paths, was = [str(self.home / folder) for folder in folders], {}
        for path in paths:
            try:
                was[path] = None if excluded.gone(path) else excluded.facts(path)
            except (RuntimeError, OSError):
                was[path] = None
        return dict(text=f"{SAID} {turn}", project=project, client=client, folder=paths[0], folders=paths, secrets=0, at=YESTERDAY, was=was, **hook.destination())

    def turn(self):
        self.turns += 1
        return self.turns


class Row(NamedTuple):
    about: str
    shared: object
    asks: dict
    profile: bool = False
    steps: tuple = ()
    named: tuple = ()
    repositories: tuple = ()
    folders: tuple = ()


class Said(NamedTuple):
    about: str
    exclude: list
    page: set
    server: set
    named: tuple = ("one", "barn")
    used: tuple = ("barn",)
    projects: dict = {}
    half: bool = False


NFC, NFD = (unicodedata.normalize(form, "카페") for form in ("NFC", "NFD"))
# What each way does with a waiting session that nothing leaves out, and with one that is left out only in doubt.
GOES = "deleted: crowd; sent: send; stays: discard turn away review"
STAYS = "listed without save: review; stays: send discard crowd turn away"
UNREAD = "deleted: crowd; not listed: review; stays: send discard turn away"

FREE = "listed with save: review; sent: send approve; stays: discard"
ASKS = "asks the user: send; stays: discard crowd turn away review"
ASKS_SECOND = "asks the user: send; listed with save: review; sent: approve; stays: discard"
OUT_SECOND = "deleted: send discard; listed without save: review; stays: approve"
# One that nobody can judge is counted apart from those that can be sent (#296).
UNKNOWN = "listed without save: review; stays: send discard crowd turn away"


def short(*answers):
    """Return what most rows about profiles ask."""
    return dict(zip((("recall", "work/acme"), ("capture", "work/acme"), ("hidden", "acme"), ("waiting", "acme", "work/acme"),
                     ("approve", "acme", "work/acme"), ("list",)), answers, strict=True))


# The version before wrote a record without the stamp of the list that it belongs to.
DOUBT = (("take out", "acme"), ("record", ["acme"]))
# What the rows of the review have in common.
CRLF = '{\r\n  "exclude": []\r\n}\r\n'
ONLY = "deleted: send discard crowd review; stays: turn away"
NO, KEPT = ("no", "no", "hidden", "deleted", "excluded", "acme"), ("no", "no", "hidden", STAYS, "excluded", "acme, in doubt")
YES = ("yes", "yes", "shown", GOES, "saved", "nothing")
OUT, ACME = ("take out", "acme"), dict(exclude=["acme"])


def in_profile(about, shared, asks, *steps):
    return Row(about, shared, asks, profile=True, steps=steps)


# The order of the questions in a row matters: an earlier question can make a note that a later one sees.
TABLE = [
    Row("no file", None, {
        ("recall", "work/acme"): "yes", ("capture", "work/acme"): "yes", ("hidden", "acme"): "shown", ("waiting", "acme"): GOES,
        ("approve", "acme"): "saved", ("list",): "nothing", ("move", "acme", "tools"): "fine", ("delete", "acme"): "not named"}),
    Row("a name covers every folder of its repository", dict(exclude=["acme", "other"]), {
        ("recall", "work/acme"): "no", ("recall", "work/acme/docs", "acme"): "no", ("recall", "work/acme/inner"): "no", ("recall", "trees/branch", "acme"): "no",
        ("recall", "short", "acme"): "no", ("recall", "work/tools"): "yes", ("capture", "work/acme"): "no", ("capture", "trees/branch"): "no", ("capture", "work/tools"): "yes",
        ("hidden", "acme"): "hidden", ("hidden", "ACME"): "hidden", ("hidden", "acme.git"): "hidden", ("hidden", "inner"): "shown", ("hidden", "tools"): "shown",
        ("waiting", "acme"): "deleted: send discard crowd review; stays: turn away", ("waiting", "tools"): GOES, ("waiting", "tools", "work/acme/docs"): "deleted", ("approve", "acme"): "excluded", ("approve", "tools"): "saved",
        ("list",): "acme other", ("move", "acme", "tools"): "exclusion", ("move", "acme", "other"): "fine", ("move", "tools", "acme"): "fine", ("delete", "acme"): "named, refused", ("delete", "Acme"): "named, refused"}),
    Row("case and Unicode forms of a name", dict(exclude=["ACME", NFD, "STRASSE", " zeta "]), {
        ("recall", "work/acme"): "no", ("recall", f"work/{NFC}"): "no", ("recall", "work/Straße"): "no", ("capture", f"work/{NFC}"): "no",
        ("hidden", "acme"): "hidden", ("hidden", NFC): "hidden", ("hidden", NFD): "hidden", ("hidden", "Straße"): "hidden", ("hidden", "zeta"): "hidden",
        ("waiting", NFC): "deleted: send discard crowd review; stays: turn away", ("waiting", "straße"): "deleted: send discard crowd review; stays: turn away", ("delete", "Straße"): "named, refused"}, repositories=(f"work/{NFC}", "work/Straße")),
    Row("a folder and what is below it", dict(exclude=["~/clients"]), {
        ("recall", "clients/zeta"): "no", ("recall", "clients/deep/omega"): "no", ("recall", "clients/plain"): "no", ("recall", "work/tools"): "yes",
        ("capture", "clients/deep/omega"): "no", ("hidden", "zeta"): "hidden", ("hidden", "omega"): "hidden", ("hidden", "plain"): "hidden", ("hidden", "deep"): "hidden", ("hidden", "clients"): "hidden",
        ("hidden", "nested"): "shown", ("waiting", "zeta", "clients/zeta"): "deleted", ("waiting", "zeta"): GOES, ("approve", "zeta", "clients/zeta"): "excluded", ("approve", "zeta"): "saved",
        ("list",): "~/clients", ("move", "zeta", "tools"): "exclusion", ("move", "acme", "tools"): "exclusion_limit", ("move", "acme", "zeta"): "exclusion_limit", ("delete", "zeta"): "not named, refused"}, folders=("clients/deep/nested",)),
    Row("other ways to write a folder", dict(exclude=[" ~/clients/deep/../zeta/ ", "~/short"]), {
        ("recall", "clients/zeta"): "no", ("recall", "clients/deep/omega"): "yes", ("recall", "work/acme"): "no", ("recall", "trees/branch", "acme"): "no",
        ("hidden", "zeta"): "hidden", ("hidden", "acme"): "hidden", ("hidden", "short"): "shown", ("list",): " ~/clients/deep/../zeta/  ~/short"}),
    # ODD: feed.py takes the name of the folder for a project, the others do not.
    Row("a folder inside a repository", dict(exclude=["~/work/acme/docs"]), {
        ("recall", "work/acme"): "yes", ("recall", "work/acme/docs", "acme"): "no", ("capture", "work/acme"): "yes", ("capture", "work/acme/docs"): "no",
        ("hidden", "acme"): "shown", ("hidden", "docs"): "hidden: feed; shown: list name recall week count", ("waiting", "acme", "work/acme"): GOES, ("waiting", "acme", "work/acme/docs"): "deleted", ("move", "acme", "new"): "exclusion_limit"}),
    # ODD: notes that were saved as acme before hooks.json gave the folder another name are shown, although no session there is.
    Row("a name that hooks.json gives", dict(exclude=["client"], projects={"~/work/acme": "Client", "~/clients/zeta": "open"}), {
        ("recall", "work/acme", "Client"): "no", ("recall", "clients/zeta", "open"): "yes", ("hidden", "client"): "hidden", ("hidden", "acme"): "shown", ("hidden", "open"): "shown",
        ("waiting", "acme", "work/acme"): "deleted", ("waiting", "zeta", "clients/zeta"): GOES, ("approve", "zeta", "clients/zeta"): "saved"}),
    # ODD: the same for zeta, which lies in an excluded folder.
    Row("the folder name of a project with another name", dict(exclude=["acme", "~/clients"], projects={"~/work/acme": "Client", "~/clients/zeta": "open"}), {
        ("recall", "work/acme", "Client"): "no", ("recall", "clients/zeta", "open"): "no", ("hidden", "client"): "hidden", ("hidden", "acme"): "hidden", ("hidden", "open"): "hidden", ("hidden", "zeta"): "shown"}),
    # ODD: an entry that is there already is refused by the page and taken by the settings.
    Row("a folder that does not exist", dict(exclude=["~/gone", "acme"]), {
        ("recall", "work/acme"): "no", ("recall", "work/tools"): "yes", ("hidden", "gone"): "hidden", ("list",): "~/gone acme", ("add", "~/gone"): "no such folder: page; taken: settings", ("add", "~/gone2"): "no such folder"}),
    Row("what can be added", dict(exclude=["acme"]), {
        ("add", "new"): "taken", ("add", " new "): "taken", ("add", "acme"): "taken", ("add", "~/work"): "taken", ("add", "HOME/work"): "taken", ("add", " ~/work "): "taken", ("add", "~"): "taken", ("add", "/"): "taken",
        ("add", "work/acme"): "refused", ("add", "./work"): "refused", ("add", "a*"): "refused", ("add", "~/work/*"): "refused", ("add", "."): "refused", ("add", "a\\b"): "refused", ("add", "x:name"): "taken", ("add", "a,b"): "taken", ("add", ""): "refused"}),
    *(Row(f"broken: {text}", text, {
        ("recall", "work/tools"): "error", ("capture", "work/tools"): "error", ("hidden", "tools"): "unknown", ("waiting", "tools"): UNREAD, ("approve", "tools"): "error",
        ("list",): "broken", ("log", "work/tools"): "what to repair", ("add", "new"): "refused", ("move", "tools", "new"): "exclusion, exclusion_spreads", ("delete", "tools"): "unreadable, refused"})
      for text in ("{", '{"exclude": ["work/acme"]}', '{"excluded": ["acme"]}', '{"exclude": ["acme"], "exclude": []}', '{"exclude": [], "review": "yes"}')),
    # Excluding barn does not discard what waits of one. Only the next start does.
    Row("an earlier name of a project", dict(exclude=["barn"]), {
        ("hidden", "barn"): "hidden", ("hidden", "one"): "hidden: list feed recall week count; shown: name", ("recall", "work/one"): "no", ("capture", "work/one"): "no", ("waiting", "one", "work/one"): "deleted: send crowd; listed without save: review; stays: discard turn away", ("waiting", "barn"): "deleted: send discard crowd review; stays: turn away",
        ("approve", "one", "work/one"): "excluded", ("move", "one", "two"): "exclusion_spreads", ("move", "barn", "two"): "exclusion", ("delete", "one"): "not named, refused", ("rules", "barn"): "hidden", ("rules", "one"): "hidden"}, named=(("one", "barn"),), repositories=("work/one",)),
    Row("the later name of a project", dict(exclude=["one"]), {
        ("hidden", "barn"): "shown", ("hidden", "one"): "hidden", ("recall", "work/barn"): "yes", ("capture", "work/barn"): "yes", ("waiting", "barn", "work/barn"): "asks the user: send; deleted: crowd; stays: discard turn away review",
        ("approve", "barn", "work/barn"): "saved"}, named=(("one", "barn"),), repositories=("work/barn",)),
    # ODD: the page says that both projects are left out, but sessions in the folder of one are recalled and saved.
    Row("an excluded folder with an earlier name", dict(exclude=["~/clients/Barn"]), {
        ("hidden", "barn"): "hidden", ("hidden", "one"): "hidden: list feed recall week count; shown: name", ("recall", "work/one"): "yes", ("waiting", "one", "work/one"): GOES, ("waiting", "barn"): "asks the user: send; deleted: crowd; stays: discard turn away review"},
        named=(("one", "barn"),), repositories=("work/one", "clients/Barn")),
    Row("a folder that cannot be read", dict(exclude=["~/locked"]), {
        ("recall", "work/acme"): "yes", ("capture", "work/acme"): "yes", ("hidden", "acme"): "unknown", ("hidden", "locked"): "hidden: name feed; unknown: list recall week count", ("waiting", "acme", "work/acme"): GOES,
        ("approve", "acme", "work/acme"): "saved", ("list",): "~/locked", ("move", "acme", "new"): "exclusion, exclusion_spreads", ("delete", "acme"): "not named, refused"}, folders=("locked",), steps=(("close", "locked"),)),
    # Nobody knows whether the folder is excluded, so what waits is neither sent nor deleted until it can be read again (#285).
    # When nothing is excluded there is nothing to wait for, and a folder that is surely excluded still deletes at once.
    *(Row(f"a session goes on in a folder that cannot be read, {about}", shared, {
        ("goes_on", "cursor", "work/tools", "damaged"): later, ("goes_on", "cursor", "work/tools", "locked/in"): later, ("goes_on", "devin", "damaged"): later, ("goes_on", "devin", "locked/in"): later,
        ("goes_on", "cursor", "damaged", "work/acme"): other, ("goes_on", "cursor", "work/tools"): "waits" if steps else "saved",
        ("waiting", "tools", "damaged"): ways, ("waiting", "tools", "locked/in"): ways, ("approve", "tools", "damaged"): approve, ("capture", "damaged"): "error", ("recall", "damaged"): "error"},
          profile=bool(steps), steps=(*steps, ("damage", "damaged"), ("close", "locked")), repositories=("locked/in",), folders=("locked",))
      for about, shared, steps, later, other, ways, approve in (
          ("nothing is excluded", dict(exclude=[]), (), "saved", "saved", GOES, "saved"),
          ("another name is", dict(exclude=["acme"]), (), "waits, then saved", "deleted", UNKNOWN, "unread"),
          ("another folder is", dict(exclude=["~/work/acme"]), (), "waits, then saved", "deleted", UNKNOWN, "unread"),
          ("its name is, only in doubt", dict(exclude=["tools"]), (("own", {}), ("record", ["tools"])), "waits", "waits", STAYS, "excluded"))),
    # A folder of the session is gone: a removed worktree, or a disk that is not plugged in (#296).
    *(Row(f"a folder is gone, {about}", dict(exclude=exclude), {
        ("waiting", "gone", "work/gone"): ways, ("approve", "gone", "work/gone"): approve, ("goes_on", "cursor", "work/tools", "work/gone"): later, ("goes_on", "devin", "work/gone"): later,
        ("second folder", "work/tools", "work/gone"): second}, repositories=("work/gone",), steps=(("remove", "work/gone"),))
      for about, exclude, ways, approve, later, second in (
          ("nothing is excluded", [], GOES, "saved", "saved", FREE),
          ("another name is", ["acme"], ASKS, "saved", "asks the user", ASKS_SECOND),
          ("another folder is", ["~/work/acme"], ASKS, "saved", "asks the user", ASKS_SECOND),
          ("its name is", ["Gone"], "deleted", "excluded", "deleted", OUT_SECOND),
          ("its path is", ["~/work/gone"], "deleted", "excluded", "deleted", OUT_SECOND),
          ("its path is, in other letters", ["~/WORK/Gone"], "deleted", "excluded", "deleted", OUT_SECOND),
          ("the folder above it is", ["~/work"], "deleted", "excluded", "deleted", OUT_SECOND))),
    # Nothing in the path tells that the folder belonged to what is excluded.
    Row("a removed worktree of an excluded repository without files", dict(exclude=["secret"]), {("waiting", "side", "trees/side"): ASKS, ("approve", "side", "trees/side"): "saved"},
        steps=(("bare", "secret"), ("remove", "trees/side"))),
    Row("a removed repository inside an excluded one", dict(exclude=["acme"]), {("waiting", "inner", "work/acme/inner"): ASKS, ("approve", "inner", "work/acme/inner"): "saved"}, steps=(("remove", "work/acme"),)),
    Row("a removed link with an excluded name", dict(exclude=["short"]), {("waiting", "docs", "short/docs"): ASKS, ("approve", "docs", "short/docs"): "saved"}, steps=(("remove", "short"),)),
    # A session of before hooks.json gave its folder that name. The name decides, whether the folder can be read or not (#279).
    Row("the name that hooks.json gives to a folder that cannot be read is excluded", dict(exclude=["barn"], projects={"~/damaged": "barn", "~/work/acme": "barn"}), {
        ("waiting", "two", "damaged"): "deleted", ("waiting", "two", "work/acme"): "deleted",
        ("approve", "two", "damaged"): "excluded"}, steps=(("damage", "damaged"),)),
    # Nobody knows where the link leads, so the list is not valid, or the session waits (#282).
    Row("an entry is a link that cannot be read", dict(exclude=["~/way"]), {
        ("recall", "clients/zeta"): "error", ("capture", "clients/zeta"): "error", ("hidden", "zeta"): "unknown", ("list",): "broken"}, steps=(("blur", "way"),)),
    Row("an entry leads through a link that cannot be read", dict(exclude=["~/way/docs"]), {("capture", "clients/zeta"): "error", ("list",): "broken"}, steps=(("blur", "way"),)),
    Row("a session is in a folder behind a link that cannot be read", dict(exclude=["~/clients/zeta"]), {
        ("recall", "way"): "error", ("capture", "way"): "error", ("goes_on", "cursor", "work/tools", "way"): "waits", ("capture", "clients/zeta"): "no"}, steps=(("blur", "way"),)),
    # Profiles: the shared list counts too, and what a profile took out of it can come into doubt.
    Row("a profile without a list", dict(exclude=["acme"]), short("no", "no", "hidden", "deleted", "excluded", "acme") | {("hidden", "tools"): "shown", ("add", "acme"): "taken", ("add", "new"): "taken"}, profile=True),
    Row("a list of the profile adds to the shared one", dict(exclude=["acme"]), short("no", "no", "hidden", "deleted", "excluded", "tools acme") | {("hidden", "tools"): "hidden", ("waiting", "tools"): "deleted"},
        profile=True, steps=(("own", dict(exclude=["tools"])),)),
    Row("taken out in the profile", dict(exclude=["acme"]), short("yes", "yes", "shown", GOES, "saved", "nothing"), profile=True, steps=(("take out", "acme"),)),
    Row("the shared list grows after something was taken out", dict(exclude=["acme"]), short("yes", "yes", "shown", GOES, "saved", "zeta") | {("hidden", "zeta"): "hidden", ("waiting", "zeta"): "deleted: send discard crowd review; stays: turn away"},
        profile=True, steps=(("take out", "acme"), ("shared", dict(exclude=["acme", "zeta"])))),
    Row("taken out and added again", dict(exclude=["acme"]), short("no", "no", "hidden", "deleted", "excluded", "acme"), profile=True, steps=(("take out", "acme"), ("add", "acme"))),
    Row("in doubt, by the record of the version before", dict(exclude=["acme"]), short("no", "no", "hidden", STAYS, "excluded", "acme, in doubt") | {("move", "acme", "tools"): "exclusion", ("delete", "acme"): "named, refused"},
        profile=True, steps=DOUBT),
    Row("in doubt, because the list was changed by hand", dict(exclude=["acme"]), short("no", "no", "hidden", STAYS, "excluded", "acme, in doubt"), profile=True, steps=(("take out", "acme"), ("own", {}))),
    Row("in doubt, also after another change", dict(exclude=["acme"]), short("no", "no", "hidden", STAYS, "excluded", "acme, in doubt"), profile=True, steps=(*DOUBT, ("switch", False))),
    Row("in doubt, then added again", dict(exclude=["acme"]), short("no", "no", "hidden", "deleted", "excluded", "acme"), profile=True, steps=(*DOUBT, ("add", "acme"))),
    Row("in doubt, then taken out again", dict(exclude=["acme"]), short("yes", "yes", "shown", GOES, "saved", "nothing"), profile=True, steps=(*DOUBT, ("take out", "acme"))),
    Row("in doubt, and in the list of the profile too", dict(exclude=["acme"]), short("no", "no", "hidden", "deleted", "excluded", "acme"), profile=True, steps=(*DOUBT, ("own", dict(exclude=["acme"])))),
    Row("a folder in doubt", dict(exclude=["~/work/acme"]), short("no", "no", "hidden", STAYS, "excluded", "~/work/acme, in doubt") | {("waiting", "acme"): GOES, ("approve", "acme"): "saved"},
        profile=True, steps=(("take out", "~/work/acme"), ("record", ["~/work/acme"]))),
    Row("a name in doubt and a folder that is not", dict(exclude=["acme", "~/work/acme"]), short("no", "no", "hidden", "deleted", "excluded", "~/work/acme acme, in doubt") | {("waiting", "acme"): STAYS}, profile=True, steps=DOUBT),
    Row("an earlier name in doubt", dict(exclude=["barn"]), {
        ("hidden", "one"): "hidden: list feed recall week count; shown: name", ("hidden", "barn"): "hidden", ("recall", "work/one"): "no", ("waiting", "one", "work/one"): STAYS, ("waiting", "barn"): STAYS, ("approve", "one", "work/one"): "excluded"},
        profile=True, steps=(("take out", "barn"), ("record", ["barn"])), named=(("one", "barn"),), repositories=("work/one",)),
    Row("the shared file is wrong, but its list can be read", '{"exclude": ["acme"], "review": "yes"}', short("no", "no", "hidden", "deleted", "excluded", "tools acme, shared file broken"), profile=True, steps=(("own", dict(exclude=["tools"])),)),
    Row("the shared file is wrong", '{"exclude": ["acme"], "reviews": true}', short("error", "error", "unknown", UNREAD, "error", "broken") | {("hidden", "tools"): "unknown", ("log", "work/acme"): "what to repair"}, profile=True, steps=(("own", dict(exclude=["tools"])),)),
    Row("the shared file is wrong and the profile has no list", '{"exclude": ["acme"], "review": "yes"}', short("error", "error", "unknown", UNREAD, "error", "broken"), profile=True),
    Row("the list of the profile is wrong", dict(exclude=["acme"]), short("error", "error", "unknown", UNREAD, "error", "broken") | {("log", "work/acme"): "what to repair"}, profile=True, steps=(("own", "{"),)),
    Row("the shared file is gone", None, short("yes", "yes", "shown", GOES, "saved", "tools") | {("hidden", "tools"): "hidden"}, profile=True, steps=(("own", dict(exclude=["tools"])),)),
    # Rows of the review: each caught a rule that could be broken without a failure.
    in_profile("the list changed by hand, but nothing had been taken out", ACME, short(*KEPT), ("switch", False), ("own", {})),
    in_profile("in doubt, then the list of the profile is gone", ACME, short(*NO), *DOUBT, ("switch", False), ("own", None)),
    in_profile("the same, and another change", ACME, short(*NO), *DOUBT, ("switch", False), ("own", None), ("switch", False)),
    in_profile("taken out, the shared file away during a change", ACME, short(*YES), OUT, ("shared", None), ("switch", False), ("shared", ACME)),
    in_profile("in doubt, the shared file away during a change", ACME, short(*KEPT), OUT, ("own", {}), ("shared", None), ("switch", False), ("shared", ACME)),
    in_profile("taken out, then removed from the shared file and added there again", ACME, short(*YES), OUT, ("shared", dict(exclude=[])), ("shared", ACME)),
    in_profile("the same with a change of the profile in between", ACME, short(*NO), OUT, ("shared", dict(exclude=[])), ("switch", False), ("shared", ACME)),
    in_profile("a stored doubt, and the shared file lets go", ACME, short(*KEPT), *DOUBT, ("switch", False), ("shared", dict(exclude=[]))),
    in_profile("the record cannot be read", ACME, short(*NO), OUT, ("record", "{")),
    in_profile("the record holds more than names", ACME, short(*KEPT), OUT, ("record", dict(hooks="q", shared=[["acme"], "acme"], doubt=[3]))),
    in_profile("the list saved with other line ends", ACME, short(*YES), OUT, ("own", CRLF)),
    in_profile("in doubt, then left out on the page", ACME, short(*NO), *DOUBT, ("leave out", "acme")),
    in_profile("in doubt, then added in other letters", ACME, short("no", "no", "hidden", "deleted", "excluded", "acme ACME, in doubt"), *DOUBT, ("add", "ACME")),
    in_profile("in doubt, then its folder is added", ACME, short("no", "no", "hidden", "deleted", "excluded", "acme ~/work/acme, in doubt") | {("waiting", "acme"): STAYS}, *DOUBT, ("add", "~/work/acme")),
    in_profile("in doubt, and a new shared entry", ACME, short("no", "no", "hidden", STAYS, "excluded", "acme zeta, in doubt") | {("waiting", "zeta"): ONLY}, *DOUBT, ("shared", dict(exclude=["acme", "zeta"]))),
    *(Row(f"broken too: {text!r}", text, {("recall", "work/tools"): "error", ("capture", "work/tools"): "error", ("hidden", "tools"): "unknown", ("waiting", "tools"): UNREAD,
        ("approve", "tools"): "error", ("list",): "broken", ("add", "new"): "refused"}) for text in ("", "[]", "null", '{"exclude": "acme"}')),
    Row("a folder with .git at the end", dict(exclude=["bare"]), {("recall", "work/bare.git"): "no", ("capture", "work/bare.git"): "no"}, repositories=("work/bare.git",)),
    Row("the name of a link", dict(exclude=["short"]), {("recall", "short", "acme"): "no", ("capture", "short"): "no", ("recall", "work/acme"): "yes"}),
    # A link that leads to another link (#309).
    Row("the name of a link in the middle", dict(exclude=["second"]), {
        ("recall", "first", "acme"): "no", ("capture", "first/docs"): "no", ("recall", "second", "acme"): "no", ("recall", "work/acme"): "yes", ("capture", "work/acme"): "yes"},
          steps=(("link", (("second", "work/acme"), ("first", "second"))),)),
    # deep/in leads to work/acme/inner, so the system goes on from work/acme, and through third there. Beside deep lies another third.
    *(Row(f"a link whose target goes up after another link, {entry} is excluded", dict(exclude=[entry]), {
        ("recall", "first", "tools"): "no", ("capture", "first"): "no", ("recall", "work/tools"): "yes", ("capture", "work/tools"): "yes"}, folders=("deep",),
          steps=(("link", (("deep/in", "work/acme/inner"), ("work/acme/third", "work/acme/last"), ("work/acme/last", "work/tools"), ("deep/third", "work/tools"), ("first", "./deep/in/../third"))),))
      for entry in ("last", "in", "~/work/acme", "~/deep")),
    Row("a link inside an excluded folder that leads out of it", dict(exclude=["~/clients"]), {
        ("recall", "way", "tools"): "no", ("capture", "way"): "no", ("recall", "work/tools"): "yes", ("capture", "work/tools"): "yes"},
          steps=(("link", (("clients/out", "work/tools"), ("way", "clients/out"))),)),
    Row("only the first name of a waiting session", dict(exclude=["zeta"], projects={"~/work/tools": "open"}), {("waiting", "zeta", "work/tools"): "deleted: send discard crowd review; stays: turn away"}),
    in_profile("the first name is left out, the later one only in doubt", dict(exclude=["open", "zeta"]), {("waiting", "zeta", "work/tools"): "deleted"},
      ("own", dict(exclude=[], projects={"~/work/tools": "open"})), ("record", ["open"])),
    Row("hooks.json is a link to a file that is gone", None, {("recall", "work/tools"): "error", ("capture", "work/tools"): "error", ("list",): "broken", ("waiting", "tools"): UNREAD}, steps=(("dangle", "shared"),)),
    in_profile("the list of the profile is a link to a file that is gone", ACME, short("error", "error", "unknown", UNREAD, "error", "broken"), ("dangle", "own")),
    Row("several folders and clients", ACME, {("together", "cursor", "work/tools", "work/acme"): "no, deleted", ("together", "cursor", "work/tools", "clients/zeta"): "yes, stays", ("together", "devin", "work/acme"): "no, deleted",
        ("together", "devin", "work/tools"): "yes, stays", ("together", "codex", "work/acme"): "no, stays", ("together", "opencode", "work/acme"): "no, stays", ("moved", "work/acme", "work/tools"): "no", ("moved", "clients/zeta", "work/tools"): "yes",
        ("second folder", "work/tools", "work/acme"): "deleted: send discard; listed without save: review; stays: approve"}),
    in_profile("several clients in doubt", ACME, {("together", "cursor", "work/acme"): "no, stays", ("together", "devin", "work/acme"): "no, stays"}, *DOUBT),
    Row("nobody uses the earlier name of a project that is left out", dict(exclude=["one"]), {("capture", "work/barn"): "yes"}, named=(("one", "barn"),), repositories=("work/barn",)),
]


class TableTest(World):
    def test_every_question_gets_the_answer_of_before(self):
        for row in TABLE:
            if os.geteuid() == 0 and any(step == "close" for step, _ in row.steps):
                # root can read every folder.
                continue
            self.doCleanups()
            self.setUp()
            self.begin(row)
            for (question, *given), expected in row.asks.items():
                with self.subTest(row.about, question=question, given=given):
                    self.assertEqual(getattr(self, "ask_" + question.replace(" ", "_"))(*given), expected)


# The page says which earlier names an entry leaves out too. page, server: {(earlier name, name of now)}, as each of them finds it.
BARN = {("barn", "one")}
PAGE = [
    Said("the earlier name is in the list", ["barn"], page=BARN, server=BARN),
    Said("the name of now is in the list too", ["barn", "One"], page=set(), server=set()),
    Said("only the name of now", ["one"], page=set(), server=set()),
    Said("nobody uses the earlier name again", ["barn"], page=set(), server=set(), used=()),
    Said("a folder with the earlier name", ["~/clients/Barn"], page=BARN, server=BARN),
    # ODD from here on: the page decides by itself and differs.
    Said("the folder above it", ["~/clients"], page=set(), server=BARN),
    Said("a folder with a space in front", [" ~/clients/Barn"], page=set(), server=BARN),
    Said("a link to the folder", ["~/link"], page=set(), server=BARN),
    Said("a folder to which hooks.json gives the earlier name", ["~/clients/plain"], page=set(), server=BARN, projects={"~/clients/plain": "barn"}),
    Said("a name with spaces", [" barn "], page=set(), server=BARN),
    Said("another Unicode form", [NFD], page=set(), server={(NFC, "one")}, named=("one", NFC), used=(NFC,)),
    Said("a letter with two forms of case", ["STRASSE"], page=set(), server={("straße", "one")}, named=("one", "Straße"), used=("Straße",)),
    Said("a name with .git", ["barn"], page=set(), server={("barn.git", "one")}, named=("one", "barn.git"), used=("barn.git",)),
    Said("the name of now is left out by its folder", ["barn", "~/work/one"], page=BARN, server=set()),
    Said("a rename that has not ended", ["barn"], page={("barn", "next")}, server=BARN | {("barn", "next"), ("one", "next")}, half=True),
]
# Which entries are folders: what the page takes for one, and what the server does.
ENTRIES = {"barn": (False, False), "~/clients": (True, True), "/clients": (True, True), "~": (True, True), " ~/clients": (False, True), "x:name": (True, False)}


# What other modules take from hook.py and excluded.py to find out what is excluded, or to change it.
ASKED = dict(
    SEARCHED_FOR_A_MOVE="brain", Waits="dashboard organize preferences", configure="dashboard preferences", discard_excluded="dashboard preferences", doubted="preferences",
    folded="feed projects sources", hidden_projects="brain organize", is_path="brain dashboard", left_out="feed weekly", name_excluded="brain projects",
    parsed="preferences", project_exclusion="brain organize", raw_settings="dashboard preferences", read_once="weekly", search_limit="dashboard",
    settings="brain feed projects", settle="dashboard", shared_note="dashboard preferences", unusable="brain sources", waiting="dashboard",
    write_settings="preferences")


class PageTest(World):
    def asked(self, cases):
        """Run the code of the page itself for each case. Return [(pairs of the list, pairs of the folders, whether it saw a folder)]."""
        text = (SRC / "index.html").read_text("utf-8")
        parts = [re.search(pattern, text, re.DOTALL | re.MULTILINE) for pattern in (
            r"^const nowCalled = .*?$", r"^  const renamed = (found\.exclude\.map\(.*?\)\.filter\(Boolean\))$", r"^async function otherNames\(.*?^}$")]
        self.assertTrue(all(parts), "The page no longer decides here. Ask the code that took over.")
        script = """
let data, hidden, asked, lines
const request = async () => (asked = true, {hidden}), el = (tag, fields, text) => text
const $ = () => ({querySelectorAll:() => [], querySelector:() => ({replaceChildren:(...found) => { lines = found }})})
%s
%s
const listed = found => %s
const out = []
for (const c of JSON.parse(require('fs').readFileSync(0, 'utf8'))) {
  data = c.data; hidden = c.hidden; asked = false; lines = []
  await otherNames({exclude:c.exclude, waiting:[]})
  out.push([listed({exclude:c.exclude}), lines, asked])
}
console.log(JSON.stringify(out))""" % (parts[0][0], parts[2][0], parts[1][1])
        done = subprocess.run(["node", "--input-type=commonjs", "-e", f"(async () => {{{script}}})()"], input=json.dumps(cases), capture_output=True, text=True,
                              encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        sentence = re.compile("has the name (.+), which is also an earlier name of (.+), so both")
        return [(listed, [sentence.search(line).groups() for line in lines], saw) for listed, lines, saw in json.loads(done.stdout)]

    def fail_offline(self):
        raise store.Offline("GitHub did not respond in time.")

    def case(self, exclude):
        found = dashboard.load(dict(query="", mode="hybrid", tag="", project=""))
        return dict(exclude=exclude, hidden=dashboard.captures(dict(names=True))["hidden"], data=dict(projects=found["projects"], about=found["about"]))

    def server(self):
        """Return {(earlier name, project)}: both are in use and left out, the project only because of the earlier name."""
        snapshot = store.load()
        about = brain.about_projects(snapshot)
        used = {p for r in brain.live(snapshot) for p in brain.projects_of(r)}
        return {(old, now) for now, item in about.items() if now in used and not organize.excluded({now})
                for old in (*item["aliases"], *item.get("earlier", ())) if old in used and organize.excluded({old, now}, snapshot) == {old, now}}

    def test_where_the_page_differs_from_the_server(self):
        cases, server = [], []
        for said in PAGE:
            self.doCleanups()
            self.setUp()
            self.begin(Row(said.about, None, {}, named=(said.named,), repositories=("work/one", "clients/Barn")))
            (self.home / "link").symlink_to(self.home / "clients" / "Barn")
            if said.half:
                # The description leaves with the first commit, and the second one fails.
                self.note("one", "Another")
                real, left = store.mutate, [1]
                with patch.object(store, "FILES_PER_COMMIT", 1), self.assertRaises(RuntimeError), patch.object(
                        store, "mutate", lambda *given, **more: real(*given, **more) if left and left.pop() else self.fail_offline()):
                    brain.move_project("one", "next", apply=True)
            for name in said.used:
                self.note(name, f"Plain {name}")
            self.write("shared", dict(exclude=said.exclude, projects=said.projects))
            cases.append(self.case(said.exclude))
            server.append(self.server())
        same = lambda pairs: {tuple(unicodedata.normalize("NFC", n).lower() for n in pair) for pair in pairs}
        for said, found, pairs in zip(PAGE, self.asked(cases), server):
            with self.subTest(said.about):
                self.assertEqual((same([*found[0], *found[1]]), same(pairs)), (said.page, said.server))

    def test_a_way_that_does_not_end_at_the_real_folder(self):
        for at, to in (("round", "about"), ("about", "round"), ("way", "work/tools")):
            (self.home / at).symlink_to(self.home / to)
        self.config('{"exclude": ["acme"]}')
        with self.assertRaises((RuntimeError, OSError)):
            excluded.session([str(self.home / "round")])
        # As when a link changes in the middle of the question.
        with patch.object(excluded, "resolved", return_value=self.home / "work" / "one"), self.assertRaisesRegex(RuntimeError, "through which folders"):
            excluded.session([str(self.home / "way")])

    def test_who_asks(self):
        """Step 2 of #261 makes this list shorter."""
        found = {}
        for file in SRC.glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text("utf-8"))) if file.name not in ("hook.py", "excluded.py") else ():
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("hook", "excluded") and node.attr in ASKED:
                    found.setdefault(node.attr, set()).add(file.stem)
        self.assertEqual({name: " ".join(sorted(files)) for name, files in found.items()}, ASKED)

    def test_what_is_a_folder(self):
        cases = [dict(exclude=[entry], hidden=[], data=dict(projects=[], about={})) for entry in ENTRIES]
        self.assertEqual({entry: (found[2], excluded.is_path(entry)) for entry, found in zip(ENTRIES, self.asked(cases))}, ENTRIES)


if __name__ == "__main__":
    unittest.main()
