"""What the user leaves out of the session hooks: hooks.json, the shared file of a profile, and the folders in them."""
import contextlib
import errno
import functools
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

import profiles
import store

# What hooks.json may hold. Any other key could be a misspelled one, so the file counts as not valid.
KEYS = {"exclude", "projects", "review", "include_others"}
SPECIAL = re.compile(r"[*?\[\]{}$%]")


def present(path):
    """Like exists(), but true for a broken link, and an error when the answer is unknown."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def shared(folder):
    """Return (shared Git folder, main repository) of a folder with .git, or fail when its files do not prove them."""
    git = folder / ".git"
    try:
        entry = git.resolve(strict=True)
        linked = entry.is_file()
        if linked:
            entry = (folder / re.fullmatch(r"gitdir: (.+)", entry.read_text("utf-8").rstrip())[1]).resolve(strict=True)
        if not present(entry / "commondir"):
            # A submodule or a repository with a separate Git folder. A worktree without commondir is damaged.
            if not linked or entry.parent.name != "worktrees" and (entry / "HEAD").is_file():
                return entry, folder
            raise ValueError
        common = (entry / (entry / "commondir").read_text("utf-8").rstrip()).resolve(strict=True)
        # Any folder can name a repository in its .git file. Only a real worktree is named by that repository too.
        if entry.parent == common / "worktrees" and os.path.samefile(
                entry / (entry / "gitdir").read_text("utf-8").rstrip(), git):
            if common.name == ".git":
                return common, common.parent
            if re.search(r"^\s*bare\s*=\s*true\s*$", (common / "config").read_text("utf-8"), re.MULTILINE):
                return common, common
        # Otherwise the main folder is elsewhere, and Git does not record where.
        raise ValueError
    except (OSError, ValueError, TypeError):
        raise RuntimeError("The .git file of a folder does not lead to its main repository, so nothing was recalled or "
                           "saved. If the folder was moved, run: git worktree repair") from None


def repositories(folder):
    """Return every repository that encloses the folder, with the main and shared folders of each. Only to refuse."""
    found, waiting = [], [folder]
    while waiting:
        place = waiting.pop(0)
        for parent in (place, *place.parents):
            if present(parent / ".git"):
                common, main = shared(parent)
                for root in (parent, main, common, common.parent):
                    if root not in found:
                        found.append(root)
                        waiting.append(root)
    return found


_kept = threading.local()


@contextlib.contextmanager
def read_once():
    """Read hooks.json and the folders in it one time for the questions about many projects, not again for each."""
    before = getattr(_kept, "answers", None)
    _kept.answers = {} if before is None else before
    try:
        yield
    finally:
        _kept.answers = before


def once(read):
    @functools.wraps(read)
    def run(*given):
        answers = getattr(_kept, "answers", None)
        if answers is None:
            return read(*given)
        if (read, given) not in answers:
            answers[read, given] = read(*given)
        return answers[read, given]
    return run


@once
def resolved(path):
    """Follow every link in a path, or fail at one that cannot be read. Python 3.13 and later stop there without a word."""
    path = Path(path).resolve()
    if left := next((p for p in (path, *path.parents) if os.path.islink(p)), None):
        raise PermissionError(errno.EACCES, "This link cannot be read", str(left))
    return path


@once
def locate(folder):
    """Return (repository root or folder, project name). A linked worktree counts as its main repository."""
    folder, user_home = resolved(folder), Path.home().resolve()
    root = folder
    for parent in (folder, *folder.parents):
        # Dotfiles repositories would otherwise turn every unrelated folder into one project.
        if parent == user_home:
            break
        if present(parent / ".git"):
            main = shared(parent)[1]
            root = main if (main / ".git").is_dir() else parent
            break
    return root, "default" if root in (user_home, Path(root.anchor)) else composed(root.name)


def composed(text):
    """Return NFC text. macOS often reports Korean file names in decomposed form."""
    return unicodedata.normalize("NFC", str(text))


def folded(text):
    # Case is ignored because the usual macOS and Windows file systems ignore it.
    return composed(composed(text).casefold())


def same_case(path):
    return Path(folded(path))


def real_path(path):
    """Resolve the links in a path, or return it as it is. Python 3.11 and 3.12 fail at a link that cannot be read."""
    try:
        return os.path.realpath(path)
    except OSError:
        return os.fspath(path)


def is_path(entry):
    return bool(re.search(r"[/\\]|^\s*~", entry))


def unusable(name):
    # These would match nothing, although they read like "this folder" or a pattern.
    return name in (".", "..") or bool(SPECIAL.search(name))


def unique(pairs):
    # json keeps the last of two equal keys, which would drop the first list.
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def full_path(text):
    path = Path(text.strip()).expanduser()
    # Real folders can have brackets in their names. Without such a folder, the text was meant as a pattern.
    if not path.is_absolute() or re.search(r"[*?]", text) or SPECIAL.search(text) and not path.exists():
        raise ValueError
    try:
        return resolved(path)
    except PermissionError:
        raise PermissionError(errno.EACCES, "This entry leads through a link that cannot be read", text.strip()) from None


def project_key(path):
    """Two folders on Linux can differ only in case, and a project name must not reach the wrong one."""
    return same_case(path) if sys.platform in ("darwin", "win32") else Path(composed(path))


def include_others():
    """Return True when the user asked for notes written by others in automatic recall."""
    return raw_settings().get("include_others") is True


def settings():
    """Return (excluded names, excluded folders, {folder: project name}, excluded paths that do not exist)."""
    return all_settings()[:4]


def settings_file():
    file = profiles.home() / "hooks.json"
    # A new profile without its own list must not open projects that are left out everywhere else.
    return file if present(file) else profiles.base() / "hooks.json"


class Waits(RuntimeError):
    """The shared hooks.json stops a profile, or an entry leads nowhere. The message names it, and callers must not replace it."""


def usable(file):
    """Return what parsed() gives, and in a profile say which shared file it waits for."""
    try:
        return parsed(content(file))
    except RuntimeError:
        if profiles.home() == profiles.base() or file != profiles.base() / "hooks.json":
            raise
        import store

        # An AI client gets neither the name of the account on this computer nor that of the profile.
        if store.WRITER.get() == store.CLIENT:
            raise
        raise Waits(f"The shared file {file} is not valid, so the profile {profiles.chosen()} waits for it and nothing "
                    "was recalled or saved. Correct that file.") from None


def shared_note():
    """Say what a profile does with the shared hooks.json that its user may not expect, else return ''.

    It goes on with the list of a file that is wrong in another way, or it counts again what was taken out before.
    """
    file = profiles.base() / "hooks.json"
    if profiles.home() == profiles.base() or not present(profiles.home() / "hooks.json") or not present(file):
        return ""
    try:
        usable(file)
    except Waits:
        # Raises when the list cannot be read either, and then the profile waits.
        shared_exclusions()
        return (f"The shared file {file} is not valid. The profile {profiles.chosen()} goes on with the list of exclusions "
                "in it. Correct that file.")
    if doubted():
        return (f"The shared file {file} has excluded what you had taken out of the profile {profiles.chosen()}. It counts "
                "again, because nothing shows that the hooks.json of the profile still leaves it out. Take it out once more to allow it, or add it again to keep it out.")
    return ""


def shared_exclusions():
    """Return the exclusions of the base profile for a profile with settings of its own, else None."""
    file = profiles.base() / "hooks.json"
    if profiles.home() == profiles.base() or not present(file):
        return None if profiles.home() == profiles.base() else []
    text = content(file)
    try:
        usable(file)
    except RuntimeError as broken:
        # Go on only when the whole list of exclusions is still readable. A key that nobody knows could be a misspelled one.
        try:
            data = json.loads(text, object_pairs_hook=unique)
            entries = data["exclude"]
            if set(data) - KEYS or not isinstance(entries, list):
                raise broken
            parsed(json.dumps(dict(exclude=entries)))
        except (ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            raise broken from None
        return entries
    return json.loads(text).get("exclude", [])


def copied_file():
    """Name the file with the shared exclusions that this profile had taken over, or taken out, at its last change."""
    return profiles.home() / "hooks.shared.json"


def stamp(text):
    return hashlib.sha256(text.encode()).hexdigest()


def texts(entries):
    return [e for e in entries if isinstance(e, str)]


def copied_record():
    """Return (stamp of the hooks.json that it was written with, list) from copied_file(), else (None, [])."""
    try:
        found = json.loads(copied_file().read_text("utf-8"))
        # The form of the version before: a list, with no stamp of the file that it was written with.
        if isinstance(found, list):
            return None, texts(found), []
        if isinstance(found["shared"], list):
            return found["hooks"], texts(found["shared"]), texts(found.get("doubt", []))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, [], []


def taken_over(text):
    """Return what copied_file() lists, but only while hooks.json is still the text that was written with it."""
    written, shared, _ = copied_record()
    # A file that somebody wrote or changed by hand has taken nothing out, as far as anybody knows.
    return shared if written == stamp(text) else []


def added_since(text=None):
    """Return the shared exclusions that this profile neither took over nor took out at its last change."""
    if not present(profiles.home() / "hooks.json"):
        return []
    copied = taken_over(content(profiles.home() / "hooks.json") if text is None else text)
    return [e for e in shared_exclusions() or () if e not in copied]


def doubted():
    """Return the shared exclusions that count again only because nothing shows that they are still taken out."""
    # Without a list of its own, the profile has taken nothing out.
    if not present(profiles.home() / "hooks.json"):
        return set()
    _, listed, kept = copied_record()
    own = json.loads(content(profiles.home() / "hooks.json") or "{}").get("exclude", [])
    return set(added_since()) & set(listed) - set(own) | set(kept)


def sure_settings():
    """Return settings() without what counts only in doubt. Only to decide what may be deleted."""
    # The doubt first: what the user allows between the two reads must not count as surely left out.
    doubt, data = doubted(), raw_settings()
    return parsed(json.dumps(dict(data, exclude=[e for e in data.get("exclude", []) if e not in doubt])))[:4]


def content(file):
    try:
        return file.read_text("utf-8")
    except (OSError, UnicodeError):
        return ""


@once
def all_settings():
    """Return settings and the excluded folders as they are spelled on disk."""
    return parsed(json.dumps(raw_settings()))


def parsed(text):
    try:
        data = json.loads(text, object_pairs_hook=unique)
        entries, projects = data.get("exclude", []), data.get("projects", {})
        if (set(data) - KEYS or not isinstance(entries, list)
                or any(type(data.get(k, False)) is not bool for k in ("review", "include_others"))) or not all(
                isinstance(v, str) and v.strip() for v in (*entries, *projects.keys(), *projects.values())):
            raise ValueError
        paths = [e for e in entries if is_path(e)]
        names = {folded(e.strip()) for e in entries if e not in paths}
        if any(map(unusable, names)):
            raise ValueError
        folders = [full_path(p) for p in paths]
        return (names, [same_case(p) for p in folders],
                unique([(project_key(full_path(k)), composed(v.strip())) for k, v in projects.items()]),
                [p for p in paths if not os.path.exists(Path(p.strip()).expanduser())], folders)
    except (OSError, ValueError, AttributeError, RuntimeError) as error:
        # An AI client does not get a path on this computer.
        if isinstance(error, PermissionError) and store.WRITER.get() != store.CLIENT:
            raise Waits(f"The entry {error.filename} of hooks.json is not valid, because it leads through a link that cannot be read, so nobody knows "
                        "which folder it means. Let this program read the link, or enter the folder itself.") from None
        # A setting that cannot be used must not turn into "nothing is excluded".
        raise RuntimeError(
            'hooks.json is not valid, so nothing was recalled or saved. It must look like {"exclude": ["project-name", '
            '"/path/to/folder"], "projects": {"/path/to/folder": "project-name"}, "review": true}. Other keys, relative paths and '
            'patterns are not allowed. Start a path with / or ~.') from None


def raw_settings():
    """Return the content of a valid hooks.json, in a profile with what the shared one leaves out since."""
    file = settings_file()
    if not present(file):
        return {}
    usable(file)
    # The text that is parsed is the one that is compared with the record, whatever is written meanwhile.
    text = file.read_text("utf-8")
    data = json.loads(text)
    if later := [e for e in added_since(text) if e not in data.get("exclude", [])]:
        data["exclude"] = [*data.get("exclude", []), *later]
    return data


def configure(exclude=None, include=None, review=None, include_others=None, excluded=None):
    """Add or remove one excluded project, replace them all, or turn a switch on or off."""
    # Two programs that change different keys at once must keep both.
    with store.locked(profiles.home() / "hooks.json"):
        write_settings(exclude, include, review, include_others, excluded)


def write_settings(exclude, include, review, others, excluded, named=()):
    # Read first, so that an entry that is added in between counts as a later one.
    shared = shared_exclusions()
    data = raw_settings()
    # What the user names now is decided, and so is what is no longer listed.
    doubt = doubted() - {exclude, include, *named}
    if exclude is not None and exclude not in data.get("exclude", []):
        data["exclude"] = [*data.get("exclude", []), exclude]
    if include is not None:
        data["exclude"] = [e for e in data.get("exclude", []) if e != include]
    if review is not None:
        data["review"] = review
    if others is not None:
        data["include_others"] = others
    added = [e for e in excluded or () if e not in data.get("exclude", [])] + ([exclude] if exclude is not None else [])
    if excluded is not None:
        data["exclude"] = list(dict.fromkeys(excluded))
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # The missing paths come fourth. One that is already in the file does not stop another change.
    if set(added) & set(parsed(text)[3]):
        raise ValueError("This folder does not exist, so it would exclude nothing.")
    if shared is not None:
        # Without a list of its own, nothing of an earlier record holds.
        first = not present(profiles.home() / "hooks.json")
        written = stamp(text)
        # A shared file that is away for a moment must not make the program forget what was taken out.
        if not first and not present(profiles.base() / "hooks.json"):
            before, shared, _ = copied_record()
            # A list that did not hold for the file stays without a stamp: it then counts as in doubt, not as taken out.
            if before != stamp(content(profiles.home() / "hooks.json")):
                written = None
        # First, because hooks.json then does not match it until it is written too, and all shared entries count.
        replace(copied_file(), json.dumps(dict(hooks=written, shared=shared,
                                              doubt=sorted(doubt & set(data.get("exclude", [])))), ensure_ascii=False) + "\n")
    replace(profiles.home() / "hooks.json", text)


def replace(file, text, follow=True):
    """Write a private file at once, so that no other process reads half of it. Without follow, a link is replaced too."""
    file.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=file.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(temporary, file.resolve() if follow else file)
    finally:
        Path(temporary).unlink(missing_ok=True)


def folder_excluded(folder, listed=None):
    listed = listed or settings()
    # What cannot be read is no reason to hold back a session when nothing is left out.
    return bool(listed[0] or listed[1]) and matched(*facts(folder), listed)


def facts(folder):
    """Return (places, names) by which an entry can leave out a folder: its own, and those of its repositories and links."""
    given, folder, (root, project) = Path(folder), resolved(folder), locate(folder)
    roots = [root, *repositories(folder), *repositories(root)]
    # A folder opened through symbolic links also goes by the name and the place of each.
    ways, links = spellings(given)
    return [[str(same_case(p)) for p in dict.fromkeys((folder, *roots, *ways))], sorted({folded(name) for name in (project, *(p.name for p in (*roots, *links)))})]


def spellings(path):
    """Return (the path as it is given and the places on its way, the links among these), or fail when the way ends elsewhere."""
    # Part by part as the system does, because ".." in a target goes up from where the links ahead of it lead.
    at, rest, ways, links = Path(path.anchor), [*path.parts[1:]], [path], []
    while rest:
        part = rest.pop(0)
        here = at.parent if part == ".." else at / part
        # The system stops at 40 links or earlier.
        if part != ".." and len(links) < 40 and here.is_symlink():
            links.append(here)
            target = Path(os.readlink(here))
            rest[:0] = target.parts[bool(target.anchor):]
            here = Path(at, target.anchor)
            ways.append(here.joinpath(*rest))
        at = here
    # Windows can write a real path in more than one way.
    if sys.platform != "win32" and same_case(at) != same_case(resolved(path)):
        raise RuntimeError("Nobody can tell through which folders this path leads.")
    return [p for p in (*ways, *links) if ".." not in p.parts], links


def matched(places, known, listed):
    names, targets, projects, _ = listed
    places = [Path(p) for p in places]
    known = {*known, *(folded(name) for path, name in projects.items() if same_case(path) in places)}
    known |= {name.removesuffix(".git") for name in known}
    return bool(names & known) or any(p.is_relative_to(t) for p in places for t in targets)


def gone(folder):
    """Tell whether a folder is no longer there. One that cannot be read is."""
    try:
        return not stat.S_ISDIR(os.stat(folder).st_mode)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return True
    except OSError:
        return False


def lost(folders, was):
    """Return the first folder of which nobody knows what it was, or "": None in was says so, or it is gone and not in was."""
    return next((f for f in folders if (was[f] is None if f in was else gone(f))), "")


def was_excluded(folder, listed, was):
    """Answer by the facts() of a folder when the session ended, or fail when it is gone without them.

    The path alone does not tell of which repository it was a worktree, what enclosed it or where a link led. Also for
    one that is there: another folder can have taken its place since.
    """
    listed = listed or settings()
    if not (listed[0] or listed[1]):
        return False
    if lost([folder], was):
        raise RuntimeError("A folder of this session is gone, or nobody knows what it was, so nobody can tell whether it is excluded.")
    return folder in was and matched(*was[folder], listed)


def leaves_out(folders=(), names=(), listed=None, was=None):
    """Tell whether the user leaves out one of these folders or of these names of a project, for sure or in doubt.

    A folder that cannot be read raises its error only when no other one is left out. was: {folder: its facts() when the
    session ended}. They count besides what the folder is now, and one that is gone without them raises an error too.
    """
    if not folders and not names:
        return False
    # Once for all of them, because reading it is most of the work.
    listed = listed or settings()
    if any(name_excluded(n, listed) for n in names):
        return True
    unknown = None
    for folder in folders:
        for asked in (folder_excluded, *([] if was is None else [lambda f, l: was_excluded(f, l, was)])):
            try:
                if asked(folder, listed):
                    return True
            except (RuntimeError, ValueError, OSError) as error:
                unknown = error
    if unknown:
        raise unknown
    return False


def unreadable(folders):
    """Return the first folder of which nobody can tell now whether an entry leaves it out, whatever is listed, or ""."""
    for folder in folders:
        try:
            # An entry that matches nothing, so that everything is read.
            folder_excluded(folder, ({"/"}, [], {}, []))
        except (RuntimeError, ValueError, OSError):
            return folder
    return ""


def session(folders=(), names=(), was=()):
    """Return how the user leaves out a session, by its folders or the names of its project: "out", only in "doubt", or "".

    "out" allows to delete what waits, "doubt" neither to send nor to delete it. Settings or a folder that cannot be read
    raise an error, because nobody knows the answer then, unless a name already leaves it out in doubt. That is never "out". So does a folder that is gone and not in was.
    """
    if not leaves_out(folders, names, was=was):
        return ""
    with contextlib.suppress(RuntimeError, ValueError, OSError):
        if leaves_out(folders, names, sure_settings(), was):
            return "out"
    # Also when nobody can tell whether it is out for sure: neither allows to send or to delete.
    return "doubt"


def name_in_doubt():
    """Tell whether any name is left out only in doubt. It can be an earlier name of a project, which only the notes know."""
    return any(not is_path(e) for e in doubted())


def identity(root):
    """Return host/path of the origin remote, or the folder when there is no usable origin."""
    git = root / ".git"
    config = git / "config"
    # Read directly, because an app started from the desktop may not have git on its PATH.
    if not git.is_symlink() and config.is_file():
        section = re.search(r'^\s*\[remote "origin"\][ \t]*\n(.*?)(?=^\s*\[|\Z)', config.read_text("utf-8", "replace"),
                            re.DOTALL | re.MULTILINE)
        line = section and re.search(r"^\s*url\s*=\s*(\S+)\s*$", section[1], re.MULTILINE)
        # Credentials in the URL are dropped here and never stored.
        url = line and re.fullmatch(r"(?:(?:https?|ssh|git)://(?:[^/]*@)?([^/@]+)/|(?:[^/@:]+@)?([^/@:]{2,}):(?!//))(.+)",
                                    line[1])
        if url:
            path = re.sub(r"(?:\.git)?$", "", url[3].split("?")[0].strip("/"))
            return f"{(url[1] or url[2]).casefold()}/{path}"
    return composed(root)


def describe(folder):
    """Return (repository root or folder, project name, whether hooks.json sets the name, owner of the name)."""
    root, project = locate(folder)
    mapped = settings()[2].get(project_key(root))
    return root, mapped or project, bool(mapped), identity(root)


def name_excluded(name, listed=None):
    """Tell whether an entry leaves out a project by its name, which covers every folder that uses it."""
    wanted = folded(name)
    return bool((listed or settings())[0] & {wanted, wanted.removesuffix(".git")})


# How many folders a look into the excluded ones lists, nearest first. Every recall does this, a move only once.
SEARCHED, SEARCHED_FOR_A_MOVE = 2_000, 20_000
# How far down it goes, and how many seconds each 2,000 folders may take. The event start has 5 in all.
SEARCH_DEPTH, SEARCH_SECONDS = 12, 2


def comparable(name):
    # A bare repository has the ending in the name of its folder.
    return folded(name).removesuffix(".git")


def looks_like_repository(path):
    """Tell whether a folder has .git. Where nobody can tell, it counts as one, so that its name is known."""
    try:
        return present(os.path.join(path, ".git"))
    except OSError:
        return True


@functools.lru_cache(maxsize=2)
def searched(folders, most, state):
    """Return ({name: folders}, unknown, cut) for all that is below these folders.

    Links, hidden folders and what is inside a repository are not followed. Below the first level only repositories count:
    a folder such as docs or default says nothing about the project of that name. unknown: one of these
    folders itself cannot be read, or not in time. cut: there is more than was searched, such as a closed folder further
    down. That one counts by its name, because stopping for each would stop the recall of all projects.
    state: a new value asks for a new look.
    """
    found, waiting, unknown, cut, end = {}, [(folder, 0) for folder in folders], False, False, time.monotonic() + SEARCH_SECONDS * max(1, most // SEARCHED)
    add = lambda path, name=None: found.setdefault(comparable(name or os.path.basename(path)), []).append(Path(path))
    for number, (place, depth) in enumerate(waiting):
        late = time.monotonic() > end
        # The nearest come first, so with depth all that is directly inside has been read.
        if number == most or late and depth:
            cut = True
            break
        if late:
            unknown = True
            break
        try:
            with os.scandir(place) as entries:
                inside = sorted(entries, key=lambda e: e.name)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            add(place)
            unknown, cut = unknown or not depth, True
            continue
        # One that can only be listed says nothing about what is in its folders.
        unknown = unknown or not depth and not os.access(place, os.X_OK)
        deeper = not looks_like_repository(place)
        for entry in inside:
            try:
                if not entry.is_dir():
                    continue
            except OSError as error:
                if error.errno == errno.ELOOP:
                    continue
                # A link to a place that cannot be read, or a folder that can only be listed. It counts under both names.
                target = real_path(entry.path)
                # Of a link that cannot be read itself nobody knows the other name.
                cut = cut or not entry.is_symlink() or os.path.islink(target)
                add(entry.path)
                add(entry.path, os.path.basename(target))
                continue
            repository = entry.name.endswith(".git") or looks_like_repository(entry.path)
            closed = not os.access(entry.path, os.R_OK | os.X_OK)
            if repository or closed or not depth:
                add(entry.path)
            if entry.is_symlink() or entry.name.startswith(".") or entry.name == "node_modules":
                continue
            cut = cut or deeper and closed
            if deeper and not repository:
                if depth < SEARCH_DEPTH:
                    waiting.append((entry.path, depth + 1))
                else:
                    cut = True
    return found, unknown, cut


@once
def changes(folders):
    def changed(folder):
        try:
            return os.stat(folder).st_mtime_ns
        except OSError:
            return 0
    # shortcut: a new folder deep inside is seen up to 30 seconds late. Look each time if that matters. A new entry counts at once.
    return (*map(changed, folders), int(time.monotonic() // 30))


def below(folders, most=SEARCHED):
    return searched(tuple(folders), most, changes(tuple(folders)))


def search_limit():
    """Say when the excluded folders hold more than recall looks through, or return an empty text."""
    unknown, cut = below(all_settings()[4])[1:]
    if unknown:
        return ("An excluded folder cannot be read, or not in time. Until it can be, recall may stay empty. "
                "Let this program read it, or list the names of the projects in it instead of the folder.")
    return (f"The excluded folders hold more than {SEARCHED:,} folders, go down more than {SEARCH_DEPTH} levels, take too long to read or hold a folder that cannot be read. Recall in other projects "
            "does not know the projects further down, so exclude those by their names too.") if cut else ""


def project_exclusion(name, most=SEARCHED):
    """Return whether hooks.json leaves out each place that it links to a project name: {True}, {False}, both or none.

    PermissionError: nobody can tell, because a place that may hold this project cannot be read, listed or searched in time.
    """
    _, _, projects, _, folders = all_settings()
    wanted = comparable(name)
    if name_excluded(name):
        return {True}
    # An excluded folder is often a parent of the projects.
    inside, unknown, _ = below(folders, most)
    found, unread, closed = [], False, next((f for f in folders if unknown and not gone(f) and not os.access(f, os.R_OK | os.X_OK)), None)
    for folder in (*folders, *projects, *inside.get(wanted, [])):
        try:
            root, project = locate(folder)
            # As in describe, which reads the settings each time.
            found.append((root, projects.get(project_key(root)) or project))
        except OSError:
            closed = closed or folder
            # Its own name, the one that hooks.json gives it and, for a link, those of its target are all that is known.
            real = Path(real_path(folder))
            if wanted in {comparable(n) for p in (folder, real) for n in (p.name, projects.get(project_key(p)) or p.name)}:
                if any(same_case(p).is_relative_to(same_case(f)) for p in (folder, real) for f in folders):
                    return {True}
                unread = True
            # It can also be a worktree of a repository with any other name.
            unknown = True
    # An excluded folder inside a repository does not leave out the project itself.
    result = {folder_excluded(root) for root, project in found if comparable(project) == wanted}
    # Another folder with this name says nothing about the one that nobody can see. Only for a move, which the user asks for,
    # is it enough that the user named the folder of the project.
    named = most > SEARCHED and False in result and wanted in map(comparable, projects.values())
    if True not in result and (unread or unknown and not named):
        error = PermissionError("A folder in hooks.json cannot be read or searched in time.")
        # Not in the text, because an AI client does not get a path on this computer.
        error.folder = closed and str(closed)
        raise error
    return result


def left_out(name, about):
    """Tell whether hooks.json leaves out a project, also by a name that it had before or an alias. about: see brain.about_projects."""
    return any(True in project_exclusion(n) for n in (name, *other_names(name, about)))


def other_names(name, about):
    """Return the other names of a project, also those that its description took along when its rename is half done."""
    item = about.get(name, {})
    return [*item.get("aliases", ()), *item.get("earlier", ())]


def hidden_projects(snapshot, names):
    import brain

    about = brain.about_projects(snapshot)
    with read_once():
        return {name for name in names if left_out(name, about)}
