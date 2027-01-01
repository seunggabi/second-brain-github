# Questions that were never used for tuning

The plan for issue #311. It was committed before the questions, and the questions before any search ran on them. The history of this folder shows the order. After the first run nothing here changes: no question, no note, no rule.

## What is compared

This project at the commit that is written into the result, and upstream ([Second Brain Cloudflare](https://github.com/rahilp/second-brain-cloudflare)) at its release 4.2.8, `310f260`. Both search the same notes with the same questions. Upstream runs as in [docs/benchmark.md](../../docs/benchmark.md): its own search and scoring code and the open BGE weights, on this computer, not on Cloudflare. No setting of either side is changed for the run or between the two.

## Groups

| Group | Files | Closed half | Open half |
| --- | --- | --- | --- |
| Korean note, Korean question in other words | `ko01` to `ko10` | 125 | 125 |
| English note, English question in other words | `en01` to `en10` | 125 | 125 |
| Question and note in different languages, half in each direction | `cross01` to `cross06` | 60 | 60 |

- **Split.** Files with an odd number are closed, files with an even number are open. This rule was set before the first question was written. A file holds whole topics, so no topic is in both halves.
- **Each half has its own notes.** A question is asked among all notes of its half, in all languages together. So work on the open half never needs a closed file.
- **The closed half** is scored once for each version of `src/`. The script refuses a second run. Nobody reads single closed questions to improve the search. Work on #163 and #164 uses the open half only.

## What is measured

- **Main measure: recall in the first 5.** Each question has one right note, so a question counts 1 or 0. Recall in the first 10 is printed too, without a test. It decides nothing.
- **Test.** The exact two-sided sign test over the questions that only one side finds, for each group alone. A side is called better only with p < 0.05. Otherwise the result is "no clear difference", which is not proof that both are equal.
- **Ties.** A question that both find or both miss says nothing about which is better. It is left out of the test, and the number of ties is printed.
- **Three groups are three tests.** If both searches were equally good, the chance that at least one group names a side would be up to 14%. The p of each group is printed. There is no fourth test over all groups together.
- **The result is published as it is,** also when it is worse for this project. A failed run, for example an error in upstream's code, gives no result and is named.

## How many questions

The smallest difference that should be noticed, with a chance of 80%:

- 0.15 in one language: 15 more of 100 questions found. Less would hardly be felt in daily use.
- 0.25 across languages. The probe set showed a much larger one (0.250 and 1.000).

The sign test uses only the questions on which the two differ, so their share matters too. On LongMemEval it was 10 of 50, 20%. On the probe set it was 3 of 12 in Korean, 1 of 12 in English and 6 of 8 across languages. The plan takes 30% in one language, to be careful, and 40% across languages.

With `n` questions, a share `s` that differs and a difference `g`, the number `d` of questions that differ follows the binomial distribution (n, s). Of these, the better side wins each with the chance `(s + g) / 2s`: for 0.15 and 30% that is 0.75. For each `d` the test passes when the other side wins at most `k`, the largest number with `2 * P(X <= k) < 0.05` for X from the binomial distribution (d, 0.5). The chance to notice the difference is the sum over all `d`. `python benchmarks/untuned.py size` computes the smallest `n` from which it stays at 80% or more:

| Difference | Questions that differ | Questions needed |
| --- | --- | --- |
| 0.10 | 20% | 168 |
| 0.10 | 30% | 249 |
| 0.15 | 20% | 72 |
| **0.15** | **30%** | **112** |
| 0.25 | 30% | 38 |
| **0.25** | **40%** | **52** |

The closed half has 125, 125 and 60. With 125 questions a difference of 0.15 is noticed with a chance of 85%, one of 0.10 only with 65% even if just 20% differ. If more questions differ than assumed, the chance is lower: 73% for 0.15 when 40% differ. Across languages, when 75% differ as on the probe set, 60 questions notice 0.35 with 88%, but 0.25 only with 57%. No questions are added then.

## How the questions were made

- **A language model wrote all notes and questions** (Claude), in one sitting, without running a search on them. It had read the scripts of this folder, parts of the older question files and the results page, so it knew roughly how both searches work. No person wrote or checked them.
- What that may mean: the sentences are cleaner and more alike than notes of real people. The other words are those that a language model thinks of first, and search models learned from similar text, so both sides may score higher than in daily use. The numbers compare two searches on this set. They do not say how often a search finds a real note.
- The subjects and the style were chosen on the side of this project. Upstream's authors had no part in it.
- All of it is made up. No person, company or place of business in it is real.
- The notes come in topics of about six that are close to each other. Every note is a wrong answer for the other questions of its topic. In each topic at least one more note has no question of its own, but uses words of a question without answering it. These notes are made to hold many such words, so they sound odd, and they are harder for a search that leans on equal words. Across languages they are in the language of the question.
- Questions of one topic are related, so they are not fully independent. The test takes them as independent, which makes p a little too small.

## What a script checks

`python benchmarks/untuned.py check` runs no search. It looks for:

- A word that a question shares with its note. English words are compared without their endings and by their first five letters. In Korean no two letters in a row may be the same, and no word of one letter. Another form of a short Korean verb is not seen. Words and endings that carry no subject are left out; the lists are in the script. Across languages the same check finds shared numbers and Latin letters.
- A note or question that is there twice, or nearly: half of all groups of three letters the same. The same for every line of `other_words.txt`, `other_words_2.txt`, `probe.txt`, `sentences.txt` and `standing.txt`.
- A question in the wrong language, and a topic without a note that only looks right.

Each question stands on the line of its note, so it has exactly one right note. **A script cannot see whether a second note answers it too.** The writer looked for that by reading, also between the languages: some English notes said the same as a Korean one of the same half and were replaced before any search. Nobody else has read them.

The script also cannot see words that one language took from the other, such as 모터 and motor. Such pairs exist across languages and are left in, because people write like that.

## The run

`python benchmarks/untuned.py run COPY` needs a clean checkout of this project and a copy of upstream's checkout, prepared as in [docs/benchmark.md](../../docs/benchmark.md), with its model weights. It writes `benchmarks/untuned.json` with the time, the computer, its load, both commits, the SHA-256 of the closed files and the rank of every question. A later version of this project is scored alone and compared with the kept scores of upstream.

## Format

`[topic]`, then one line for each note: `note|question`, or only the note. IDs are the file name and the number of the line among the notes.
