"""A cleanup said in plain words, read by a small fixed grammar and never by a model. Only the user's sentence is read, never a note."""
import json
import re
from datetime import date, timedelta

import brain
import digest
import hook
import organize
import store

# Each sentence must match one form as a whole. What the forms do not say is refused, never guessed.
NAME, DAYS = r"(?P<tag>[^\s,.]{1,128})", r"(?P<days>\d{1,4})"
SUBJECTS = {"drafts": "draft", "unreviewed drafts": "draft", "unreviewed notes": "draft", "active notes": "active",
            "canonical notes": "canonical", "notes": "",
            "초안": "draft", "검토 안 한 초안": "draft", "검토 안 한 노트": "draft", "활성 노트": "active", "확정 노트": "canonical", "노트": "",
            "borradores": "draft", "borradores sin revisar": "draft", "notas sin revisar": "draft", "notas activas": "active",
            "notas canónicas": "canonical", "notas": ""}
STATUS = {"draft": "draft", "active": "active", "deprecated": "deprecated", "초안": "draft", "활성": "active", "폐기": "deprecated",
          "borrador": "draft", "activas": "active", "obsoletas": "deprecated"}


def _one(words):
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


def _forms():
    en = rf"(?P<subject>{_one(k for k in SUBJECTS if k.isascii() and not k.startswith(('borr', 'nota')))})" \
         rf"(?: in project (?P<project>\S+))?(?: older than {DAYS} days?)?"
    es = rf"(?P<subject>{_one(k for k in SUBJECTS if k.startswith(('borr', 'nota')))})" \
         rf"(?: del proyecto (?P<project>\S+))?(?: de más de {DAYS} días?)?"
    ko = rf"(?:(?P<project>\S+) 프로젝트의 )?(?:{DAYS}일 (?:넘은|지난) )?(?P<subject>{_one(k for k in SUBJECTS if re.search('[가-힣]', k))})"
    return [("add", rf"tag {en} (?:for|as|with) {NAME}"), ("remove", rf"untag {en} from {NAME}"),
            ("status", rf"mark {en} as (?P<status>draft|active|deprecated)"),
            ("add", rf"etiquetar {es} (?:como|para) {NAME}"), ("remove", rf"quitar la etiqueta {NAME} de {es}"),
            ("status", rf"marcar {es} como (?P<status>borrador|activas|obsoletas)"),
            ("add", rf"{ko}에 {NAME} 태그 (?:달아|달기|붙여|붙이기)"), ("remove", rf"{ko}에서 {NAME} 태그 (?:떼|떼기|제거)"),
            ("status", rf"{ko}[를을] (?P<status>초안|활성|폐기)(?:으)?로 표시")]


def read(sentence):
    """Return the conditions and the action of a sentence, or refuse it."""
    text = " ".join(sentence.split()).rstrip(".")
    found = [(action, m.groupdict()) for action, form in _forms() if (m := re.fullmatch(form, text, re.IGNORECASE))]
    if len(found) != 1:
        raise ValueError("This sentence is not fully understood, so nothing is done. The forms are in docs/cli.md, for example: "
                         "tag unreviewed drafts older than 30 days for review")
    action, said = found[0]
    rule = dict(action=action, status=SUBJECTS[said["subject"].lower()], project=said.get("project") or "",
                days=int(said["days"]) if said.get("days") else None)
    if action == "status":
        return dict(rule, value=STATUS[said["status"].lower()])
    organize.check_tags(said["tag"])
    return dict(rule, value=brain.clean_tags([said["tag"]])[0])


def matching(snapshot, rule):
    """Return {id: changed fields} for the notes of a rule. Standing instructions, digests and held notes are never touched."""
    project = rule["project"] and brain.named_project(snapshot, rule["project"])
    oldest = rule["days"] is not None and (date.fromisoformat(brain.today()) - timedelta(days=rule["days"])).isoformat()
    fields = {}
    for key, row in organize.permitted(snapshot).items():
        if (digest.is_held(row) or digest.is_digest(row) or "standing" in row["tags"] or not brain.in_project(row, project)
                or rule["status"] and row["status"] != rule["status"] or not rule["status"] and row["status"] == "deprecated"
                or oldest and row["created_at"][:10] >= oldest):
            continue
        if rule["action"] == "status":
            new = dict(status=rule["value"])
        else:
            tags = [t for t in row["tags"] if t != rule["value"]] + ([rule["value"]] if rule["action"] == "add" else [])
            new = dict(tags=brain.clean_tags(tags))
        if any(set(v) != set(row[k]) if k == "tags" else v != row[k] for k, v in new.items()):
            fields[key] = new
    return fields


def run(rule, agree):
    """Preview a rule, and apply it after a yes if no matching note changed since."""
    seen = {}

    def plan(snapshot, notes):
        fields = matching(snapshot, rule)
        now = {k: notes[k]["revision"] for k in fields}
        if seen and seen != now:
            raise ValueError("A note changed since the preview. Nothing was changed.")
        seen.update(now)
        changes = [dict(id=k, before=notes[k][name], after=value, **store.mark(notes[k]))
                   for k, new in list(fields.items())[:organize.SHOWN] for name, value in new.items()]
        return dict(conditions=rule, changes=changes), fields

    shown = organize.bulk(plan, False, "Cleanup rule")
    if agree is None or not shown["count"] or shown.get("refused"):
        return shown
    if not agree(shown, "Apply these changes?"):
        return shown
    return organize.bulk(plan, True, "Cleanup rule")


def path():
    return hook.home() / "cleanup-rules.json"


def saved():
    try:
        data = json.loads(path().read_text("utf-8"))
        if not isinstance(data, dict) or not all(isinstance(v, dict) and isinstance(v.get("sentence"), str) for v in data.values()):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        raise ValueError("cleanup-rules.json cannot be read. Correct or delete it.") from None
    return data


def command(sentence, rule, save, apply, disable, enable, agree):
    if store.WRITER.get() == store.CLIENT and (save or apply or disable or enable):
        raise ValueError("Only the user can save or apply a cleanup rule, on the command line.")
    if name := disable or enable:
        with store.locked(path()):
            data = saved()
            if name not in data:
                raise ValueError("There is no such rule.")
            data[name]["off"] = bool(disable)
            store.write_file(path(), json.dumps(data, ensure_ascii=False).encode())
        return dict(rule=name, off=bool(disable))
    if rule:
        if sentence or save:
            raise ValueError("--rule takes the saved sentence. Leave out the sentence and --save.")
        if rule not in (data := saved()):
            raise ValueError("There is no such rule.")
        if data[rule].get("off"):
            raise ValueError("This rule is disabled.")
        sentence = data[rule]["sentence"]
    if not sentence:
        return dict(rules=saved())
    understood = read(sentence)
    shown = run(understood, agree if apply else None)
    if save:
        if not agree(shown, "Save this rule?"):
            return dict(shown, saved=False)
        with store.locked(path()):
            store.write_file(path(), json.dumps({**saved(), save: dict(sentence=sentence, off=False)}, ensure_ascii=False).encode())
        return dict(shown, saved=True)
    return shown
