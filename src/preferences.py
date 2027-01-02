"""The settings that only the user can change, in one table for the page and cli.py. Each one stays where it was stored.

HTTP programs may read them, without the lists that name projects or people.
"""
import contextlib
import json
import os
import re
from typing import NamedTuple

import access
import brain
import choices
import contacts
import dates
import decisions
import digest
import excluded
import feedback
import hook
import links
import local_copy
import outbox
import phone
import profiles
import proposals
import search_text
import sources
import store
import trash


class Setting(NamedTuple):
    default: object
    range: str
    read: object
    write: object
    # Whether a change from old to new can delete something or open what is closed, so that nothing changes without apply.
    asks: object
    # Refuses a value that write would refuse, and returns what the question should say. Runs without apply too.
    check: object = lambda value: {}
    # The file that the other writers of this setting lock, for the lists that are replaced as a whole.
    lock: object = None
    # Names projects or people, so an AI client does not get it.
    private: bool = False
    # One sentence for a choice that its name does not explain.
    about: str = ""


ALWAYS = lambda old, new: True
TURNED_ON = lambda old, new: new is True
TURNED_OFF = lambda old, new: new is False
ALL_HERE = "The rules of the base profile do not apply in this profile after this, so every source is allowed here."
CHANGED = "This setting changed since it was read. Load the page again. Nothing was written."
UNREADABLE = "This setting cannot be read on this computer. Look at it in the dashboard or with cli.py settings."
LOST = "The file with this number cannot be read. Saving starts a new one, so the other numbers that you set in it go back to their defaults."
LOOSER = ("The file with this number cannot be read. Saving starts a new one, so the other numbers that you set in it go back to their "
          "defaults. The number you give is also looser than the default.")
UNSEEN = object()


def keep_versions(value):
    hook.replace(store.versions_file(), json.dumps(dict(kept=value)) + "\n")


def source_rules():
    found = sources.rules()
    return None if found is None else [f"{provider}:{project}" for provider, project in found]


def over_base():
    """Say whether this is a profile and the base profile has rules of its own."""
    return profiles.home() != profiles.base() and os.path.lexists(profiles.base() / "sources.json")


def check_sources(value):
    if value is not None:
        sources.parsed(value)
        return {}
    return dict(note=ALL_HERE) if over_base() else {}


def allow_sources(value):
    if value is None and not over_base():
        (profiles.home() / "sources.json").unlink(missing_ok=True)
    else:
        sources.write(None if value is None else sources.parsed(value))


def configure(key):
    return lambda value: excluded.configure(**{key: value})


def check_excluded(value):
    try:
        missing = excluded.parsed(json.dumps(dict(exclude=value)))[3]
    except excluded.Waits as error:
        raise ValueError(str(error)) from None
    except RuntimeError:
        raise ValueError("excluded takes project names, or full paths that start with / or ~, without patterns. Nothing was changed.") from None
    if set(missing) - set(excluded.raw_settings().get("exclude", [])):
        raise ValueError("This folder does not exist, so it would exclude nothing. Nothing was changed.")
    return {}


def leave_out(value, named=()):
    excluded.write_settings(None, None, None, None, value, named)
    hook.discard_excluded()


def read_budgets():
    return [f"{client}:{most}" for client, most in hook.budgets().items()]


def parsed_budgets(value):
    """Return {client: tokens} of entries such as claude:1500."""
    found = [re.fullmatch(r"\s*(\w+)\s*:\s*([0-9]{1,6})\s*", entry, re.ASCII) for entry in value]
    low, high = hook.BUDGETS
    out = {m[1]: int(m[2]) for m in found if m and m[1] in hook.CLIENTS and low <= int(m[2]) <= high}
    if len(out) != len(value):
        raise ValueError(f"recall_budgets takes {BUDGET_RANGE}, each client once. Nothing was changed.")
    return out


def check_budgets(value):
    parsed_budgets(value)
    return {}


def check_rights(value):
    access.parsed(value)
    return {}


def check_logins(value):
    phone.logins(value)
    return {}


def counted(found):
    return dict(count=found["count"], left=found["left"])


def number(name, default, about, looser=lambda old, new: False, file=choices.path, ranges=choices.RANGES):
    low, high = ranges[name]

    def read():
        choices.load(file)
        return choices.read(file, ranges).get(name, default)

    def check(value):
        try:
            choices.load(file)
        except ValueError:
            # A folder cannot be replaced by a new file, so there is nothing to ask.
            if os.path.isdir(file()):
                raise
            return dict(note=LOOSER if looser(default, value) else LOST)
        return {}
    # Without the stored value nobody knows whether the new one is looser.
    return Setting(default, f"{low} to {high}", read, lambda value: choices.write(file, ranges, name, value),
                   lambda old, new: old is None or looser(old, new), check, about=about)


def search_setting(name, about):
    return number(name, search_text.NEEDED[name], about, file=search_text.needed_file, ranges=search_text.RANGES)


def ranking():
    """List what else decides the order of a search. These values were measured together, so nobody can change them here."""
    rows = dict(
        search_first=("words as typed", "A note whose ID is the query comes first, then those with all words of the query, then those with the words without particles or spacing."),
        search_fusion=(brain.FUSION, "The other notes are ordered by the sum of 1 / (this number + place), with their place by meaning and their place by shared letters."),
        search_long_note=(search_text.LONG_NOTE, "A long note counts as its closest part and has to be this many percent closer in meaning."),
        search_part=(search_text.PART, "A note with more characters than this is compared in parts."),
        search_letters=(search_text.MAX_GRAMS, "A query with more different pieces of words than this is not compared by letters."),
        search_ties=("reviewed, own words, last change", "Notes that match the same come in this order: reviewed before drafts, your own before those of others and of sessions, then the last change first."),
        search_days=("days in the question", "Notes of the days that a question names come first, beside the best of the others."),
        search_model=(brain.MODEL, "This model on your computer compares the meaning."))
    return [dict(name=name, value=value, fixed=True, about=about) for name, (value, about) in rows.items()]


ON_OFF = "on or off"
BUDGET_RANGE = f"CLIENT:TOKENS pairs with {hook.BUDGETS[0]} to {hook.BUDGETS[1]} tokens, where the clients are {', '.join(hook.CLIENTS)}"
TABLE = dict(
    trash_days=Setting(0, f"0 to {trash.LONGEST} days, and 0 keeps notes in the trash", lambda: trash.days() or 0,
                       lambda value: counted(trash.retention(value, True)), ALWAYS, lambda value: counted(trash.retention(value))),
    versions_kept=Setting(store.VERSIONS_KEPT, f"{store.FEWEST_VERSIONS} to {store.VERSIONS_KEPT}", store.versions_kept, keep_versions, ALWAYS),
    auto_link_confidence=Setting(0, f"{links.LOWEST} to 100, and 0 links nothing without you", links.lowest, links.set_lowest,
                                 lambda old, new: new > 0 and not 0 < (old or 0) <= new),
    search_least_meaning=search_setting("meaning", "A note without the words of the query is found from this closeness in meaning, so a higher number gives fewer and closer results."),
    search_least_letters=search_setting("letters", "A note is also found when it shares this part of the letters of the query, so a higher number forgives fewer other spellings."),
    snippet_length=number("snippet_length", search_text.SNIPPET, "A result of recall and Ask quotes at most this many characters of its note."),
    old_note_days=number("old_note_days", digest.STALE_DAYS["unchanged"],
                         "A note that nobody changed for this many days counts as old, unless it says itself how long it holds."),
    decision_review_days=number("decision_review_days", decisions.FIRST_REVIEW,
                                "The first review of an open decision suggests to look again after this many days. Each later one suggests half of the time before."),
    trigger_least_meaning=number("trigger_least_meaning", round(decisions.TRIGGER_SIMILARITY * 100),
                                 "Without its trigger words in the question, a standing instruction comes up from this closeness in meaning. "
                                 "A lower number brings up more that do not fit, and at 100 nearly only the words count.", lambda old, new: new < old),
    burst_notes=number("burst_notes", digest.BURST_NOTES,
                       "When this many notes were saved within 10 minutes, the next ones of AI clients wait for your review.", lambda old, new: new > old),
    set_clear_dates=Setting(False, ON_OFF, dates.sets_due, dates.set_due, lambda old, new: False,
                            about="When the text of a new note names one clear later day, that day becomes its due date. Undo takes only the date back."),
    rank_by_votes=Setting(False, ON_OFF, feedback.enabled, feedback.enable, lambda old, new: False,
                          about="Your votes move a search result a few places for the same query. No result is added or removed."),
    keep_unsent=Setting(False, ON_OFF, outbox.enabled, outbox.enable, lambda old, new: False,
                        about="A new note of the command line or an AI client that could not be sent to GitHub is kept on this computer until you send or discard it."),
    review_large_changes=Setting(False, ON_OFF, proposals.on, proposals.switch, TURNED_OFF),
    review_captures=Setting(False, ON_OFF, lambda: excluded.raw_settings().get("review", False), configure("review"), TURNED_OFF),
    include_others=Setting(False, ON_OFF, excluded.include_others, configure("include_others"), TURNED_ON),
    local_copy=Setting(True, ON_OFF, local_copy.chosen, local_copy.switch, TURNED_OFF,
                       about="The copy of your notes and the vectors of their text on this computer are not encrypted. Off deletes both, and every program then reads all notes from GitHub when it starts."),
    mask_contacts=Setting(False, ON_OFF, contacts.on, contacts.switch, TURNED_OFF,
                          about="AI clients get placeholders such as [masked email 1] for email addresses and phone numbers. Your notes, their Git history and your own screens keep them."),
    recall_budgets=Setting([], BUDGET_RANGE, read_budgets, lambda value: hook.replace(hook.budgets_file(), json.dumps(parsed_budgets(value)) + "\n"),
                           lambda old, new: False, check_budgets, lambda: hook.budgets_file(),
                           about="Automatic recall sends a client at most this many tokens, and never more than 6,000 characters. The tokens are an estimate that counts rather too many, because no client tells its exact count."),
    phone_import_at_start=Setting(False, ON_OFF, lambda: phone.settings()["at_start"],
                                  lambda value: phone.command(on=value, off=not value), TURNED_ON),
    phone_allowed_logins=Setting([], "GitHub logins", lambda: phone.settings()["allow"], lambda value: phone.change(False, False, value),
                                 ALWAYS, check_logins, lambda: phone.settings_path().with_name("phone-settings"), private=True),
    client_rights=Setting([], access.TAKES, access.read, access.write, ALWAYS, check_rights, access.file, private=True,
                          about="With an entry here each AI client sees and changes only what its registration allows, and one without a known registration gets no notes."),
    excluded=Setting([], "project names, or full paths of folders", lambda: excluded.raw_settings().get("exclude", []), leave_out,
                     ALWAYS, check_excluded, lambda: hook.home() / "hooks.json", private=True),
    source_rules=Setting(None, f"SOURCE:PROJECT rules, where the sources are {', '.join(sources.PROVIDERS)} and * means every project",
                         source_rules, allow_sources, ALWAYS, check_sources, lambda: profiles.home() / "sources.json", private=True),
)

NUMBERS = dict(choices.RANGES, search_least_meaning=search_text.RANGES["meaning"], search_least_letters=search_text.RANGES["letters"])


def is_list(name):
    return TABLE[name].lock is not None


def shown(name):
    setting = TABLE[name]
    out = dict(name=name, default=setting.default, range=setting.range, **(dict(about=setting.about) if setting.about else {}))
    try:
        value = setting.read()
        note = name == "excluded" and excluded.shared_note()
        return dict(out, value=value, **(dict(note=note) if note else {}))
    except (ValueError, RuntimeError, OSError) as error:
        # One damaged file must not hide the other settings. The message can hold a path with the account name.
        return dict(out, value=None, problem=UNREADABLE if store.WRITER.get() == store.CLIENT else str(error))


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


def edited(name, old, add, remove):
    """Return the list with single entries added and removed. An entry is taken whole, also with a comma."""
    add, remove = ([e.strip().removeprefix("@") if name == "phone_allowed_logins" else e.strip() for e in entries]
                   for entries in (add, remove))
    if not is_list(name):
        raise ValueError(f"{name} is not a list. Nothing was changed.")
    if not all((*add, *remove)) or set(remove) - set(old or []):
        raise ValueError(f"Give entries to add, and entries of {name} to remove. Nothing was changed.")
    return list(dict.fromkeys([*(e for e in old or [] if e not in remove), *add]))


def change(name, value=None, apply=False, reset=False, seen=UNSEEN, add=(), remove=()):
    """Set one setting, or set it back with reset. One that can delete or open something only shows the change without apply.

    seen: the value that the caller read. A stored one that differs is not replaced. add, remove: single entries of a list.
    """
    if store.WRITER.get() == store.CLIENT:
        raise ValueError("Only the user can change settings, in the dashboard or on the command line.")
    if name not in TABLE:
        raise ValueError(f"Unknown setting. Use: {', '.join(TABLE)}.")
    setting = TABLE[name]
    with store.locked(setting.lock()) if setting.lock else contextlib.nullcontext():
        unread = False
        try:
            old = setting.read()
        except (ValueError, RuntimeError, OSError):
            if add or remove:
                raise
            # A damaged file can be repaired by setting the value again.
            old, unread = None, True
        if seen is not UNSEEN and seen != old:
            raise ValueError(CHANGED)
        # As the list stores them, so that a doubt is settled also when a space came along.
        add, remove = [e.strip() for e in add], [e.strip() for e in remove]
        if add or remove:
            wanted = edited(name, old, add, remove)
        else:
            wanted = setting.default if reset else typed(setting, value)
        invalid = f"{name} takes {setting.range}. Nothing was changed."
        if wanted is None and not reset:
            raise ValueError(invalid)
        if name == "versions_kept" and not store.FEWEST_VERSIONS <= wanted <= store.VERSIONS_KEPT or (
                name == "trash_days" and not 0 <= wanted <= trash.LONGEST) or (
                name == "auto_link_confidence" and wanted and not links.LOWEST <= wanted <= 100) or (
                name in NUMBERS and not NUMBERS[name][0] <= wanted <= NUMBERS[name][1]):
            raise ValueError(invalid)
        found = setting.check(wanted)
        if is_list(name):
            found = dict(found, added=[e for e in wanted or () if e not in (old or ())],
                         removed=[e for e in old or () if e not in (wanted or ())])
        # None is also what a file that cannot be read looks like, and setting it back can open what that file closes.
        done = apply or wanted == old and not unread or not setting.asks(old, wanted)
        # Adding an entry that counts only in doubt settles it, also when the list stays as it is. That needs --apply.
        if name == "excluded" and not apply and set(add) & excluded.doubted():
            done = False
        if done:
            # An entry that the user adds again is decided, also when the list had it already.
            written = setting.write(wanted, add) if name == "excluded" and apply else setting.write(wanted)
            # Only the trash says what it did.
            if name == "trash_days":
                found = written
            # The question whether to lose the other numbers is answered.
            elif name in NUMBERS:
                found = {}
    return dict(shown(name), applied=done, **({} if done else dict(new=wanted)), **found)
