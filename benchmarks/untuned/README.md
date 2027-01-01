# Questions that were never used for tuning

The plan for issue #311. It was committed before the questions, and the questions before any search ran on them. The history of this folder shows the order. After the first run nothing here changes: no question, no note, no rule.

## What is compared

This project at the commit that is written into the result, and upstream ([Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare)) at its release 4.2.8, `310f260`. Both search the same notes with the same questions. Upstream runs as in [docs/benchmark.md](../../docs/benchmark.md): its own search and scoring code and the open BGE weights, on this computer, not on Cloudflare. No setting of either side is changed for the run or between the two.

## Groups

| Group | Files | Closed half | Open half |
| --- | --- | --- | --- |
| Korean note, Korean question in other words | `ko01` to `ko11` | 150 | 125 |
| English note, English question in other words | `en01` to `en11` | 150 | 125 |
| Question and note in different languages, half in each direction | `cross01` to `cross07` | 80 | 60 |

- **Split.** Files with an odd number are closed, files with an even number are open. This rule was set before the first question was written. A file holds whole topics, so no topic is in both halves.
- **Each half has its own notes.** A question is asked among all notes of its half, in all languages together. So work on the open half never needs a closed file.
- **The closed half** is scored once for each version of `src/`. The script refuses a second run of one version, every run once the closed questions differ from those of a kept result, and every run without the result file when another commit in the same clone has one. It cannot see a result that was never committed, so the result is committed right after the run. Nobody reads single closed questions to improve the search. Work on #163 and #164 uses the open half only.

## What is measured

- **Main measure: recall in the first 5.** Each question has one right note, so a question counts 1 or 0. Recall in the first 10 is printed too, without a test. It decides nothing.
- **Test.** The exact two-sided sign test over the questions that only one side finds, for each group. A side is called better only with p < 0.05 after the correction below. Otherwise the result is "no clear difference", which is not proof that both are equal.
- **Ties.** A question that both find or both miss says nothing about which is better. It is left out of the test, and the number of ties is printed.
- **Three groups are three tests, so p is corrected (Holm).** The smallest p is multiplied by 3, the next by 2, the largest by 1, and none may be below the one before. So the chance that any group names a side although both searches are equally good stays below 5%. Both values are printed. There is no fourth test over all groups together.
- **That holds only if the questions are independent of each other.** They are not fully: see "How the questions were made". So the real chance can be higher than 5%.
- **Only the first run is the confirming result.** The correction covers the three groups of one run, not several runs. Scores of later versions are for orientation, and the script names no side for them.
- **The result is published as it is,** also when it is worse for this project. 
- **A run that dies** for a technical reason before any score was seen may be repeated, with the same questions and the same versions. The reason is written beside the result. The script prints and saves scores only at the end, when both sides have answered every question. Once a score was seen, there is no second run.

## How many questions

The smallest difference that should be noticed, with a chance of 80%:

- 0.15 in one language: 15 more of 100 questions found. Less would hardly be felt in daily use.
- 0.25 across languages. The probe set showed a much larger one (0.250 and 1.000).

The sign test uses only the questions on which the two differ, so their share matters too. On LongMemEval it was 10 of 50, 20%. On the probe set it was 3 of 12 in Korean, 1 of 12 in English and 6 of 8 across languages. The plan takes 30% in one language, to be careful, and 40% across languages.

With `n` questions, a share `s` that differs and a difference `g`, the number `d` of questions that differ follows the binomial distribution (n, s). Of these, the better side wins each with the chance `(s + g) / 2s`: for 0.15 and 30% that is 0.75. For each `d` the test passes when the other side wins at most `k`, the largest number with `2 * P(X <= k) < 0.05 / 3` for X from the binomial distribution (d, 0.5). 0.05 / 3 is what the correction asks of the smallest p, so this is the careful case. The chance to notice the difference is the sum over all `d`. `python benchmarks/untuned.py size` computes the smallest `n` from which it stays at 80% or more:

| Difference | Questions that differ | Questions needed |
| --- | --- | --- |
| 0.10 | 20% | 215 |
| 0.15 | 20% | 93 |
| **0.15** | **30%** | **143** |
| 0.25 | 30% | 48 |
| **0.25** | **40%** | **68** |

The closed half has 150, 150 and 80. With 150 questions a difference of 0.15 is noticed with a chance of 83%, one of 0.10 only with 59% even if just 20% differ. If more questions differ than assumed, the chance is lower: 67% for 0.15 when 40% differ. Across languages, when 75% differ as on the probe set, 80 questions notice 0.35 with 89%, but 0.25 only with 54%. No questions are added after the run.

Without the correction 125, 125 and 60 closed questions were enough, and so many were written first. The files `ko11`, `en11` and `cross07` were added when the correction was decided, before any run.

## How the questions were made

- **A language model wrote all notes and questions** (Claude), without running a search on them. It had read the scripts of this folder, parts of the older question files and the results page, so it knew roughly how both searches work. No person wrote them.
- What that may mean: the sentences are cleaner and more alike than notes of real people. The other words are those that a language model thinks of first, and search models learned from similar text, so both sides may score higher than in daily use. The numbers compare two searches on this set. They do not say how often a search finds a real note.
- The subjects and the style were chosen on the side of this project. Upstream's authors had no part in it.
- All of it is made up. No person, company or place of business in it is real.
- The notes come in topics of about six that are close to each other. Every note is a wrong answer for the other questions of its topic. In each topic at least one more note has no question of its own, but uses words of a question without answering it. Across languages it is in the language of the question. The right note shares no word with its question that the script can see, but this one does, so the set is harder for a search that leans on equal words than for one that leans on meaning. This will stand beside the result too.
- These notes were written twice. The first form put words of several questions into one odd sentence, which no person would save and which harms only a search that leans on equal words. All were replaced by natural sentences before any run.
- Questions of one topic are related, so they are not fully independent. The test takes them as independent, which makes p a little too small.

## What a script checks

`python benchmarks/untuned.py check` runs no search. It looks for:

- A word that a question shares with its note. English words are compared without their endings and by their first five letters. In Korean no two letters in a row may be the same, and no word of one letter. Another form of a short Korean verb is not seen. Words and endings that carry no subject are left out; the lists are in the script. Across languages the same check finds shared numbers and Latin letters.
- A note or question that is there twice, or nearly: half of all groups of three letters the same. The same for every sentence of `other_words.txt`, `other_words_2.txt`, `probe.txt`, `sentences.txt` and `standing.txt`.
- A sentence that shares three or more word stems with one of those files, if that is 60% or more of the shorter one. Numbers up to 99 count as the same in digits and in Korean words. What is less alike, or the same in another language, was looked for by reading the notes of the three search sets.
- A question in the wrong language, and a topic without a note that only looks right.

Each question stands on the line of its note, so it has exactly one right note. **A script cannot see whether a second note answers it too.** The writer looked for that by reading, also between the languages: some English notes said the same as a Korean one of the same half and were replaced before any search. A second reader, also a language model, who did not write them, read all 690 questions before any run. 36 were repaired, and eight more that were close to an older set got another subject or other words.

The script also cannot see words that one language took from the other, such as 모터 and motor. Such pairs exist across languages and are left in, because people write like that.

## The run

`python benchmarks/untuned.py run COPY` needs a clean checkout of this project and a copy of upstream's checkout, prepared as in [docs/benchmark.md](../../docs/benchmark.md), with its model weights. With another `HOME`, `HF_HUB_CACHE` must name the folder that holds the search model of this project. It writes `benchmarks/untuned.json` with the time, the computer, its load, both commits, the SHA-256 of the closed files and the rank of every question. A later version of this project is scored alone and compared with the kept scores of upstream.

LongMemEval with all 500 questions is not run on upstream. 50 questions took 39 minutes, so all would take this computer about 6.5 hours. That is a calculation, not a measurement.

## Format

`[topic]`, then one line for each note: `note|question`, or only the note. IDs are the file name and the number of the line among the notes.
