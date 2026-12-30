import { useEffect, useRef, useState, type FormEvent } from "react";
import { run, type Outcome, type RunRequest, type ToolName } from "./api";
import { Results } from "./Results";
import { TOOLS, type Tool } from "./tools";

type State = {
  values: Record<string, string>;
  steps: string[];
  running: boolean;
  stopped: boolean;
  outcome: Outcome | null;
};
const EMPTY: State = { values: {}, steps: [], running: false, stopped: false, outcome: null };

function remembered() {
  try {
    return localStorage.getItem("repo") ?? "";
  } catch {
    return ""; // storage can be switched off
  }
}

function remember(repo: string) {
  try {
    localStorage.setItem("repo", repo);
  } catch {
    // The field is just empty next time.
  }
}

export function App({ token }: { token: string }) {
  const [repo, setRepo] = useState(remembered);
  const [ref, setRef] = useState("");
  const [vectors, setVectors] = useState(true);
  const [current, setCurrent] = useState<ToolName>("search");
  // Each tool keeps its own form and result, also while another one is open.
  const [states, setStates] = useState<Partial<Record<ToolName, State>>>({});
  const running = useRef<Partial<Record<ToolName, AbortController>>>({});

  useEffect(() => {
    const all = running.current;
    return () => Object.values(all).forEach((controller) => controller.abort());
  }, []);

  const tool = TOOLS.find((t) => t.name === current)!;
  const state = states[current] ?? EMPTY;

  function update(name: ToolName, change: (old: State) => Partial<State>) {
    setStates((all) => {
      const old = all[name] ?? EMPTY;
      return { ...all, [name]: { ...old, ...change(old) } };
    });
  }

  async function start(request: RunRequest) {
    const name = request.command;
    const controller = new AbortController();
    running.current[name] = controller;
    remember(repo);
    update(name, () => ({ steps: [], running: true, stopped: false, outcome: null }));
    let outcome: Outcome | null;
    try {
      const onStep = (step: string) => update(name, (old) => ({ steps: [...old.steps, step] }));
      outcome = await run(token, request, onStep, controller.signal);
    } catch {
      outcome = controller.signal.aborted
        ? null
        : { result: null, error: "repointel can't be reached. Is it still running?" };
    }
    update(name, () => ({ running: false, stopped: controller.signal.aborted, outcome }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!state.running) void start(build(tool, state.values, repo, ref, vectors));
  }

  return (
    <>
      <header>
        <h1>repointel</h1>
        <div className="repo">
          <label>
            Repository
            <input
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="C:\projects\shop or https://github.com/owner/name"
              spellCheck={false}
            />
          </label>
          {repo.includes("github.com") && (
            <label className="ref">
              Branch, tag or commit
              <input
                value={ref}
                onChange={(e) => setRef(e.target.value)}
                placeholder="default branch"
                spellCheck={false}
              />
            </label>
          )}
        </div>
        <nav aria-label="Tools">
          {TOOLS.map((t) => (
            <button
              key={t.name}
              aria-current={t.name === current ? "page" : undefined}
              onClick={() => setCurrent(t.name)}
            >
              {t.title}
              {states[t.name]?.running && <span className="busy" role="img" aria-label="running" />}
            </button>
          ))}
        </nav>
      </header>
      <main>
        {!token && (
          <p className="error" role="alert">
            This address is incomplete. Open the one that <code>repointel ui</code> printed.
          </p>
        )}
        <Form
          key={current}
          tool={tool}
          values={state.values}
          vectors={vectors}
          running={state.running}
          onVectors={setVectors}
          onChange={(field, value) =>
            update(current, (old) => ({ values: { ...old.values, [field]: value } }))
          }
          onSubmit={submit}
          onStop={() => running.current[current]?.abort()}
        />
        <Progress steps={state.steps} running={state.running} />
        {state.stopped && <p className="empty">Stopped.</p>}
        {state.outcome?.error && (
          <p className="error" role="alert">
            {state.outcome.error}
          </p>
        )}
        {state.outcome?.result != null && <Results tool={current} result={state.outcome.result} />}
      </main>
    </>
  );
}

export function build(
  tool: Tool,
  values: Record<string, string>,
  repo: string,
  ref: string,
  vectors: boolean,
): RunRequest {
  const request: RunRequest = { command: tool.name, repo };
  const issue = tool.issue && values.source === "issue";
  if (issue) request.issue = Number(values.issue);
  else request[tool.field] = values[tool.field] ?? "";
  if (ref.trim() && repo.includes("github.com")) request.ref = ref.trim();
  if (!vectors && usesVectors(tool)) request.no_vectors = true;
  if (tool.effort) request.effort = values.effort ?? tool.effort;
  if (tool.name === "fix" && values.test_command?.trim()) {
    request.test_command = values.test_command.trim();
    if (values.setup_command?.trim()) request.setup_command = values.setup_command.trim();
  }
  return request;
}

const usesVectors = (tool: Tool) => tool.name !== "deps" && tool.name !== "refs";

function Form(props: {
  tool: Tool;
  values: Record<string, string>;
  vectors: boolean;
  running: boolean;
  onVectors: (on: boolean) => void;
  onChange: (field: string, value: string) => void;
  onSubmit: (event: FormEvent) => void;
  onStop: () => void;
}) {
  const { tool, values, onChange } = props;
  const byIssue = tool.issue && values.source === "issue";
  const text = {
    value: values[tool.field] ?? "",
    placeholder: tool.hint,
    required: true,
    spellCheck: Boolean(tool.long),
  };
  return (
    <form
      onSubmit={props.onSubmit}
      onKeyDown={(e) => {
        // Enter in a field would start a run that costs money.
        if (tool.claude && e.key === "Enter" && e.target instanceof HTMLInputElement) e.preventDefault();
      }}
    >
      {tool.issue && (
        <fieldset className="choice">
          <legend>Bug report</legend>
          {[
            ["text", "Describe it"],
            ["issue", "GitHub issue"],
          ].map(([value, label]) => (
            <label key={value}>
              <input
                type="radio"
                name="source"
                checked={(values.source ?? "text") === value}
                onChange={() => onChange("source", value!)}
              />
              {label}
            </label>
          ))}
        </fieldset>
      )}
      {byIssue ? (
        <label>
          Issue number
          <input
            type="number"
            min={1}
            required
            value={values.issue ?? ""}
            onChange={(e) => onChange("issue", e.target.value)}
          />
        </label>
      ) : (
        <label>
          {tool.label}
          {tool.long ? (
            <textarea rows={3} {...text} onChange={(e) => onChange(tool.field, e.target.value)} />
          ) : (
            <input {...text} onChange={(e) => onChange(tool.field, e.target.value)} />
          )}
        </label>
      )}
      {tool.name === "fix" && (
        <>
          <label>
            Test command (optional)
            <input
              value={values.test_command ?? ""}
              placeholder="python -m pytest {tests}"
              spellCheck={false}
              onChange={(e) => onChange("test_command", e.target.value)}
            />
          </label>
          <p className="help">
            Without it, nothing proves that the fix works. <code>{"{tests}"}</code> stands for the new
            test files.
          </p>
          {values.test_command?.trim() && (
            <>
              <p className="warning">
                This runs the repository's code, and tests that Claude writes, with your rights. It is
                not a sandbox, so use it only on repositories you trust.
              </p>
              <label>
                Setup command (optional)
                <input
                  value={values.setup_command ?? ""}
                  placeholder="npm ci"
                  spellCheck={false}
                  onChange={(e) => onChange("setup_command", e.target.value)}
                />
              </label>
            </>
          )}
        </>
      )}
      <div className="options">
        {tool.effort && (
          <label>
            Effort
            <select
              value={values.effort ?? tool.effort}
              onChange={(e) => onChange("effort", e.target.value)}
            >
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="xhigh">Extra high</option>
            </select>
          </label>
        )}
        {usesVectors(tool) && (
          <label className="check" title="Downloads a model of about 70 MB the first time">
            <input
              type="checkbox"
              checked={props.vectors}
              onChange={(e) => props.onVectors(e.target.checked)}
            />
            Also search by meaning
          </label>
        )}
      </div>
      {tool.claude && (
        <p className="help">
          Sends the code Claude looks at to the Claude API, which costs money. Higher effort costs
          more.
        </p>
      )}
      <div className="actions">
        <button type="submit" className="primary" disabled={props.running}>
          {props.running ? "Working" : tool.button}
        </button>
        {props.running && (
          <button type="button" onClick={props.onStop}>
            Stop
          </button>
        )}
      </div>
    </form>
  );
}

function Progress({ steps, running }: { steps: string[]; running: boolean }) {
  if (!running && !steps.length) return null;
  return (
    <details className="progress" open={running}>
      <summary aria-live="polite">
        {running ? (steps.at(-1) ?? "Starting") : `${steps.length} ${steps.length === 1 ? "step" : "steps"}`}
      </summary>
      <ol>
        {steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>
    </details>
  );
}
