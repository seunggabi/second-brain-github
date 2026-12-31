# Search

`recall`, hybrid `search_memories` and the dashboard rank notes in the same way.

1. Notes with the words as typed come first. Notes that match without Korean particles or spacing follow.
2. Inside each group, two rankings are combined with reciprocal rank fusion: similarity of meaning, and the share of Korean letter pairs and words that a note holds. Shared letters count only from about a third of the query, because a few can match by accident.
3. A note with no word match, a similarity below 0.2 and less than about a third of the query is weak. Hybrid `search_memories` and the dashboard put weak notes last. `recall` leaves them out, so it can return fewer than `topK` results, or none.
4. A query with more than 64 different letter pairs and words, such as a pasted page, is ranked by word matches and meaning only, and its snippet is the first line of the note.
5. `"quoted words"` must appear together on one line to count as a word match.

Each `recall` result has a `snippet` and a `reason`. A note is one result. Scope, status and `as_of` filters apply before ranking. Keyword mode and semantic mode rank as before.

## Benchmark

```sh
python benchmarks/search.py              # quality
python benchmarks/search.py --speed      # warm p95 and memory on 5,000 notes
python benchmarks/search.py OTHER_CHECKOUT
```

It uses fixed synthetic notes and queries, and needs the search model in the cache. Half of the queries of each kind are for tuning and the other half are reported beside them.

| Top 5, tune half / other half | Before | Hybrid | `recall` |
| --- | --- | --- | --- |
| Recall | 0.931 / 0.897 | 0.966 / 0.897 | 0.966 / 0.897 |
| MRR | 0.856 / 0.853 | 0.891 / 0.871 | 0.891 / 0.871 |
| Results that do not answer the query | 136 / 137 | 135 / 137 | 73 / 83 |
| Results for queries without an answer | 20 / 20 | 20 / 20 | 11 / 11 |

The queries include English questions about Korean notes, which only the similarity of meaning can answer. They score the same before and after.

The limits in steps 2 and 3 were chosen with both halves in view, so the second half is not an untouched check. Freshness boosts lowered the scores and ranking long notes by paragraph changed nothing, so neither is used. Link boosts were not tried.
