// Makes the calls of test_behaviour.py on the upstream project and prints every reply as JSON.
// test_behaviour.py copies this file into an upstream checkout, because it imports upstream's own offline harness.
// arguments: CALLS.json OUTPUT.json (no-model | canned)
import { readFileSync, writeFileSync } from "node:fs";
import { ChatSession, setUpBrain } from "./chat-walkthroughs/common";

const [callsPath, outputPath, chat] = process.argv.slice(2);
const { handle, identity, ctx, drain } = await setUpBrain(`compare-${chat}`);
const ai = (handle.env as any).AI;
const run = ai.run.bind(ai);
let models: string[] = [];
ai.run = async (model: string, input: any) => {
  // The start of the prompt says what the chat model was asked.
  models.push([model, ...(input.messages ?? []).map((m: any) => m.content.slice(0, 40))].join(": "));
  // Nobody can run Cloudflare's chat model without an account. Upstream has its own way to go on without an answer.
  if (chat === "no-model" && !model.startsWith("@cf/baai/bge")) throw new Error("no chat model here");
  return run(model, input);
};
const session = new ChatSession(handle.env, ctx, identity, "compare");
const ids: Record<string, string> = {};
const replies = [];
for (const { tool, args, save } of JSON.parse(readFileSync(callsPath, "utf8"))) {
  models = [];
  const sent = Object.fromEntries(Object.entries(args).map(([k, v]) =>
    [k, typeof v === "string" && v.startsWith("$") ? ids[v.slice(1)] ?? v : v]));
  const reply = await (session as any).client.callTool({ name: tool, arguments: sent });
  // The next call must see what this one left to do in the background.
  await drain();
  const text = String(reply.content?.[0]?.text ?? "");
  const id = /\bID: ([0-9a-f-]{36})/.exec(text)?.[1];
  if (save && id && !Object.values(ids).includes(id)) ids[save] = id;
  replies.push({ text, isError: reply.isError === true, models });
}
await session.close();
await handle.close();
writeFileSync(outputPath, JSON.stringify({ ids, replies }));
