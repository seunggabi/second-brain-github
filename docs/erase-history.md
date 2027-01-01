# Erase text from the Git history

Deleting a note for good leaves its text in the Git history of your notes repository. This guide gets it out by hand. There is no command for it in this program.

**Read this first:**

- **A password, token or key: change it at its provider now.** Removing the text does not undo a leak. Once the secret no longer works, you [generally do not need](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) a rewrite. This guide is for what you cannot change, such as personal data.
- **Notes can be lost without a message.** GitHub's guide ends with `git push --force --mirror`. A note that another computer saves between your download and that push is gone, and the program does not tell you. The push [below](#5-send-it-to-github) is refused in that case.
- **Do not remove the file of a note from the history** (`--invert-paths`), as most guides do. The program then no longer knows that you deleted the note. The next import from Obsidian offers it as new, and a captured session that goes on is saved again without a question. The steps below empty the file and keep its name.
- **Waiting captures bring the text back.** A session that waits on any computer is sent at the next start, also after the rewrite.
- **Short words destroy notes.** Replacing `text` made every note unreadable in our test, and replacing four digits changed the ID of one.

## What "Delete permanently" does

It removes the notes from the current files, and `undo` cannot bring them back. It does not change:

- earlier commits, which hold every version of the note
- **other notes** that quote the text. A note also keeps its own earlier versions in its file, so the text stays there after you edit the quote away
- files in `backup/` from a [conversion of the format](cli.md#convert-the-original-format-and-go-back)
- pull requests and issues. A [proposal](cli.md#review-large-changes-as-pull-requests) quotes notes in its description, and a [note from a phone](cli.md#notes-from-a-phone) stays as a closed issue
- exports, backups, the folder you imported from, and the transcripts of your AI clients

The commit messages of this program hold no note text, and the name of a note file is only an ID.

## The steps

The commands are for a shell on macOS or Linux. You need Git, Python 3 and [git-filter-repo](https://github.com/newren/git-filter-repo) 2.47 or newer: `brew install git-filter-repo` or `uv tool install git-filter-repo`. `gh auth setup-git` lets Git sign in with the active account of the GitHub CLI, which must be able to write to your notes repository. Replace `OWNER/REPO` with that repository, and `main` if your branch has another name.

### 1. Get everything in, then stop

On **every** computer:

1. Start your AI client once with a connection, so that waiting sessions are sent. Decide in the dashboard about the sessions that wait for review, and discard those with the text.
2. Look for files that still wait. This must list nothing:

   ```sh
   find ~/.second-brain-github -name '*.unsent' -o -name '*.review' -o -name '*.saving'
   ```

3. Close the dashboard and all AI clients, and turn off scheduled jobs.

On GitHub, merge or close all open proposals and delete their branches. A branch that stays keeps the old history.

Then move the note to the trash and [delete it for good](cli.md#empty-the-trash).

### 2. Make a backup

```sh
mkdir ~/erase && cd ~/erase &&
git clone --mirror https://github.com/OWNER/REPO.git before.git &&
git clone https://github.com/OWNER/REPO.git notes && cd notes
```

If `~/erase` is there from an earlier time, move it to the trash first.

`before.git` is the backup with the whole old history. It holds the text, so delete it when all is done. Until then this brings everything back as it was, without what was saved since:

```sh
git -C ~/erase/before.git push --force https://github.com/OWNER/REPO.git main
```

### 3. Find the text

Run this line alone, then type some words of the note and press Enter. So they do not get into the history of your shell, and may hold a `'`.

```sh
read -r W
```

```sh
git log --all --oneline --name-only -S"$W"
```

This lists the commits that added or removed these words, and the files. Repeat both for the title, names, numbers and other parts that must go. Capitals count.

Now make two files in `~/erase`:

- **`notes.txt`** has the files of the notes you deleted. They are emptied in every commit. This adds those with the words that you typed last, so run it for each of your searches:

  ```sh
  git log --all --diff-filter=D --name-only --format= -S"$W" | sort -u >> ../notes.txt
  ```

  Read the list. A file may be there twice. A note that you want to keep must not be in it. This must print nothing:

  ```sh
  git ls-files | grep -F -x -f ../notes.txt
  ```

- **`words.txt`** you write with an editor. It has what to replace everywhere else, and the words of the deleted notes too, one phrase for each line. Each becomes `***REMOVED***`. Use parts of **one line** of the note, **without quotation marks or backslashes**, because the files store those in another form. Use long phrases, no single short word or number.

Check that each phrase is found:

```sh
git cat-file --batch-all-objects --batch > ../all.txt
while IFS= read -r w || [ -n "$w" ]; do echo "$(LC_ALL=C grep -a -c -F -e "$w" ../all.txt)  $w"; done < ../words.txt
```

**Each line must start with a number above 0.** With 0 the files hold these words in another form, and they would stay. Correct `words.txt` and check again.

This makes `both.txt`, which also has the second form of Korean and accented letters. It looks the same, and comes for example from file names on a Mac:

```sh
python3 -c 'import unicodedata as u; t = [w for w in open("../words.txt", encoding="utf-8").read().split("\n") if w.strip()]; open("../both.txt", "w", encoding="utf-8").write("\n".join(t + [u.normalize(f, w) for w in t for f in ("NFC", "NFD")]) + "\n")'
```

### 4. Rewrite and check

```sh
git filter-repo --sensitive-data-removal --file-info-callback 'return (filename, mode, value.insert_file_with_contents(b"{}\n") if filename in open("../notes.txt", "rb").read().split() else blob_id)' &&
git filter-repo --sensitive-data-removal --replace-text ../both.txt --replace-message ../both.txt
```

Ignore the `git push --force --mirror origin` that git-filter-repo names at the end.

**Start again** if a command stops with an error, such as `Aborting: Refusing to destructively overwrite`, or a check fails. Do not add `--force`. Move the folders `notes` and `after.git` in `~/erase` to the trash, get a new copy and go on from step 3. Your text files can stay.

```sh
cd ~/erase && git clone https://github.com/OWNER/REPO.git notes && cd notes
```

Now look at the result. Nothing has changed on GitHub yet.

```sh
git grep -n -F '***REMOVED***'
git cat-file --batch-all-objects --batch | LC_ALL=C grep -a -c -F -f ../both.txt
```

- The first command shows each changed line in your current notes. Only text may have changed, never an `"id"` or a name in front of a colon. A [standing instruction](decisions.md#standing-instructions) in this list is switched off by the change, because you approved other words. Resume it afterwards.
- The second one counts the lines with your words in all commits, and must print `0`. Keep `LC_ALL=C`: without it the `grep` of macOS can print `0` for Korean words that are still there.

### 5. Send it to GitHub

```sh
OLD=$(awk '$3 == "refs/heads/main" {print $1}' .git/filter-repo/ref-map)
git push --force-with-lease=main:$OLD origin main
```

**`rejected (stale info)`** means that something was saved since your download. Do not force it, [start again](#4-rewrite-and-check).

Then check what GitHub gives to a new clone. The first command must list no branch of a proposal, and the last one must print `0`. It checks the branches only. Old [pull requests](#what-stays-anyway) can still hold the text.

```sh
git ls-remote --heads origin
git clone --bare https://github.com/OWNER/REPO.git ../after.git
git -C ../after.git cat-file --batch-all-objects --batch | LC_ALL=C grep -a -c -F -f ../both.txt
```

### 6. Every computer

1. In the folder of this program, read your notes once, then clear the vectors of the search by meaning, which are made from the text:

   ```sh
   .venv/bin/python src/cli.py list_recent
   .venv/bin/python src/cli.py disk --clear --apply
   ```

   The first command replaces the local copy of the notes, which still held the text.
2. Look for the text in the folders of the program, again with `read -r W` first. Some files there write Korean and accented letters as `\u` and a number, so this looks for both:

   ```sh
   LC_ALL=C grep -r -l -F -e "$W" -e "$(python3 -c 'import json, sys; print(json.dumps(sys.argv[1])[1:-1])' "$W")" ~/.cache/second-brain-github ~/.second-brain-github
   ```

   Delete an undo file of an Obsidian import (in a folder `obsidian`) that it names. Without it, that import can no longer be rolled back.
3. **If you cloned the repository yourself, delete that clone and clone again.** A `git pull` with a merge and then `git push` put the whole old history back on GitHub in our test.
4. Delete old exports, or make new ones. Importing an old export brings the note back.

At the end delete `~/erase`. All of it holds the text, also `all.txt`.

## What stays anyway

- **GitHub still serves the old commits** to everybody who can read the repository and knows their ID. If you ever had a pull request, such as a proposal, no ID is needed: `git clone --mirror` still gets the old history that it was made from, also after it was closed. You cannot change that yourself. Only GitHub Support removes them, and [only for sensitive data that you cannot make harmless](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository#fully-removing-the-data-from-github) in another way. They ask for the "First Changed Commit", which is in `.git/filter-repo/first-changed-commits`, and the number of pull requests: `grep -c '^refs/pull/.*/head$' .git/filter-repo/changed-refs`. Do this before you delete `~/erase`. Do not put the text into the request.
- **Issues and descriptions of pull requests.** [Delete the issue](https://docs.github.com/en/issues/tracking-your-work-with-issues/administering-issues/deleting-an-issue). You can edit a description, but its earlier version may stay in its edit history. GitHub describes how to [delete such a version](https://docs.github.com/en/communities/moderating-comments-and-conversations/tracking-changes-in-a-comment) for comments only. Mails that GitHub sent stay.
- **Clones and forks** of other people, **backups** of your computers, exports, and what an AI service received.

Nobody can promise that the text is gone everywhere.

## What the program does after the rewrite

We tried this on made-up notes with two computers and a local Git repository in place of GitHub. Real pull requests, GitHub Support, Windows and a repository in the original format were not tried.

| Part | What we saw |
| --- | --- |
| Another computer | It reads the new history at the next request, without a message, and replaces its copy. The program has no clone, so it does not bring the old history back. |
| A note saved between download and push | Lost with `--mirror`, without a message. Refused with the command above. |
| `undo` and `history` of other notes | They work, because each note holds its own earlier versions. Replaced words show as `***REMOVED***`, also after an `undo`. |
| Import from Obsidian | The deleted note stays away: `deleted_before`. With the file removed from the history it was offered as new. Notion, mail and calendar files use the same check. They were not tried. |
| A captured session that goes on | On a computer with a record of it, only the new messages are saved, as `Later messages`. On another one it waits for your decision. With the file removed from the history it was saved there again at once. |
| Search by words | It no longer finds the removed text. Search by meaning was not tried. |
| A standing instruction with a replaced word | It is switched off, without a message, until you resume it with `set_standing_instruction ID resume`. |
