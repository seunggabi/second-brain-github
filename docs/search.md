# Search

`recall`, hybrid `search_memories` and the dashboard rank notes in the same way.

1. Notes with the words as typed come first. Notes that match without Korean particles or spacing follow.
2. Inside each group, two rankings are combined with reciprocal rank fusion: similarity of meaning, and the share of Korean letter pairs and words that a note holds. Shared letters count only from about a third of the query, because a few can match by accident.
3. A note with no word match, a similarity below 0.2 and less than about a third of the query is weak. Both limits are [settings](cli.md#settings). Hybrid `search_memories` and the dashboard put weak notes last. `recall` leaves them out, so it can return fewer than `topK` results, or none.
4. A query with more than 64 different letter pairs and words, such as a pasted page, is ranked by word matches and meaning only, and its snippet is the first line of the note.
5. `"quoted words"` must appear together on one line to count as a word match. This also holds while hybrid search and `recall` match words only because the model is not ready.
6. When the whole query is the ID of a note, or at least its first 8 characters, that note comes first in every mode. If several of the notes searched begin that way, none is moved. Filters apply before, so an ID finds only what other words could find.

The model reads only about the first 512 tokens of a text. So a note of more than 1,000 characters is compared by meaning in parts, split at the end of a line or a word, and counts as its closest part. When only the meaning matched, the `snippet` of a `recall` result is the closest passage of that part, and the first 30 results in the dashboard quote it too. The closest of many parts can be close by chance, so such a note counts as weak below a similarity of 0.3 instead of 0.2. Word search always reads the whole note.

| LongMemEval "s", all 500 questions | Whole notes | Parts |
| --- | --- | --- |
| Recall in the first 5 | 0.833 | 0.859 |
| Recall in the first 10 | 0.885 | 0.890 |

Its notes are long conversations. In 4 of the 10 groups of 50 questions the parts scored lower in the first 5 or in the first 10, so the gain is an average. Notes of up to 1,000 characters keep their score as before. In hybrid search their order can still change when long notes are among the results, because places in the ranking by meaning count.

One line inside a long note can still be missed by meaning: a part has one vector for all that it says, so a line about something else hardly counts. Short notes with one subject are found best.

The vectors of all notes and parts are kept in a private file next to the local copy, so a new process computes only new and changed text. The first search among 10,000 notes of 20 words then takes 0.1 s instead of 1.9 s, and 0.2 s instead of 6.5 s with 80 words, without the 1.6 s to load the model. Measured on 2026-12-31 on an Apple M1 Max with a load of 6 to 8. An update of the model or of the text preparation makes them again. A run that is stopped goes on where it was. The file never goes to GitHub, and vectors of deleted or changed text leave it with the next read.

In the dashboard, **Explain the order of search results** shows the values that placed each result: word match, similarity of meaning, and shared letters and words. It names no other note and no place in a list, because a place would tell how many other notes there are.

Each `recall` result has a `snippet` and a `reason`. When the words are only in the tags, the reason says so and the snippet is empty. Among notes that match equally well, `recall` puts a reviewed note before a draft, then your own words before text by someone else and before what a session capture wrote, and then the last change first. This order also settles equal values inside one of the two rankings, so a note can move a few places without a change of the scores measured below. The reason names the first three: "unreviewed draft", "written by someone else", "captured from a session". A note is one result. Scope, status and `as_of` filters apply before ranking. Apart from IDs, keyword mode and semantic mode rank as before.

Words for past days in a question put the notes of these days first in `recall`: `yesterday`, `today`, `last` or `this` with `week` or `month`, `last 3 days`, `past week`, also after "from" as in "notes from yesterday", and in Korean `어제`, `오늘`, `지난주`, `이번 주`, `지난달`, `이번 달`, `최근 3일`, `최근 일주일`. Words in quotes, single ones too, and names such as USA Today are no days. These are notes that were made, last changed or due then, and `dates` in the answer names the words and the days. The first day counts and the last one, `before`, does not. A week starts on Monday, and `last week` in English also covers the days of this week up to today, because it can mean the last seven days.

- Other notes that match the whole question fill the places that are left. Each has `outside_dates`, also when it is only linked to a result.
- The two best matches of the search without days always have a place, if need be the last ones. With `topK` below 4 it is only the best one. So a note about the "last week report" is found in any week.
- A repeating event counts with its first and its next date, not with the ones between.
- A date that the question writes out works the same way: `June 5`, `5 June`, `the 5th of June`, `June 5, 2026`, `June 2026`, `6월 5일`, `2026년 6월`. `around June 5`, `6월 5일쯤` and `6월 5일 전후` also take three days before and after. A note that holds the date as the question writes it belongs to these days too.
- Without a year it is the last such day. `coming` in `dates` is the next one, and only what is due then counts for it.
- A month without a day or a year means nothing special, because "may", "march on" and `3월의 라이온` are no dates. The same goes for `the 5 June bugs`, numbers such as `6.5` or `6/5`, a range such as `June 5-7`, two dates in one question, `2024 June 5`, and a number of things such as `call Jun 5 times`. `June 5 notes` is read, and so are tasks, meetings, events, plans, decisions, changes and memories. For other things in the plural write `on June 5`.
- Beside words such as `last week`, a written date means nothing special: "the June 5 trip that we planned last week" is about last week.
- Some names are still read as dates: "the March 15th issue", "June 5 blend", "May 2026 bring luck" at the start of a question. The two best matches keep their places then too, but others can fall out of a short list.
- `after`, `before` or `as_of` in the call come first. Then the words mean nothing special.
- Words in quotes and words that mean another period, such as `since last week`, `before June 5`, `except June 5`, `6월 5일 전에`, `6월 5일 말고` or `지난주부터`, mean nothing special either.
- `search_memories` and the dashboard do not read days from a question.

A project that does not exist is an error that names the known ones, in `recall` and in the other tools that read one project. `search_memories` still returns an empty list. A project with only notes in the trash or held for review counts as one that does not exist, except where a tool lists or counts those notes.

`kind` limits `recall` and `list_recent` to one kind of note, and the dashboard has the same filter: `task` for notes on the task board, `decision` for recorded decisions, `note` for all others. `event` finds what happens on its date, and such a note is a task or another note as well. `fact` finds lasting facts, which are notes as well: those with `volatility: durable`, and those without a volatility whose words nearly always mean one, such as "birthday is", "allergic to" or `생일은`. `recall` and `list_recent` mark the second sort with `kind_is_a_guess`. A task, a decision or an event is never one. The kind is read from the note itself, so notes of any age have one. These are close to the kinds of upstream, `episodic` and `semantic`, but there a language model chooses them.

## Benchmark

These questions go to the ranking, which `recall` shares with the other searches. What `recall` adds, such as dates, kinds and warnings, is covered by tests with made-up notes. Of the 500 LongMemEval questions one writes out a day, and its result is the same with and without that.

```sh
python benchmarks/search.py              # quality
python benchmarks/search.py --speed      # warm p95 and memory on 5,000 notes
python benchmarks/search.py OTHER_CHECKOUT
python benchmarks/languages.py OTHER_CHECKOUT   # by language, with OTHER_CHECKOUT as the base
```

A pull request that changes the ranking runs `languages.py` in CI and puts its report in the run summary. It asks the Korean, English and cross-language questions of `probe.txt` to both versions. The run fails when the Recall@5 of one of the three groups falls at all, also if the total stays the same. It is marked incomplete when a side cannot run the same model.

It uses fixed synthetic notes and queries, and needs the search model in the cache. [Search compared with upstream](benchmark.md) uses other questions. The ranking of whole notes was not tuned on them, but the size of a part and its limit of 0.3 were chosen with some of its long conversations. Half of the queries of each kind are for tuning and the other half are reported beside them.

| Top 5, tune half / other half | Before | Hybrid | `recall` |
| --- | --- | --- | --- |
| Recall | 0.935 / 0.903 | 0.968 / 0.903 | 0.968 / 0.903 |
| MRR | 0.866 / 0.863 | 0.898 / 0.879 | 0.898 / 0.879 |
| Results that do not answer the query | 144 / 145 | 143 / 145 | 78 / 91 |
| Results for queries without an answer | 20 / 20 | 20 / 20 | 11 / 11 |

Speed on 5,000 notes, measured once on an Apple M1 Max that was also doing other work, so take it as a rough size.

| | Commit d9a94bf | This version |
| --- | --- | --- |
| Keyword, warm p95 | 12.1 ms | 7.4 ms |
| Hybrid, warm p95 | 32.2 ms | 29.6 ms |
| Hybrid, peak allocation per search | 7.4 MB | 7.4 MB |

The queries include English questions about Korean notes, which only the similarity of meaning can answer. They score the same before and after.

The limits in steps 2 and 3 were chosen with both halves in view, so the second half is not an untouched check.

Search uses no freshness, link or reranking boost, and origin and age decide only between equal matches in `recall`. More weight for age did not help. This was measured on 2027-01-01 with LongMemEval, where the choice was made on the 50 questions of the sample:

| Order | 50 questions, first 5 / first 10 | Other 450, first 5 / first 10 |
| --- | --- | --- |
| As it is | 0.907 / 0.960 | 0.853 / 0.882 |
| Age as a third ranking, a tenth of the weight | 0.917 / 0.960 | 0.855 / 0.883 |
| Age as a third ranking, half of the weight | 0.897 / 0.933 | 0.848 / 0.882 |
| Age as a third ranking, full weight | 0.862 / 0.927 | 0.808 / 0.881 |
| Older notes lose up to 40% of their score | 0.887 / 0.960 | 0.836 / 0.883 |

The small gain in the second row comes from few questions, so it is no reason to change the order. All notes of these questions have the same origin, so a weight for the origin cannot be measured there. Link and reranking boosts were not measured, so there is no evidence that they help. An old note, such as one with an old ticket number, ranks by its words and meaning only. Newer notes come first only when notes match equally well. An identifier also matches inside a longer one, so `v2.1` finds `v2.10` too.

## Tried and not taken

When a question says it in other words than the note, or in another language, the right note is often missed. On the open half of [the new questions](../benchmarks/untuned/README.md), 196 of 197 missed notes are not among the 5 closest by meaning, so other weights or limits cannot help (`benchmarks/why_missed.py`). These changes were tried on that half on 2027-01-01. The best setting of each idea was chosen on the same questions, so its number is rather too good.

| Recall in the first 5 | Korean (125) | English (125) | Across languages (60) |
| --- | --- | --- | --- |
| As it is | 0.256 | 0.560 | 0.183 |
| Without the direction that separates Korean from Latin words, from the vocabulary of the model | 0.240 | 0.544 | 0.233 |
| Rare words count more, by their order in the vocabulary of the model | 0.248 | 0.568 | 0.133 |
| More stop words left out | 0.216 | 0.536 | 0.183 |
| Text as written, without our preparation | 0.256 | 0.512 | 0.217 |
| Each word compared with each word of the note, half of the weight | 0.288 | 0.568 | 0.233 |
| Another model, `blink-multilingual-64M`, weak below 0.14 | 0.152 | 0.568 | 0.567 |

- **Word by word:** 17 questions found more and 9 lost in all three groups (sign test p = 0.169), after about 35 tried settings. That can be chance.
- **The other model** is half the download (268 MB instead of 531 MB) and much better across languages: 24 found more, 1 lost. But it finds fewer Korean notes, 12 more and 25 lost (p = 0.047), and fewer standing instructions by meaning, 7 instead of 11 of 33. In all three groups it is 52 to 41 (p = 0.30). Its limit for weak notes was chosen with `benchmarks/search.py`, not on these questions. Revision `6107aafa513a61d25f7604a2f392f1c0caeca0c9`, MIT.

## Searching a second time

If nothing fits, search again in other words, or in the other language of your notes. `recall` tells an AI client to do the same, and you can also ask for it: "search in English too". If your notes and questions are often in different languages, put a few words of the other language into the note or its tags, and search with such a word: a note that holds every word of the search comes first.

What that can bring, scored once on 120 questions of the open half with `benchmarks/second_search.py`. The report and the rule for keeping the sentence were committed before the second questions were written:

| Right note found | First search, first 5 | Second search, first 5 | In one of the two | First search, first 10 | Either against those 10: more / lost |
| --- | --- | --- | --- | --- | --- |
| Korean, other words (30) | 0.133 | 0.733 | 0.767 | 0.200 | 17 / 0 |
| English, other words (30) | 0.567 | 0.833 | 0.867 | 0.700 | 5 / 0 |
| Across languages (60) | 0.183 | 0.833 | 0.833 | 0.217 | 37 / 0 |

Two searches find more than reading ten results of one: p < 0.0001 for the other language and for other words, corrected for two tests. For English alone it is 0.0625.

- **Expect less with your own notes.** The questions of this set were written to avoid the words of the note, so a second wording often brings the usual word back. That makes "in other words" look better than it is. Across languages this weighs less, because a translation needs no such luck.
- It is the best case: every question got a second search, also those that the first one had answered. No real AI client was tested, so nobody knows how often one follows the sentence.
- A language model wrote the second questions. It saw only the first questions, not the notes.

## Filters

`find_memories` and the search box of the dashboard read filters in the query. The dashboard shows each part so that you can change or remove it. The other search tools treat the same text as plain words. Like `recall`, `find_memories` also searches the projects that `hooks.json` excludes: that list only stops the automatic recall and capture of the session hooks.

```sh
.venv/bin/python src/cli.py find_memories 'deploy "release notes" project:"my app" tag:ops -draft after:2026-01'
```

| Part | Meaning |
|---|---|
| `"release notes"` | These words together, in this order. Write `\"` for a quotation mark inside. |
| `-draft`, `-"old plan"`, `-tag:old` | Leave out notes with this word, phrase or filter value. |
| `project:home` | The exact project name. |
| `tag:ops` | A tag, in any case. |
| `source:obsidian/` | Text that the source holds. |
| `status:draft` | `active`, `canonical`, `draft` or `deprecated`. Without it, deprecated notes are left out. |
| `after:2026-01`, `before:2026-02` | Created on or after the first day, and before the second one. |
| `\tag:x`, `\-x` | The text itself, not a filter. Quotes do the same. |

Several tags must all match. Several projects, sources or statuses are alternatives. A filter without a value, an unknown status, a wrong date or an open quotation mark is an error. On the command line, put `--` before a query that starts with `-`.

The result has `filters`: how each part was read, with `text` to edit it and join the query again.

`recall` and `list_recent` take the same dates as arguments. A note belongs to the day it was saved, `after` includes its day and `before` does not. In the trash, too, this is the day a note was made, not the day it was deleted:

```sh
.venv/bin/python src/cli.py recall rent --after 2026-06-01 --before 2026-07-01
```

## Project dictionaries

A note with the tag `search-dictionary` holds other words for the searches of its project, one word per line:

```text
PR = pull request, merge request
k8s = kubernetes
```

```sh
.venv/bin/python src/cli.py remember 'k8s = kubernetes' --project dev --tags search-dictionary
.venv/bin/python src/cli.py find_memories k8s
.venv/bin/python src/cli.py find_memories k8s --no-expand
```

- Only `find_memories` uses it. `k8s` then also finds notes of `dev` with `kubernetes`. `expansions` lists each word with the meanings that were added.
- A dictionary counts only for the notes of its own project, so `PR` can mean something else in another one.
- It works in one direction and one step. Meanings are not looked up again.
- Quoted words are never expanded, and `--no-expand` turns it off for one search. Notes with the words as typed come first.
- Edit, undo or delete it like any other note.

## Spelling suggestions

When no note matches the words, `find_memories` returns `suggestions` with a similar word from the notes and the query to try. It never searches for that by itself.

Quoted text and words with digits, such as `ABC-1234`, get no suggestion. In the test set of `tests/test_organize.py`, plain word search finds none of 22 misspelled words. The suggestion is right for 18 of them, wrong for none, and none of 23 other IDs and real words gets one. Short Korean words with a wrong letter are among the 4 without a suggestion. Other notes will give other numbers. Korean spacing needs no suggestion, because word search already ignores it.
