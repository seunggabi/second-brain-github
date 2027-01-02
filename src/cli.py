"""Command line access to every memory tool, plus export, import, rollback and Obsidian import."""
import argparse
import asyncio
import base64
import contextlib
import getpass
import json
import os
import re
import sys
import tempfile

from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult

import activity
import brain
import facts
import feed
import walkthrough
import webpage
import bundle
import calendar_import
import care
import chats
import cleanup
import compare
import completions
import derived
import device
import feedback
import github_capture
import imap_mail
import links
import mail
import manifests
import mend
import notion
import notion_pages
import organize
import obsidian
import evidence
import outbox
import phone
import phone_copy
import portability
import preferences
import privacy
import reports
import rerank
import profiles
import proposals
import readers
import returned
import scope
import share
import simulate
import sources
import storage
import store
import tasks
import subscriptions
import team
import trash
import vault
import watch


class ConfirmationRequired(ValueError):
    pass


def print_error(code, message, as_json):
    print(json.dumps(dict(error=dict(code=code, message=message)), ensure_ascii=False) if as_json
          else f"error: {message}", file=sys.stderr)


class Parser(argparse.ArgumentParser):
    as_json = False

    def error(self, message):
        # The default message repeats the rejected value, which may be a secret that ends up in a log.
        known = re.match(r"(argument [\w/, -]+: )?(invalid \w+ value|invalid choice|expected [\w ]+"
                         r"|unrecognized arguments|the following arguments are required: .*)", message)
        message = known[0] if known else "invalid arguments"
        if not self.as_json:
            super().error(message)
        print_error("usage", message, True)
        sys.exit(2)


def options(schema):
    """Translate one JSON schema property to argparse. Unusual types are entered as JSON."""
    schema = next((s for s in schema.get("anyOf", []) if s.get("type") != "null"), schema)
    if schema.get("type") == "boolean":
        return dict(action=argparse.BooleanOptionalAction)
    if schema.get("type") == "array":
        return dict(options(schema.get("items", {})), action="append")
    kind = dict(string=str, integer=int, number=float).get(schema.get("type"), json.loads)
    return dict(type=kind, choices=schema.get("enum"))


def build_parser(tools):
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", dest="_json", action="store_true", default=argparse.SUPPRESS,
                        help="print JSON for scripts")
    parser = Parser(prog="cli.py", description=__doc__, parents=[shared],
                                     epilog="Pass - as a text value to read it from standard input.")
    commands = parser.add_subparsers(dest="_command", required=True, metavar="command")

    def command(name, about):
        # argparse expands % in help. Abbreviated options would change meaning when a tool gains a parameter.
        about = about.replace("%", "%%")
        return commands.add_parser(name, help=about.split("\n")[0], description=about, parents=[shared],
                                   allow_abbrev=False)

    for tool in tools:
        sub, required = command(tool.name, tool.description or ""), tool.inputSchema.get("required", [])
        for name, schema in tool.inputSchema["properties"].items():
            settings = options(schema)
            if (tool.name, name) == ("undo", "id"):
                sub.add_argument(name, nargs="?", default="", **settings)
            elif name in required and "action" not in settings:
                sub.add_argument(name, **settings)
            else:
                sub.add_argument(f"--{name}", dest=name, required=name in required, default=argparse.SUPPRESS,
                                 **settings)
        if tool.name in ("search_memories", "recall"):
            sub.add_argument("--no-votes", dest="_plain", action="store_true", help="the order without your votes")
        if tool.name in ("forget", "delete_memory"):
            sub.add_argument("--seen", dest="_seen", help="delete although the notes that the preview with this value named depend on it")
        if tool.name == "delete_memory":
            sub.add_argument("--yes", dest="_yes", action="store_true",
                             help="confirm a permanent delete in the original format")
    sub = command("list_page", "List memories page by page, newest first. Pass next_cursor to --cursor.")
    sub.add_argument("--limit", type=int, default=50, help="notes per page, 1 to 100")
    sub.add_argument("--cursor", default="")
    sub.add_argument("--project", default="")
    sub.add_argument("--tag", default="")
    sub.add_argument("--in_trash", action="store_true", help="list deleted notes")
    sub = command("activity", "Show the local log of writes, without note text, names or queries.")
    sub.add_argument("--since", default="", help="only rows from this date, for example 2026-01-31")
    sub.add_argument("--operation", default="", choices=["", *activity.OPERATIONS])
    sub.add_argument("--result", default="", choices=["", *activity.RESULTS])
    sub.add_argument("--redact", action="store_true", help="leave out the note IDs, for sharing")
    sub.add_argument("--keep_days", type=int, help=f"delete older rows. Rows are kept {activity.KEEP_DAYS} days")
    sub = command("recalled", "List the notes that recall returned most often on this computer.")
    sub.add_argument("--limit", type=int, default=10, help="1 to 100")
    sub.add_argument("--project", default="")
    switch = sub.add_mutually_exclusive_group()
    switch.add_argument("--off", action="store_true", help="stop counting and delete the counts")
    switch.add_argument("--on", action="store_true", help="count again")
    returned.options(sub)
    command("privacy_scan", "Look for likely secrets and identifiers in the data repository. Reads only.")
    for name, about in (("model_export", "Write the search model and its manifest to a folder."),
                        ("model_check", "Check a model bundle against the hashes of this version."),
                        ("model_import", "Check a model bundle and install it for the search.")):
        command(name, about).add_argument("folder")
    sub = command("compare_models", "Try another local model beside the active one on made-up sentences. Changes nothing.")
    sub.add_argument("first", help="a model folder, or `active`")
    sub.add_argument("second", help="a model folder, or `active`")
    sub.add_argument("--query", action="append", help="compare the search of your own notes for this query instead; repeat it. Nothing is written")
    sub = command("vote", "Record on this computer whether a search result was useful.")
    sub.add_argument("id")
    sub.add_argument("verdict", choices=feedback.VOTES)
    sub.add_argument("--query", required=True, help="the query that showed it. Only its fingerprint is kept")
    sub = command("votes", "Review the votes. Add --json to export them.")
    sub.add_argument("--reset", action="store_true", help="delete all votes")
    sub.add_argument("--yes", dest="_yes", action="store_true", help="confirm the delete")
    command("vote_preview", "Show how the votes would change the order for a query. Changes nothing.").add_argument(
        "query")
    sub = command("chats", "List and save threads of a ChatGPT or Claude export file. Writes only with --apply.")
    sub.add_argument("path", help="conversations.json or the export zip")
    sub.add_argument("--thread", default="", help="preview this thread")
    sub.add_argument("--omit", type=int, action="append", help="leave out this message number")
    sub.add_argument("--project", default="default")
    sub.add_argument("--apply", action="store_true", help="save the thread as one note")
    sub = command("mail", "Save chosen mail from exported .eml and .mbox files, one note for each thread. Writes only with --apply.")
    sub.add_argument("paths", nargs="+", help="files, or a folder that holds them")
    sub.add_argument("--from", dest="senders", action="append", metavar="SENDER", help="a part of the name or address; repeat it")
    sub.add_argument("--subject", dest="subjects", action="append", metavar="WORDS", help="words that the subject holds; repeat it")
    sub.add_argument("--label", dest="labels", action="append", help="a label of Gmail; repeat it")
    sub.add_argument("--since", default="", help="only messages from this date, for example 2026-01-31")
    sub.add_argument("--until", default="", help="only messages up to this date")
    sub.add_argument("--limit", type=int, default=20, help=f"threads at most, the newest first, 1 to {mail.MOST}")
    sub.add_argument("--project", default="default")
    sub.add_argument("--apply", action="store_true", help="save the shown threads")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub = command("mailbox", "Show chosen days of an IMAP mailbox as notes, and save them when you say yes. Only in a terminal, where it asks for the password.")
    sub.add_argument("host", help="the IMAP server, for example imap.example.org")
    sub.add_argument("user", help="the name to sign in with")
    sub.add_argument("--mailbox", dest="folder_name", default="INBOX", metavar="NAME", help="the folder to read; Gmail shows each label as one")
    sub.add_argument("--from", dest="senders", action="append", metavar="SENDER", help="a part of the name or address; repeat it")
    sub.add_argument("--subject", dest="subjects", action="append", metavar="WORDS", help="words that the subject holds; repeat it")
    sub.add_argument("--since", required=True, help="only messages from this date, for example 2026-01-31")
    sub.add_argument("--until", default="", help="only messages up to this date")
    sub.add_argument("--limit", type=int, default=mail.MOST, help=f"messages to read at most, the newest first, 1 to {mail.MOST}")
    sub.add_argument("--port", type=int, default=993)
    sub.add_argument("--project", default="default")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub = command("github_capture", "Preview a GitHub issue or pull request and save it. Writes only with --apply.")
    sub.add_argument("repo", help="OWNER/NAME")
    sub.add_argument("number", type=int)
    sub.add_argument("--fields", default=github_capture.DEFAULT_FIELDS,
                     help="comma-separated: title, body, comments (the first 100), labels, state")
    sub.add_argument("--comments", default="", metavar="RANGE",
                     help=f"copy these comments, such as 101-150 or 1-20,last:20, at most {github_capture.MOST}")
    sub.add_argument("--project", default="default")
    sub.add_argument("--apply", action="store_true", help="save the shown text")
    sub = command("save_page", "Preview the page that the bookmark copied, and save it. Writes only with --apply.")
    sub.add_argument("page", help="the copied text, or - to read it from standard input")
    sub.add_argument("--project", default="default")
    sub.add_argument("--apply", action="store_true", help="save the shown text")
    sub = command("phone_form", "Show the issue form for notes from a phone. Adds it to your data repository only with --apply.")
    sub.add_argument("--apply", action="store_true", help="write the shown file and create its label")
    command("phone_shortcut", "Show how to build iPhone shortcuts that open a new note on GitHub. Writes nothing.")
    sub = command("phone_import", "Save the notes that wait as issues in your data repository, and close those issues.")
    switch = sub.add_mutually_exclusive_group()
    switch.add_argument("--on", action="store_true", help="from now on, also import when the dashboard or an AI client starts")
    switch.add_argument("--off", action="store_true", help="stop that")
    sub.add_argument("--allow", action="append", metavar="LOGIN",
                     help="also import issues of this person; repeat it. Replaces the list, and an empty value clears it")
    sub.add_argument("--update", type=int, default=0, metavar="NUMBER",
                     help="show the newer text of an issue whose note was saved from an earlier version of it")
    sub.add_argument("--seen", default="", help="write the update that the preview with this value showed")
    sub = command("outbox", "List new notes that could not be sent and are kept on this computer. Send or discard one yourself in a terminal.")
    sub.add_argument("action", nargs="?", choices=("list", "send", "discard"), default="list")
    sub.add_argument("id", nargs="?", help="the pending ID from the list")
    sub = command("evidence", "Mark a note as checked against one revision of its source, or find what draws on a wrong one. Asks in a terminal before it writes.")
    sub.add_argument("action", choices=(*evidence.STATES, "wrong", "trace", *derived.DECISIONS, "conflicts", "apart"),
                     help="wrong: mark a revision of this note as wrong; trace: list what draws on it; confirm, correct, dismiss: decide on one of these; conflicts: list facts that cannot both hold; apart: keep both of a pair")
    sub.add_argument("id", nargs="?", default="")
    sub.add_argument("--source", default="", metavar="ID", help="the memory that the note is checked against or draws on")
    sub.add_argument("--revision", type=int, default=0, help="the revision of the source that you looked at, or the wrong one")
    sub.add_argument("--on", default="", help="the day of the review, by default today")
    sub.add_argument("--text", default="", help="the corrected text, for correct")
    sub.add_argument("--project", default="", help="only the facts of this project, for conflicts")
    sub = command("walkthrough", "Save a first memory and see that a second client reads it. Saves only with --apply.")
    sub.add_argument("--text", default="", help="the note to save first")
    sub.add_argument("--project", default="default")
    sub.add_argument("--apply", action="store_true", help="save the note")
    sub.add_argument("--finish", action="store_true", help="end it and remove the record of reads")
    sub.add_argument("--skip", action="store_true", help="the same, without finishing")
    sub = command("feed", "Tell a local tool which notes of its projects changed. Events hold no note text.")
    sub.add_argument("action", choices=("add", "read", "remove"))
    sub.add_argument("consumer", help="a name for the tool: a-z, 0-9 and hyphens")
    sub.add_argument("--project", action="append", default=[], help="a project the tool may see; repeat it (add)")
    sub.add_argument("--after", default="", help="the cursor of the last batch you handled (read)")
    sub = command("watch", "Watch tasks that others wait for, and list which work a change to one of them affects. Changes no task.")
    sub.add_argument("action", nargs="?", default="list", choices=("list", "add", "review", "remove"))
    sub.add_argument("item", nargs="?", default="", metavar="ID", help="the task, and for review ID:REVISION as the list shows it")
    sub = command("export", "Save every note, including trash, history and links, to one private file.")
    sub.add_argument("path")
    sub.add_argument("--overwrite", action="store_true", help="replace an existing file")
    sub = command("vault", "Write your current notes as Markdown files to a new or empty folder.")
    sub.add_argument("folder")
    sub = command("phone_copy", "Write the notes of chosen projects to one encrypted page that a phone can search offline, after a preview. Only in a terminal.")
    sub.add_argument("projects", nargs="+", metavar="PROJECT")
    sub.add_argument("--file", required=True, help="the page to write, such as notes.html. An earlier copy is replaced")
    sub.add_argument("--days", type=int, default=30, help="how long the page opens, 1 to 365 days")
    sub = command("model_rerank", "Turn a second model for the order of recall on or off, or show its state. Turning it on asks first, and only in a terminal.")
    sub.add_argument("action", nargs="?", choices=["on", "off"])
    sub = command("calendar", "Write the tasks with a due date to an iCalendar file.")
    sub.add_argument("path")
    sub.add_argument("--redact", action="store_true", help="write no titles or notes")
    sub = command("calendar_import", "Save events of a calendar file (.ics), or of a calendar with a private address, as notes. Writes only with --apply or after a yes.")
    sub.add_argument("path", nargs="?")
    sub.add_argument("--address", action="store_true", help="ask at this terminal for the private address of a calendar, in place of a file")
    sub.add_argument("--project", default="default")
    sub.add_argument("--days", type=int, default=60, help="how many coming days")
    sub.add_argument("--past", type=int, default=7, help="how many past days")
    sub.add_argument("--include-private", action="store_true", help="also events marked private or confidential")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    sub = command("check_cache", "Compare the local copy of your notes with GitHub.")
    which = sub.add_mutually_exclusive_group()
    which.add_argument("--device", action="store_true", help="only show which revision this computer last read, and whether GitHub has a newer one")
    which.add_argument("--clear", action="store_true", help="remove the local copy and that record")
    sub.add_argument("--repair", action="store_true", help="read missing and damaged files again")
    sub = command("disk", "Show the space this program uses on this computer.")
    sub.add_argument("--clear", action="store_true", help="show what can be cleared")
    sub.add_argument("--apply", action="store_true", help="clear it, together with --clear")
    sub.add_argument("--projects", action="store_true", help="show the bytes of each project in the data repository instead")
    sub.add_argument("--text", default="", help="with --projects: what saving this text would add. Saves nothing")
    sub.add_argument("--project", default="default", help="the project for --text")
    sub.add_argument("--warn", type=int, metavar="BYTES", help="with --projects: from now on, previews warn above this. 0 is never")
    sub.add_argument("--most", type=int, metavar="BYTES", help="with --projects: from now on, refuse what brings a project above this. 0 is no limit")
    sub = command("drill", "Restore an export file into a new folder to prove that the backup works.")
    sub.add_argument("backup", help="a file that export wrote")
    sub.add_argument("folder", help="a new or empty folder")
    sub.add_argument("--restic", metavar="SNAPSHOT", help="take the file from this restic snapshot, or from latest")
    sub = command("check_backup", "Say whether this version can restore an export file, without GitHub and without a change.")
    sub.add_argument("path", help="a file that export wrote")
    sub = command("check_notes", "Look for broken note files in your data repository. Changes nothing without --restore, which asks at this terminal.")
    sub.add_argument("--restore", default="", metavar="ID", help="show the last valid revision of this note, and bring it back after a yes")
    command("profile", "Show the repository and account in use, and the profiles on this computer.")
    sub = command("remote", "Allow a program on another computer, list what is allowed, or end it. See docs/remote.md.\n\n"
                  "approve CODE asks at this terminal. sessions lists them. revoke ID ends one, and revoke --all ends every one.")
    sub.add_argument("action", choices=["approve", "sessions", "revoke"])
    sub.add_argument("target", nargs="?", default="", metavar="CODE or ID")
    sub.add_argument("--all", action="store_true", dest="every", help="with revoke: end every session")
    sub = command("profile_add", "Create a profile with its own repository, account, local copy and settings.")
    sub.add_argument("name")
    sub.add_argument("repo", help="owner/repo")
    sub.add_argument("account", help="a GitHub account that gh is signed in to")
    sub.add_argument("--team", action="store_true", help="other people use this repository too, see docs/team.md")
    sub = command("branch", "Limit a note to one Git branch, or give it back to the whole project. Without --scope or --promote, "
                  "show the branch of the folder and the branch notes. Changing asks at this terminal.")
    sub.add_argument("folder", nargs="?", default=".")
    sub.add_argument("--scope", default="", metavar="ID", help="recall this note only on the current branch")
    sub.add_argument("--promote", default="", metavar="ID", help="recall it in the whole project again, for example after a merge")
    command("versions", "Show which notes fit the versions that the manifests of this folder declare. Reads package.json, pyproject.toml "
            "and their lock files, runs nothing and changes nothing.").add_argument("folder", nargs="?", default=".")
    sub = command("subscribe", "Share the standing instructions of one project with another. Without SOURCE, show the order in which "
                  "a project gets them. Changing asks at this terminal.")
    sub.add_argument("project")
    sub.add_argument("source", nargs="?", default="", help="the project whose instructions it gets too")
    sub.add_argument("--stop", action="store_true", help="end this subscription")
    sub = command("cleanup", "Say a cleanup in plain words and see which notes would change, for example \"tag unreviewed drafts older "
                  "than 30 days for review\". Without --apply or --save nothing is written. Both ask at this terminal.")
    sub.add_argument("sentence", nargs="?", default="")
    sub.add_argument("--rule", default="", metavar="NAME", help="run a saved rule")
    sub.add_argument("--save", default="", metavar="NAME", help="keep the sentence as a rule, after the preview")
    sub.add_argument("--apply", action="store_true", help="change the notes, after the preview")
    sub.add_argument("--disable", default="", metavar="NAME")
    sub.add_argument("--enable", default="", metavar="NAME")
    sub = command("team", "Show who can use the repository of each profile, or change it on GitHub. See docs/team.md.\n\n"
                  "add, role and remove need BRAIN_PROFILE and ask at this terminal.")
    sub.add_argument("action", nargs="?", default="list", choices=("list", "add", "role", "remove"))
    sub.add_argument("user", nargs="?", default="", help="a GitHub account")
    sub.add_argument("new_role", nargs="?", choices=team.ROLES, metavar="ROLE", help="read, write or admin, for role")
    sub.add_argument("--role", choices=team.ROLES, help="for add")
    sub.add_argument("--tasks-to", metavar="USER", help="with remove: who gets the open tasks")
    sub = command("share", "Copy one note to the repository of another profile, after a preview. Only in a terminal.")
    sub.add_argument("id")
    sub.add_argument("--to", required=True, metavar="PROFILE", help="the profile of the other repository")
    sub.add_argument("--project", default="", help="the project there; default if not given")
    sub.add_argument("--move", action="store_true", help="put your note into the trash once the copy was compared")
    sub = command("unshare", "Put the shared copy of a note into the trash of the other repository, after a preview. Only in a terminal.")
    sub.add_argument("id", help="the ID of your own note")
    sub.add_argument("--to", default="", metavar="PROFILE", help="needed only when the note is shared more than once")
    sub.add_argument("--changed-too", action="store_true", help="also when someone changed the copy there")
    sub = command("settle_held", "Release notes that review_held lists, or move them to the trash.")
    sub.add_argument("action", choices=["release", "reject"])
    sub.add_argument("items", nargs="+", metavar="ID:REVISION", help="as review_held shows them")
    sub = command("proposed_links", "Show links that the program proposes in a project, with a confidence, and accept some. Writes only with --apply.")
    sub.add_argument("project")
    sub.add_argument("--limit", type=int, default=10, help="how many to show, 1 to 50")
    sub.add_argument("--accept", action="append", default=[], metavar="ID:ID", help="a pair to link; repeat it")
    sub.add_argument("--apply", action="store_true", help="save the links of the accepted pairs")
    sub = command("purge", "Delete notes in the trash for good. Git history keeps their text. Writes only with --apply.")
    sub.add_argument("items", nargs="+", metavar="ID:REVISION", help="as list_page --in_trash shows them")
    sub.add_argument("--apply", action="store_true", help="delete the shown notes")
    sub = command("retention", "Show or set after how many days notes in the trash are deleted for good. Off until you set it.")
    sub.add_argument("days", nargs="?", type=int, help="1 or more, or 0 to turn it off")
    sub.add_argument("--apply", action="store_true", help="save it, and delete the notes that are older now")
    sub = command("settings", "Show the settings, change one, or set it back to its default. Only you can, not an AI client.")
    sub.add_argument("setting", nargs="?", help="the name, as the list shows it")
    sub.add_argument("value", nargs="?", help="the new value of a switch or a number")
    sub.add_argument("--add", action="append", default=[], metavar="ENTRY", help="add one entry to a list; repeat it")
    sub.add_argument("--remove", action="append", default=[], metavar="ENTRY", help="take one entry off a list; repeat it")
    sub.add_argument("--reset", action="store_true", help="set it back to its default")
    sub.add_argument("--apply", action="store_true", help="save a change that can delete or open something")
    sub.add_argument("--compare", action="append", metavar="QUERY", help="search your notes with the stored value and with VALUE; repeat it. Nothing is changed")
    sub = command("proposals", "Review large changes by AI clients as pull requests: turn this on or off, list and decide.")
    sub.add_argument("action", nargs="?", default="list", choices=("list", "on", "off", "merge", "close", "again", "pick", "impact"))
    sub.add_argument("number", nargs="?", type=int, help="the pull request, for merge, close, again, pick and impact")
    sub.add_argument("--query", action="append", help="a search to run before and after the proposal; repeat it (impact)")
    sub.add_argument("--ids", action="append", metavar="ID", help="a note to take from the proposal; repeat it (pick)")
    sub.add_argument("--apply", action="store_true", help="save the chosen notes (pick)")
    sub.add_argument("--commit", default="", metavar="SHA", help="the commit that you saw, as the list and the preview name it. Nothing newer is taken (needed for merge, again and pick --apply)")
    sub = command("sources", "Show or set which sources may capture or import into which project.")
    sub.add_argument("--allow", action="append", metavar="SOURCE:PROJECT", help="replaces the rules. * means every project")
    sub.add_argument("--apply", action="store_true", help="write the rules")
    sub = command("import", "Compare an export file with your notes. Writes only with --apply.")
    sub.add_argument("path")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    sub.add_argument("--leave-out", action="append", default=[], metavar="ID:TARGET",
                     help="import the tasks of a circle without this prerequisite, as circular_links names it. Repeat it for several. Without it these tasks are not written")
    sub = command("rollback", "Move the notes an import added to the trash. Writes only with --apply.")
    sub.add_argument("path", help="the imported file, or the record that an import of mail names")
    sub.add_argument("--apply", action="store_true", help="move the listed notes")
    sub = command("obsidian", "Import Markdown files from an Obsidian vault. Writes only with --apply.")
    sub.add_argument("vault")
    sub.add_argument("paths", nargs="*", help="files or folders inside the vault, all of it by default")
    sub.add_argument("--project", default="default")
    sub.add_argument("--map", action="append", dest="folders", metavar="FOLDER=PROJECT",
                     help="put the notes of this folder in another project")
    sub.add_argument("--exclude", action="append", help="skip matching names or vault paths, for example 'Private*'")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    sub = command("notion", "Import the pages of an export from Notion (Markdown & CSV). Writes only with --apply.")
    sub.add_argument("export", help="the ZIP file, or the folder it was unpacked to")
    sub.add_argument("paths", nargs="*", help="files or folders inside the export, all of it by default")
    sub.add_argument("--project", default="default")
    sub.add_argument("--map", action="append", dest="folders", metavar="FOLDER=PROJECT",
                     help="put the pages of this folder in another project")
    sub.add_argument("--exclude", action="append", help="skip matching names or paths, for example 'Private*'")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    sub = command("notion_pages", "Read chosen pages from Notion itself. Asks for a token and for a yes, so it works only at a terminal.")
    sub.add_argument("--page", action="append", dest="pages", metavar="ID", help="read this page without the list. Can be repeated")
    sub.add_argument("--with-children", action="store_true", help="also read the pages below the chosen ones")
    sub.add_argument("--project", default="default")
    sub.add_argument("--include-deleted", action="store_true", help="also save what you deleted for good before")
    sub = command("report", "Reports that change no note. compare: the notes of a project at two commits or times.\n"
                            "quality: what to review, and how that changed. topics: months by project and tag.\n"
                            "closeout: what is open before a project is archived. guide: an onboarding guide of one project in Markdown.\n"
                            "lessons: notes that several named projects each have. faq: a FAQ from notes tagged question.\n"
                            "compact: one short summary of notes that were not returned for a while.\n"
                            "changes: notes whose watched files changed. documents: sections that a confirmed note feeds.\n"
                            "fixes: recorded failures like a new report. preflight: recorded failures of the action that a task names.\n"
                            "reviews: review requests that came back in several pull requests.")
    sub.add_argument("kind", choices=["compare", "quality", "topics", "closeout", "guide", "lessons", "faq", "compact", "changes", "documents", "fixes", "preflight", "reviews"])
    sub.add_argument("--project", default="")
    sub.add_argument("--from", dest="first", default="", help="compare: a commit ID, a date or a time")
    sub.add_argument("--to", dest="second", default="", help="compare: the later one")
    sub.add_argument("--period", action="append", default=[], help="topics: 2026-01 or 2026-01..2026-03, once for each")
    sub.add_argument("--seen", dest="report_seen", default="", help="closeout: the value of an earlier report. Others: of the preview")
    sub.add_argument("--section", dest="sections", action="append", default=[], help="guide: setup, verification, decisions, open, instructions or notes, once for each")
    sub.add_argument("--out", default="", help="guide: a new file for the guide")
    sub.add_argument("--apply", action="store_true", help="guide, faq, compact: write what the preview showed")
    sub.add_argument("--among", action="append", default=[], help="lessons: a project to compare, at least two")
    sub.add_argument("--dismiss", default="", metavar="ID", help="lessons: the key of a suggestion to leave out from now on. preflight: do not warn about this record for --task again")
    sub.add_argument("--days", type=int, default=30, help="compact: how long a note was not returned, 30 unless you choose")
    sub.add_argument("--query", default="", help="fixes: the new report. preflight: the task that you plan")
    sub.add_argument("--note", default="", help="fixes: a saved note as the new report")
    sub.add_argument("--version", default="", help="fixes, preflight: the version that you use, such as 3.2")
    sub.add_argument("--leave-out", action="append", default=[], metavar="ID", help="preflight: a warning that you dismissed for this task")
    sub.add_argument("--repo", default="", help="reviews: OWNER/NAME")
    sub.add_argument("--pull", type=int, action="append", default=[], help="reviews: a pull request; repeat it")
    sub.add_argument("--on", action="store_true", help="fixes: name recorded fixes after a save. preflight: warn when a task of --project is taken")
    sub.add_argument("--off", action="store_true", help="fixes, preflight: stop that")
    sub.add_argument("--task", default="", help="preflight: the task of --dismiss")
    sub.add_argument("--discard", default="", metavar="URL", help="reviews: do not show the item of this thread again")
    sub.add_argument("--forget-discards", dest="forget", action="store_true", help="reviews: show the discarded items of --project again")
    sub = command("completions", "Print a completion script for a shell. Reads no notes.")
    sub.add_argument("shell", choices=completions.SHELLS)
    sub.add_argument("--name", default="brain", help="the alias or function that you start cli.py with")
    command("help_json", "Print every command with its arguments as versioned JSON. Reads no notes.")
    return parser


def proposed_links(project, limit, accept, apply):
    if accept:
        if not all(re.fullmatch("[0-9a-f]{32}:[0-9a-f]{32}", pair) for pair in accept):
            raise ValueError("Write each pair as ID:ID, the IDs of its two notes.")
        return links.accept([tuple(pair.split(":")) for pair in accept], apply)
    if apply:
        raise ValueError("Choose the pairs to link with --accept.")
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50.")
    snapshot = store.load()
    return dict(proposed=[dict(pair=f"{p['source']['id']}:{p['target']['id']}", confidence=p["confidence"], by=p["by"], source=p["source"], target=p["target"])
                          for p in links.found(snapshot, brain.known_project(snapshot, project), limit)])


def versions(items, where):
    """Read ID:REVISION."""
    pairs = [item.partition(":") for item in items]
    if not all(revision.isdecimal() for _, _, revision in pairs):
        raise ValueError(f"Write each note as ID:REVISION, as {where} shows them.")
    return [brain.Source(id=key, revision=int(revision)) for key, _, revision in pairs]


def list_page(limit, cursor, project, tag, in_trash):
    """Continue after the last note shown, so notes added or removed in between do not shift the pages."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    after = None
    if cursor:
        try:
            after = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")))
            if not (isinstance(after, list) and len(after) == 2 and all(isinstance(v, str) for v in after)):
                raise ValueError
        except ValueError:
            raise ValueError("Invalid cursor. Use next_cursor from the previous page.") from None

    def position(row):
        return [row["created_at"], row["id"]]

    rows = sorted((r for r in brain.listed(store.load(), project, tag, in_trash)
                   if not after or position(r) < after), key=position, reverse=True)
    following = None
    if len(rows) > limit:
        following = base64.urlsafe_b64encode(json.dumps(position(rows[limit - 1])).encode()).decode()
    return dict(results=rows[:limit], next_cursor=following)


def report_progress(done, total):
    print(f"Saved {done} of {total} notes.", file=sys.stderr, flush=True)


def call(name, arguments):
    try:
        result = asyncio.run(brain.server.call_tool(name, arguments, by_user=True))
    except ToolError as error:
        cause = error.__cause__
        # Only messages written for the user are shown. Other errors may quote a note or a credential.
        if isinstance(cause, store.Conflict) or cause and not isinstance(cause, (ValueError, RuntimeError, OSError)):
            raise cause from None
        raise ValueError(str(cause or error)) from None
    if isinstance(result, CallToolResult):
        return result.structuredContent
    # FastMCP returns a pair for tools with an output schema, and otherwise only the JSON text.
    if isinstance(result, tuple):
        return result[1].get("result", result[1])
    return json.loads(result[0].text)


def render(value, pad=""):
    if isinstance(value, dict):
        blocks = {k: isinstance(v, dict) or isinstance(v, list) and any(isinstance(i, dict) for i in v)
                  for k, v in value.items()}
        return "\n".join(f"{pad}{k}:\n{render(v, pad + '  ')}" if blocks[k]
                         else f"{pad}{k}: {render(v, pad + '  ').lstrip()}" for k, v in value.items())
    if isinstance(value, list):
        if any(isinstance(v, dict) for v in value):
            return "\n\n".join(render(v, pad) for v in value)
        return pad + (", ".join(render(v) for v in value) or "none")
    if isinstance(value, bool):
        return pad + ("yes" if value else "no")
    # Control characters in a note could otherwise change what the terminal shows.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(value))
    return pad + text.replace("\n", "\n" + pad)


def show_activity(since, operation, result, redact, keep_days):
    if since:
        brain.day(since, "since")
    path = store.activity_path()
    if keep_days is not None:
        if keep_days < 0:
            raise ValueError("keep_days cannot be negative.")
        activity.replace(path, activity.keep(path, keep_days) if keep_days else [])
    kept = activity.keep(path)
    if len(kept) != len(activity.read(path)):
        activity.replace(path, kept)
    rows = [r for r in kept if r["at"] >= since and operation in ("", r["operation"])
            and result in ("", r["result"])]
    return [{k: len(v) if redact and k == "ids" else v for k, v in r.items()} for r in rows]


def import_from_address(arguments):
    """Ask for the address once. What a yes writes is the calendar that the preview showed, not a later one."""
    data = calendar_import.download(calendar_import.ask_address())
    print("Reading your notes from GitHub...", file=sys.stderr, flush=True)
    # One date for both, because midnight can pass before the yes.
    arguments["today"] = brain.today()
    result = calendar_import.import_calendar(**arguments, data=data)
    if arguments["apply"] or not any(result[k] for k in ("new", "updated", "trashed")):
        return result
    # The report goes to the standard output once, so the preview and the question go beside it.
    print(render(result), end="\n\nType yes to write it: ", file=sys.stderr, flush=True)
    try:
        answer = input()
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        return dict(applied=False, summary="Nothing was changed.")
    return calendar_import.import_calendar(**dict(arguments, apply=True), data=data)


def delete_shown(name, arguments, seen):
    """Delete a note only after the user saw what depends on it. The tools of the AI client do not come here."""
    key = arguments.get("id", arguments.get("memory_id"))
    while True:
        preview, done = organize.deleting([key], seen, lambda: call(name, arguments))
        if not preview:
            return done
        seen = preview.pop("seen")
        del preview["applied"]
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            why = "other notes depend on this one" if preview["count"] else "this note changed since it was shown"
            raise ConfirmationRequired(f"Nothing was deleted, because {why}.\n{render(preview)}\n"
                                       f"Pass --seen {seen} to delete it anyway.")
        if not agreed(preview, "Delete it anyway?" if preview["count"] else "It changed since it was shown. Delete it?"):
            return dict(status="Nothing was deleted.")


def run(name, arguments, confirmed, seen=None):
    if name == "report":
        return reports.run(seen=arguments.pop("report_seen"), **arguments)
    if name == "activity":
        return show_activity(**{"keep_days": None, **arguments})
    if name == "recalled":
        path, off, on = store.recalls_path(), arguments.pop("off"), arguments.pop("on")
        chosen = {k: arguments.pop(k) for k in returned.OPTIONS if k in arguments}
        if any(v is not None for v in chosen.values()):
            if off or on:
                raise ValueError("Use --off and --on alone. --off also deletes the record of returned notes.")
            return returned.command(chosen, **arguments)
        # Without the lock, a recall that is writing could turn counting on again.
        if off or on:
            with store.locked(path):
                if off or activity.recalled(path) is None:
                    activity.save_recalled(path, None if off else {})
        return brain.most_recalled(**arguments)
    if name == "remote":
        import sign_in
        return sign_in.command(**arguments)
    if name == "privacy_scan":
        return privacy.scan()
    if name in ("model_export", "model_check", "model_import"):
        action = dict(model_export=bundle.export, model_check=bundle.check, model_import=bundle.install)[name]
        return action(**arguments)
    if name == "check_backup":
        return readers.check_backup(**arguments)
    if name == "check_notes":
        if arguments["restore"]:
            at_terminal("It asks before it writes.")
        return mend.check_notes(**arguments, agree=agreed)
    if name == "compare_models":
        queries = arguments.pop("query")
        return simulate.settings(queries, **arguments) if queries else compare.compare(**arguments)
    if name == "votes" and arguments["reset"] and not confirmed:
        raise ConfirmationRequired("This deletes all votes on this computer. Pass --yes to delete them.")
    if name in ("vote", "votes", "vote_preview"):
        return dict(vote=feedback.vote, votes=feedback.votes, vote_preview=feedback.preview)[name](**arguments)
    if name == "chats":
        return chats.chats(**arguments)
    if name == "mail":
        return mail.save_mail(**arguments)
    if name == "mailbox":
        return read_mailbox(**arguments)
    if name == "notion_pages":
        return notion_pages.notion_pages(**arguments, show=lambda report: print(render(report), file=sys.stderr, flush=True))
    if name == "branch":
        if arguments["scope"] or arguments["promote"]:
            at_terminal("It asks before it changes a note.")
        return scope.command(**arguments, agree=agreed)
    if name == "versions":
        return manifests.command(**arguments)
    if name == "subscribe":
        if arguments["source"]:
            at_terminal("It asks before it changes what a project gets.")
        return subscriptions.command(**arguments, agree=agreed)
    if name == "cleanup":
        if any(arguments[k] for k in ("save", "apply", "disable", "enable")):
            at_terminal("It asks before it writes.")
        return cleanup.command(**arguments, agree=agreed)
    if name == "team":
        if arguments["action"] != "list":
            at_terminal("It asks before it changes who has access.")
        return team.command(**arguments, agree=agreed)
    if name in ("share", "unshare"):
        return dict(share=share.share, unshare=share.unshare)[name](**arguments)
    if name == "model_rerank":
        if arguments["action"] == "on":
            at_terminal("It asks before it downloads the model.")
        return rerank.command(**arguments, agree=agreed)
    if name == "phone_copy":
        return phone_copy.phone_copy(**arguments)
    if name == "github_capture":
        return github_capture.capture(**arguments)
    if name == "save_page":
        return webpage.save_page(**arguments)
    if name == "phone_form":
        return phone.form(**arguments)
    if name == "phone_shortcut":
        return phone.shortcut()
    if name == "phone_import":
        return phone.command(**arguments)
    if name == "outbox":
        return outbox_command(**arguments)
    if name == "evidence":
        return evidence_command(**arguments)
    if name == "watch":
        return watch.watch(**arguments)
    if name == "walkthrough":
        return walkthrough.walkthrough(**arguments)
    if name == "feed":
        action, consumer = arguments["action"], arguments["consumer"]
        if action == "add":
            if not arguments["project"]:
                raise ValueError("Name at least one project with --project.")
            return feed.add(consumer, arguments["project"])
        return feed.read(consumer, arguments["after"]) if action == "read" else feed.remove(consumer)
    if name == "list_page":
        return list_page(**arguments)
    if name == "proposals":
        queries = arguments.pop("query")
        if arguments["action"] == "impact":
            return simulate.proposal(arguments["number"], queries or [])
        return proposals.command(**arguments)
    if name == "settings":
        return settings_command(**arguments)
    if name == "delete_memory" and not confirmed and store.load().format == 1:
        raise ConfirmationRequired("This repository uses the original format, which has no trash. "
                                   "Pass --yes to delete the memory.")
    if name in ("forget", "delete_memory"):
        return delete_shown(name, arguments, seen)
    if name not in ("settle_held", "proposed_links", "purge", "retention", "sources", "check_cache", "disk", "drill", "export", "vault", "calendar", "calendar_import", "import", "rollback", "obsidian", "notion"):
        return call(name, arguments)
    if name == "calendar_import":
        if arguments.pop("address"):
            if arguments["path"] is not None:
                raise ValueError("--address takes no value and no file. It asks for the address, which would otherwise stay in the history of your shell.")
            return import_from_address(arguments)
        if arguments["path"] is None:
            raise ValueError("Enter the calendar file, or --address.")
    watching = sys.stderr.isatty()
    if watching:
        print("Reading your notes from GitHub...", file=sys.stderr, flush=True)
    if name == "export":
        return portability.export_notes(**arguments)
    if name == "check_cache":
        shown, cleared = arguments.pop("device"), arguments.pop("clear")
        if (shown or cleared) and arguments["repair"]:
            raise ValueError("Use --repair alone.")
        return device.state() if shown else device.clear() if cleared else care.check_cache(**arguments)
    if name == "drill":
        snapshot = arguments.pop("restic")
        if snapshot:
            return care.restic_drill(snapshot, arguments["backup"], arguments["folder"])
        return care.restore_drill(**arguments)
    if name == "settle_held":
        return brain.settle_held(versions(arguments["items"], "review_held"), arguments["action"])
    if name == "proposed_links":
        return proposed_links(**arguments)
    if name == "purge":
        return trash.purge(versions(arguments["items"], "list_page --in_trash"), arguments["apply"])
    if name == "retention":
        return trash.retention(arguments["days"], arguments["apply"])
    if name == "sources":
        return sources.show(**arguments)
    if name == "disk":
        by_project = {k: arguments.pop(k) for k in ("text", "project", "warn", "most")}
        return storage.show(**by_project) if arguments.pop("projects") else care.disk_use(**arguments)
    if name == "vault":
        return vault.export_vault(**arguments)
    if name == "calendar":
        return tasks.export_calendar(**arguments)
    if name == "calendar_import":
        return calendar_import.import_calendar(**arguments)
    if name == "rollback":
        return portability.rollback_import(**arguments)
    run_import = dict(obsidian=obsidian.import_vault, notion=notion.import_export).get(name, storage.import_notes)
    result = run_import(**arguments, progress=report_progress if watching else None)
    if result.get("circular_links"):
        result["how_to_import_the_circle"] = "Run the same command with --leave-out ID:TARGET, with the id and the target of one link above that says can_leave_out."
    return result


def at_terminal(why):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError(f"Run this command yourself in a terminal. {why}")


def agreed(preview, question):
    print(render(preview))
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def read_mailbox(host, user, folder_name, port, **choice):
    # A person types the password and looks at the mail. No job and no AI client can do either for them.
    at_terminal("It asks for the password and before it saves.")
    since, until, limit = choice["since"], choice["until"], choice["limit"]
    mail.chooser(choice["senders"], choice["subjects"], None, since, until)
    imap_mail.window(since, until)
    with care.stoppable(), tempfile.TemporaryDirectory() as folder:
        try:
            counts = imap_mail.fetch(host, user, getpass.getpass("App password (not shown, not kept): "), folder_name, since, until, limit, folder, port)
            if not counts["fetched"]:
                return dict(server=counts, status="There is no message to show.")
            preview = mail.save_mail([folder], **choice)
            preview.update(server=counts, status="preview, nothing was written")
            if not any(n["status"] in ("new", "updated") for n in preview["notes"]):
                return preview
            return mail.save_mail([folder], **choice, apply=True) if agreed(preview, "Save these notes?") else dict(status="Nothing was saved.")
        finally:
            care.finish()


def evidence_command(action, id, source, revision, on, text, project):
    if action == "conflicts":
        return facts.conflicts(project)
    if not id:
        raise ValueError("Give the ID of the note.")
    if action == "trace":
        return derived.trace(id, revision)
    if not revision or bool(source) == (action == "wrong"):
        raise ValueError("Give --revision, and --source with every action but wrong.")
    at_terminal("It asks before it writes.")
    note, about = brain.get(id), brain.get(source or id, revision)
    question = dict(wrong=f"Mark revision {revision} of this note as wrong?", confirm="Confirm that this note holds the error too?", correct="Replace the text of this note?",
                    dismiss="Dismiss this note, because the error does not reach it?", apart="Keep both, and list this pair again only when one of them changes?").get(action, f"Mark this note as {action} against revision {revision} of that source?")
    if not agreed(dict(note=note, source=about, **(dict(new_text=text) if text else {})), question):
        return dict(status="Nothing was changed.")
    if action == "wrong":
        return derived.wrong(id, revision, note["revision"])
    if action == "apart":
        return facts.apart(id, source, revision, note["revision"])
    if action in derived.DECISIONS:
        return derived.settle(id, action, source, revision, note["revision"], text)
    return evidence.mark(id, action, source, revision, note["revision"], on)


def outbox_command(action, id):
    if action == "list":
        if id:
            raise ValueError("list takes no ID.")
        return outbox.waiting()
    if not id:
        raise ValueError("Give the pending ID from the list.")
    at_terminal("It asks before it sends or discards a note.")
    outbox.mine(id)
    if not agreed(next(r for r in outbox.waiting() if r["id"] == id), dict(send="Send this note to GitHub now?", discard="Discard this note? It is stored nowhere else.")[action]):
        return dict(status="Nothing was changed.")
    return dict(send=outbox.send, discard=outbox.discard)[action](id)


def settings_command(setting, value, reset, apply, add, remove, compare=None):
    if compare:
        if add or remove or reset or apply:
            raise ValueError("--compare takes only a setting, its value and queries.")
        return simulate.settings(compare, setting=setting, value=value)
    given = (value is not None) + reset + bool(add or remove)
    if not given:
        if apply:
            raise ValueError("Give a value, --add, --remove or --reset.")
        if setting is None:
            return preferences.listed() + preferences.ranking()
        if setting not in preferences.TABLE:
            raise ValueError(f"Unknown setting. Use: {', '.join(preferences.TABLE)}.")
        return preferences.shown(setting)
    if given > 1:
        raise ValueError("Give one of a value, --reset, or --add and --remove.")
    if value is not None and setting in preferences.TABLE and preferences.is_list(setting):
        raise ValueError(f"{setting} is a list. Change single entries with --add and --remove. Nothing was changed.")
    return preferences.change(setting, value, apply, reset, add=add, remove=remove)


def wait_for_download():
    download = brain._download["thread"]
    if download and download.is_alive():
        try:
            # The download thread ends with this process, so leaving now would restart it on every search.
            again = "Downloading the damaged search model again." if brain._download["damaged"] else (
                "Downloading the search model. This happens once.")
            print(f"{again} Press Ctrl+C to skip.", file=sys.stderr)
            # Another thread can receive the signal of Ctrl+C, and that does not end a join without a limit.
            while download.is_alive():
                download.join(0.2)
        except KeyboardInterrupt:
            # A normal exit still waits for the downloader's worker threads. Every note write has finished by now.
            for stream in (sys.stdout, sys.stderr):
                # A closed pipe must not replace the exit code.
                with contextlib.suppress(OSError, ValueError):
                    stream.flush()
            os._exit(130)
    if help_text := brain.model_help():
        print(help_text, file=sys.stderr)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    parser = build_parser(asyncio.run(brain.server.list_tools()))
    Parser.as_json = "--json" in argv
    arguments = vars(parser.parse_args(argv))
    name, as_json = arguments.pop("_command"), arguments.pop("_json", False)
    confirmed, seen = arguments.pop("_yes", False), arguments.pop("_seen", None)
    plain = feedback.PLAIN.set(arguments.pop("_plain", False))
    try:
        if name in ("profile", "profile_add"):
            found = profiles.show() if name == "profile" else profiles.add(**arguments)
            print(json.dumps(found, ensure_ascii=False) if as_json else render(found))
            return 0
        if name in ("completions", "help_json"):
            about = completions.describe(parser)
            print(json.dumps(about, ensure_ascii=False, indent=2) if name == "help_json"
                  else completions.script(arguments["shell"], arguments["name"], about["commands"]))
            return 0
        if list(arguments.values()).count("-") > 1:
            raise ValueError("Only one value can come from standard input.")
        if arguments.get("path") == "-" and name in ("export", "import", "rollback", "check_backup"):
            raise ValueError("Enter a file path. Standard input and output are not supported here.")
        arguments = {k: sys.stdin.read().removesuffix("\n") if v == "-" else v for k, v in arguments.items()}
        result = run(name, arguments, confirmed, seen)
        print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else render(result))
        wait_for_download()
    except ConfirmationRequired as error:
        print_error("confirmation_required", str(error), as_json)
        return 2
    except (ValueError, RuntimeError, OSError) as error:
        # A stopped import wraps the conflict that stopped it.
        if isinstance(error, store.Conflict) or isinstance(error.__cause__, store.Conflict):
            print_error("conflict", str(error), as_json)
            return 4
        print_error("failed", str(error), as_json)
        # A search that found nothing without the model still has its download running.
        wait_for_download()
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        # The message of an unforeseen error could quote a note or a credential.
        print_error("unexpected", f"Unexpected error ({type(error).__name__}).", as_json)
        return 1
    finally:
        feedback.PLAIN.reset(plain)
    if name == "phone_import" and result.get("stopped") or name == "proposals" and result.get("merged") is False:
        return 1
    return 3 if name in ("export", "check_backup", "check_notes", "disk", "drill", "import", "obsidian", "notion", "notion_pages", "mail", "mailbox", "phone_import", "calendar_import", "proposed_links") and (
        result.get("refused") or result.get("problems") or name == "check_backup" and result["result"] != "can be restored" or result.get("deleted_before") or result.get("dependency_cycles") or result.get("some_unavailable") or name == "notion_pages" and result.get("missing")
        or name in ("mail", "mailbox") and any(n["status"] == "deleted before" for n in result.get("notes", []))) else 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
