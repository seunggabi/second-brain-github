# Erase text from the Git history

Deleting a note for good leaves its text in the Git history of your notes repository. This guide gets it out by hand. There is no command for it in this program.

**Read this first:**

- **A password, token or key: change it at its provider now.** Removing the text does not undo a leak. Once the secret no longer works, [GitHub advises](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) against a rewrite. This guide is for what you cannot change, such as personal data.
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

You need Git, and [git-filter-repo](https://github.com/newren/git-filter-repo) 2.47 or newer. The commands are for a shell on macOS or Linux. Replace `OWNER/REPO` with your notes repository, and `main` if your branch has another name. Git must be able to sign in to GitHub with the account that owns the repository.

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
mkdir ~/erase && cd ~/erase
git clone --mirror https://github.com/OWNER/REPO.git before.git
git clone https://github.com/OWNER/REPO.git notes
cd notes
```

`before.git` is the backup with the whole old history. It holds the text, so delete it when all is done. Until then this brings everything back as it was, without what was saved since:

```sh
git -C ~/erase/before.git push --force https://github.com/OWNER/REPO.git main
```

### 3. Find the text

```sh
git log --all --oneline --name-only -S'some words of the note'
```

This lists the commits that added or removed these words, and the files. Repeat it for the title, names, numbers and other parts that must go. Search for a part of one line without quotation marks or backslashes, because the files store those and line breaks in another form. Capitals count.

Write two files in `~/erase`:

- **`notes.txt`** has the files of the notes you deleted, one for each line. They are emptied in every commit. This command writes them for one search:

  ```sh
  git log --all --diff-filter=D --name-only --format= -S'some words of the note' | sort -u >> ../notes.txt
  ```

  Run it again for other words: it adds to the list, and a file may be there twice. Read the list. A note that you want to keep must not be in it. This must print nothing:

  ```sh
  git ls-files | grep -F -x -f ../notes.txt
  ```

- **`words.txt`** has the words to replace everywhere else, one phrase for each line. Each becomes `***REMOVED***`. Use long phrases, no single short word or number.

### 4. Rewrite and check

```sh
git filter-repo --sensitive-data-removal --file-info-callback 'return (filename, mode, value.insert_file_with_contents(b"{}\n") if filename in open("../notes.txt", "rb").read().split() else blob_id)'
git filter-repo --sensitive-data-removal --replace-text ../words.txt
```

Leave out the first command if you have no `notes.txt`. Ignore the `git push --force --mirror origin` that git-filter-repo names at the end.

Now look at the result. Nothing has changed on GitHub yet.

```sh
git grep -n -F '***REMOVED***'
git cat-file --batch-all-objects --batch | grep -a -c -F -f ../words.txt
```

- The first command shows each changed line in your current notes. Only text may have changed, never an `"id"` or a name in front of a colon. A [standing instruction](decisions.md#standing-instructions) in this list is switched off by the change, because you approved other words. Resume it afterwards.
- The second one counts the lines with your words in all commits, and must print `0`. An empty line in `words.txt` counts everything, so remove it.

If something is wrong, move the folder `notes` to the trash, clone it again and go back to step 3. Do not repeat the rewrite in a folder into which you fetched again: git-filter-repo then stopped halfway in our test.

### 5. Send it to GitHub

```sh
OLD=$(awk '$3 == "refs/heads/main" {print $1}' .git/filter-repo/ref-map)
git push --force-with-lease=main:$OLD origin main
```

**`rejected (stale info)`** means that something was saved since your download. Do not force it. Move the folder `notes` to the trash, clone it again and repeat from step 3 with the same two files.

Then check what GitHub gives to a new clone. The first command must list no branch of a proposal, and the last one must print `0`. It checks the branches only. Old [pull requests](#what-stays-anyway) can still hold the text.

```sh
git ls-remote --heads origin
git clone --bare https://github.com/OWNER/REPO.git ../after.git
git -C ../after.git cat-file --batch-all-objects --batch | grep -a -c -F -f ../words.txt
```

### 6. Every computer

1. In the folder of this program, read your notes once, then clear the vectors of the search by meaning, which are made from the text:

   ```sh
   .venv/bin/python src/cli.py list_recent
   .venv/bin/python src/cli.py disk --clear --apply
   ```

   The first command replaces the local copy of the notes, which still held the text.
2. Look for the text in the folders of the program:

   ```sh
   grep -r -l -F 'some words of the note' ~/.cache/second-brain-github ~/.second-brain-github
   ```

   The undo file of an Obsidian import can still hold it. Delete that file. Search with English letters or digits: some of these files store other letters in another form.
3. **If you cloned the repository yourself, delete that clone and clone again.** A `git pull` with a merge and then `git push` put the whole old history back on GitHub in our test.
4. Delete old exports, or make new ones. Importing an old export brings the note back.

At the end delete `~/erase`.

## What stays anyway

- **GitHub still serves the old commits** to everybody who can read the repository and knows their ID. If you ever had a pull request, such as a proposal, no ID is needed: `git clone --mirror` still gets the old history that it was made from, also after it was closed. You cannot change that yourself. Only GitHub Support removes them, and [only for sensitive data that you cannot make harmless](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository#fully-removing-the-data-from-github) in another way. They ask for the "First Changed Commit", which is in `.git/filter-repo/first-changed-commits`, and the number of pull requests: `grep -c '^refs/pull/.*/head$' .git/filter-repo/changed-refs`. Do this before you delete `~/erase`. Do not put the text into the request.
- **Issues and descriptions of pull requests.** [Reminders as issues](reminders.md#while-the-computer-is-off) also quote notes. [Delete the issue](https://docs.github.com/en/issues/tracking-your-work-with-issues/administering-issues/deleting-an-issue). Edit the description, then [delete the earlier version from its edit history](https://docs.github.com/en/communities/moderating-comments-and-conversations/tracking-changes-in-a-comment). Mails that GitHub sent stay.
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
| A captured session that goes on | It waits for your decision. With the file removed from the history it was saved again at once. |
| Search by words | It no longer finds the removed text. Search by meaning was not tried. |
| An old export | It offers the deleted note as new, as it does without a rewrite. |
| A standing instruction with a replaced word | It is switched off, without a message, until you resume it with `set_standing_instruction ID resume`. |
| Commit IDs | All change from the first affected commit on. |
