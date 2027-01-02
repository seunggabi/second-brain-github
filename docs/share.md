# Share one note with others

`share` copies one of your notes to another private repository, such as one that your team uses. Your own repository stays yours: nobody gets access to it, and nothing else of it goes along.

[Make a profile for the other repository](cli.md#profiles-for-several-accounts) first. That repository must use the current format.

```sh
.venv/bin/python src/cli.py share ID --to team --project office
.venv/bin/python src/cli.py unshare ID
```

Only a person at a terminal can run `share` and `unshare`. No AI client, job or web page has them.

## What goes and what stays

Before anything is sent you see the whole text, the repository, who can read it as far as GitHub says, the account that saves it, the project there, the tags and the date. Only `y` sends it. Exactly the shown text is sent. If your note changed while you read, nothing is.

- **Goes:** the text, its date, and its ordinary tags if you agree. The project is `default` unless you name one. Words of someone else stay marked as such.
- **Stays:** the history and earlier versions, links, the ID, source, due date and task state, the name of your project and repository, and which program wrote the note. The preview warns when the text itself names your project or repository, or holds an email address or a phone number. It does not stop you.
- **Is refused:** a note that is a draft, outdated, in the trash or waiting for a review, a digest, a note of an excluded project, a text with a secret or with the ID of another note of yours, and a repository that is not private.

In the other repository it is a new note and passes the same checks as every other. A text that reads like orders to an AI waits there for a review.

The other repository does not hold the ID of your note or the name of your repository. Your note gets a mark that says where and when it was shared. Everyone who can read your repository can see it, so a [team profile](team.md) cannot use `share`, only `unshare`. `get` on the command line shows it, and an AI client does not see it. Only `share` and `unshare` write it: no AI client, proposal, import or backup can add, change or remove it.

## When something fails

Run the same command again. It finds a copy that has arrived, completes the rest and makes no second copy. If the account has lost its right to the other repository, your note is unchanged, and the same command goes on once the right is back.

`--move` puts your note into the trash after the copy was read back from GitHub and compared. It stays when the copy waits for a review or when the two texts differ. Your trash keeps the whole note, also what did not go along, until you empty it.

## Take it back

`unshare ID`, with the ID of your own note, shows the copy and puts it into the trash there. If someone changed it, nothing happens without `--changed-too`. A mark that does not fit your note and that repository is refused, so a file changed by someone else cannot point `unshare` at another note. Afterwards you can share the note again, as a new copy.

**This does not make the text secret again.** It stays in the Git history of the other repository, in its trash until someone empties it, in clones and backups, and with everyone who has read it. Everyone who can read that repository can read its history. You can only remove the copy while your account can write there. Do not share what must never stay with others, and [change a password](erase-history.md) that got out.

## Limits

- One note at a time. A later change of your note does not reach the copy, and a change there does not reach you. To send a new text, run `unshare` and then `share`.
- One note can be shared 50 times.
- A repository is known by its number on GitHub. After a new name or owner, correct the profile and go on as before. When a profile leads to another repository, a copy in the earlier one stays until `unshare --to` names a profile that leads there.
- GitHub shows the account that saved the copy, and the time.
- The list of readers can be missing, because GitHub shows it only to some accounts. Owners can add others later.
- `~/.second-brain-github/shares.json` lists the copies, without their text, so that `unshare` also works after your own note is gone for good.
