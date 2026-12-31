// Scores questions with upstream's own evaluation code and prints the rank of every note as JSON.
// benchmarks/compare_upstream.py copies this file to test/eval of an upstream checkout.
// arguments: INPUT.json OUTPUT.json
import { readFileSync, writeFileSync } from "node:fs";
import { makeReplayAi, ReplayStore } from "./ai-replay";
import { replayPaths } from "./corpora";
import { makeLocalAi } from "./local-ai";
import { EMBEDDING_MODEL, loadLongMemEvalData, questionCorpus, scoreQuestions, type RawQuestion, type RawSession } from "./longmemeval";
import { prepare } from "./prepare";
import { getVariant } from "./variants";

const [inputPath, outputPath] = process.argv.slice(2);
const live = makeLocalAi();

async function score(name: string, sessions: Map<string, RawSession>, questions: RawQuestion[]) {
  const paths = replayPaths(EMBEDDING_MODEL, `compare-${name}`);
  // Every model answer is recorded first and then replayed, as upstream does it, so a slow computer times nothing out.
  for (const [i, q] of questions.entries()) {
    await prepare({ spec: questionCorpus(q, sessions), variant: getVariant("baseline"), backend: "sqlite", model: EMBEDDING_MODEL,
      store: new ReplayStore(paths.read, paths.write), live, maxNeurons: 1e9, concurrency: 1, log: () => {} });
    console.log(`${name}: recorded ${i + 1} of ${questions.length}`);
  }
  // Asked again, because the path of a file that did not exist yet is left out.
  const replay = makeReplayAi({ store: new ReplayStore(replayPaths(EMBEDDING_MODEL, `compare-${name}`).read), mode: "replay" });
  const results = await scoreQuestions({ questions, sessions, replay, embeddingModel: EMBEDDING_MODEL, backend: "sqlite" });
  return results.map((r, i) => ({ id: r.queryId, kind: (questions[i] as any).kind ?? questions[i].category, ranked: r.rankedIds, recall5: r.metrics.recall5,
    recall10: r.metrics.recall10, rerank: r.rerankRoute ?? null, ...(r.error && { error: r.error }) }));
}

const input = JSON.parse(readFileSync(inputPath, "utf8"));
const out: Record<string, unknown> = {
  probe: await score("probe", new Map(input.sessions.map((s: RawSession) => [s.id, s])), input.questions),
};
if (input.longmemeval.length) {
  const { sessions, questions } = loadLongMemEvalData();
  out.longmemeval = await score("longmemeval", sessions, questions.filter(q => input.longmemeval.includes(q.id)));
}
writeFileSync(outputPath, JSON.stringify(out));
