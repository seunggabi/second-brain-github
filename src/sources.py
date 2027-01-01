"""Rules for which capture sources may add notes to which project. Without a file every source is allowed, as before."""
import json
import os
import tempfile

import profiles

# The clients whose sessions are captured, and the two imports.
PROVIDERS = ("claude", "codex", "cursor", "devin", "opencode", "import", "obsidian")
NOT_ALLOWED = "sources.json does not allow this source for this project"


def path():
    own = profiles.home() / "sources.json"
    # As with hooks.json, a new profile must not open what is closed everywhere else.
    return own if os.path.lexists(own) else profiles.base() / "sources.json"


def parsed(rules):
    import excluded

    pairs = []
    for rule in rules:
        provider, colon, project = rule.partition(":")
        if provider not in PROVIDERS or not colon or not project.strip() or project.strip() != "*" and excluded.unusable(project.strip()):
            raise ValueError(f"A rule must look like claude:project-name or import:*. The sources are {', '.join(PROVIDERS)}.")
        pairs.append((provider, project.strip()))
    return list(dict.fromkeys(pairs))


def rules():
    """Return the allowed (source, project) pairs, or None without a file. A file that cannot be used allows nothing."""
    file = path()
    if not os.path.lexists(file):
        return None
    import excluded

    try:
        data = json.loads(file.read_text("utf-8"), object_pairs_hook=excluded.unique)
        # The user set a profile back to the default, which the rules of the base profile must not replace.
        if data == {"allow": None} and file.parent != profiles.base():
            return None
        if set(data) != {"allow"} or not isinstance(data["allow"], list) or not all(isinstance(r, str) for r in data["allow"]):
            raise ValueError
        return parsed(data["allow"])
    except (OSError, ValueError, TypeError):
        raise RuntimeError('sources.json is not valid, so nothing was captured or imported. It must look like '
                           '{"allow": ["claude:project-name", "import:*"]}.') from None


def allowed(provider, project, given):
    import excluded

    return given is None or any(p == provider and (name == "*" or excluded.folded(name) == excluded.folded(project))
                                for p, name in given)


def show(allow=None, apply=False):
    """Show the rules, or what new ones would change for each source and known project. Writes only with apply."""
    import brain
    import organize
    import store

    given = rules()
    wanted = given if allow is None else parsed(r for r in allow if r.strip())
    if apply and allow is None:
        raise ValueError("Give the rules with --allow.")
    snapshot = store.load()
    # The rules can name a project without notes, or in another spelling.
    hidden = organize.excluded({*(p for r in brain.live(snapshot) for p in brain.projects_of(r)),
                                *(name for _, name in (*(given or ()), *(wanted or ())) if name != "*")}, snapshot)
    projects = sorted({p for r in brain.live(snapshot) for p in brain.projects_of(r)} - hidden)
    flows = [dict(source=provider, project=project, now=now, then=then) for provider in PROVIDERS for project in projects
             if (now := allowed(provider, project, given)) != (then := allowed(provider, project, wanted)) or allow is None and not now]
    if apply:
        with store.locked(profiles.home() / "sources.json"):
            write(wanted)

    def listed(pairs):
        return "none, every source is allowed" if pairs is None else [f"{p}:{name}" for p, name in pairs if name not in hidden]
    return dict(applied=apply, rules=listed(wanted if apply else given), **({} if allow is None or apply else dict(new_rules=listed(wanted))),
                flows=flows)


def write(pairs):
    file = profiles.home() / "sources.json"
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=file.parent)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump(dict(allow=None if pairs is None else [f"{p}:{name}" for p, name in pairs]), out, ensure_ascii=False, indent=2)
    os.replace(temporary, file)
