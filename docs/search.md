# Search

`recall`, hybrid `search_memories` and the dashboard rank notes in the same way.

1. Notes with the words as typed come first. Notes that match without Korean particles or spacing follow.
2. Inside each group, two rankings are combined with reciprocal rank fusion: similarity of meaning, and the share of Korean letter pairs and words that a note holds.
3. A note without a word match is left out when its similarity is below 0.2 and it holds less than about a third of the query.
4. `"quoted words"` must appear together on one line to count as a word match.

Each `recall` result has a `snippet` and a `reason`. A note is one result. Scope, status and `as_of` filters apply before ranking. Keyword mode and semantic mode rank as before.

## Benchmark

```sh
python benchmarks/search.py              # quality
python benchmarks/search.py --speed      # warm p95 and memory on 5,000 notes
python benchmarks/search.py OTHER_CHECKOUT
```

It uses fixed synthetic notes and queries, and needs the search model in the cache. Half of the queries of each kind are for tuning and the other half are reported beside them.

| Hybrid, top 5 | Before | After |
| --- | --- | --- |
| Recall, tune half / other half | 0.920 / 0.960 | 0.960 / 0.960 |
| MRR | 0.880 / 0.940 | 0.920 / 0.960 |
| Results that do not answer the query | 120 / 119 | 60 / 67 |
| Results for queries without an answer | 20 / 20 | 11 / 11 |

The limits in step 3 were chosen with both halves in view, so the second half is not an untouched check. Freshness boosts lowered the scores and ranking long notes by paragraph changed nothing, so neither is used. Link boosts were not tried.
