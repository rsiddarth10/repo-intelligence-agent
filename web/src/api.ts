export type ToolName = "search" | "deps" | "refs" | "ask" | "investigate" | "fix";

export type Hit = {
  path: string;
  start: number;
  end: number;
  kind: string;
  name: string;
  text: string;
  shares_words: boolean;
};
export type Definition = {
  path: string;
  start: number;
  end: number;
  kind: string;
  qualname: string;
};
export type Reference = {
  path: string;
  line: number;
  scope: string;
  is_call: boolean;
  targets: Definition[];
};
export type Usage = { input_tokens: number; output_tokens: number };
export type Answer = {
  answer: string;
  evidence: { path: string; start: number; end: number; code: string }[];
  problems: string[];
  usage?: Usage;
};
export type SearchResult = { hits: Hit[] };
export type DepsResult = {
  file: string;
  imports: { path: string; line: number }[];
  external: string[];
  dependents: { path: string; steps: number }[];
};
export type RefsResult = { symbol: string; definitions: Definition[]; references: Reference[] };
export type FixResult = {
  cause: Answer;
  description: string;
  patch: string;
  verified: boolean;
  verification: { command: string; problem: string | null; output: string } | null;
  usage?: Usage;
};
export type Outcome = { result: unknown; error: string | null };
export type RunRequest = { command: ToolName; repo: string } & Record<
  string,
  string | number | boolean
>;

/** Run a command. Aborting the signal stops it on the server too. */
export async function run(
  token: string,
  request: RunRequest,
  onStep: (step: string) => void,
  signal: AbortSignal,
): Promise<Outcome> {
  const response = await fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Repointel-Token": token },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok || !response.body) {
    const reply = await response.json().catch(() => null);
    return { result: null, error: reply?.error ?? `The server answered ${response.status}.` };
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      return { result: null, error: "The connection to repointel was lost. Is it still running?" };
    }
    const lines = (rest + value).split("\n");
    rest = lines.pop()!;
    for (const line of lines.filter(Boolean)) {
      const event = JSON.parse(line);
      if ("step" in event) onStep(event.step);
      else return event;
    }
  }
}
