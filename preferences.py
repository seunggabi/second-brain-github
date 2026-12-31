"""The settings that only the user can change, in one table for the page and cli.py. Each one stays where it was stored.

HTTP programs may read them, without the lists that name projects or people.
"""
import json
from typing import NamedTuple

import hook
import phone
import profiles
import proposals
import sources
import store
import trash


class Setting(NamedTuple):
    default: object
    range: str
    read: object
    write: object
    # Can delete notes or versions, or open what is closed, so nothing changes without apply.
    confirm: bool = False
    # Names projects or people, so an AI client does not get it.
    private: bool = False


def keep_versions(value, apply):
    if apply:
        hook.replace(store.versions_file(), json.dumps(dict(kept=value)) + "\n")
    return {}


def source_rules():
    found = sources.rules()
    return None if found is None else [f"{provider}:{project}" for provider, project in found]


def allow_sources(value, apply):
    if value is None:
        if apply:
            (profiles.home() / "sources.json").unlink(missing_ok=True)
        return {}
    found = sources.show(value, apply)
    return dict(flows=found["flows"])


def configure(key):
    def write(value, apply):
        hook.configure(**{key: value})
        return {}
    return write


def leave_out(value, apply):
    # Checked in the preview too, so that an entry is not refused only after the user said yes.
    try:
        missing = hook.parsed(json.dumps(dict(exclude=value)))[3]
    except RuntimeError:
        raise ValueError("excluded takes project names, or full paths that start with / or ~, without patterns. Nothing was changed.") from None
    if set(missing) - set(hook.raw_settings().get("exclude", [])):
        raise ValueError("This folder does not exist, so it would exclude nothing. Nothing was changed.")
    if apply:
        hook.configure(excluded=value)
        hook.discard_excluded()
    return {}


def import_at_start(value, apply):
    phone.command(on=value, off=not value)
    return {}


def allow_logins(value, apply):
    phone.command(allow=value)
    return {}


def delete_after(value, apply):
    found = trash.retention(value, apply)
    return dict(count=found["count"], left=found["left"])


ON_OFF = "on or off"
TABLE = dict(
    trash_days=Setting(0, f"0 to {trash.LONGEST} days, and 0 keeps notes in the trash", lambda: trash.days() or 0, delete_after, confirm=True),
    versions_kept=Setting(store.VERSIONS_KEPT, f"{store.FEWEST_VERSIONS} to {store.VERSIONS_KEPT}", store.versions_kept, keep_versions, confirm=True),
    review_large_changes=Setting(False, ON_OFF, proposals.on, lambda value, apply: proposals.switch(value) and {}),
    review_captures=Setting(False, ON_OFF, lambda: hook.raw_settings().get("review", False), configure("review")),
    include_others=Setting(False, ON_OFF, hook.include_others, configure("include_others")),
    phone_import_at_start=Setting(False, ON_OFF, lambda: phone.settings()["at_start"], import_at_start),
    phone_allowed_logins=Setting([], "GitHub logins", lambda: phone.settings()["allow"], allow_logins, private=True),
    excluded=Setting([], "project names, or full paths of folders", lambda: hook.raw_settings().get("exclude", []),
                     leave_out, confirm=True, private=True),
    source_rules=Setting(None, f"SOURCE:PROJECT rules, where the sources are {', '.join(sources.PROVIDERS)} and * means every project",
                         source_rules, allow_sources, confirm=True, private=True),
)


def shown(name):
    setting = TABLE[name]
    out = dict(name=name, default=setting.default, range=setting.range, confirm=setting.confirm)
    try:
        return dict(out, value=setting.read())
    except (ValueError, RuntimeError, OSError) as error:
        # One damaged file must not hide the other settings.
        return dict(out, value=None, problem=str(error))


def listed():
    client = store.WRITER.get() == store.CLIENT
    return [shown(name) for name, setting in TABLE.items() if not (client and setting.private)]


def typed(setting, value):
    """Return the value in the type of the default, or None when it is not one. Text is what the command line gives."""
    if isinstance(setting.default, bool):
        return value if type(value) is bool else dict(on=True, true=True, off=False, false=False).get(str(value).lower())
    if isinstance(setting.default, int):
        if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) < 6:
            return int(value)
        return value if type(value) is int else None
    if isinstance(value, str):
        value = value.split(",")
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [v.strip() for v in value if v.strip()]


def change(name, value=None, apply=False, reset=False):
    """Set one setting, or set it back with reset. One that can lose something only shows what would happen without apply."""
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can change settings, in the dashboard or on the command line.")
    if name not in TABLE:
        raise ValueError(f"Unknown setting. Use: {', '.join(TABLE)}.")
    setting = TABLE[name]
    wanted = setting.default if reset else typed(setting, value)
    invalid = f"{name} takes {setting.range}. Nothing was changed."
    if wanted is None and not reset:
        raise ValueError(invalid)
    if name == "versions_kept" and not store.FEWEST_VERSIONS <= wanted <= store.VERSIONS_KEPT or (
            name == "trash_days" and not 0 <= wanted <= trash.LONGEST):
        raise ValueError(invalid)
    done = apply or not setting.confirm
    found = setting.write(wanted, done)
    return dict(shown(name), applied=done, **({} if done else dict(new=wanted)), **found)
