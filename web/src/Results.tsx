import { useState } from "react";
import type {
  Answer,
  DepsResult,
  FixResult,
  RefsResult,
  SearchResult,
  ToolName,
  Usage,
} from "./api";
import { Text } from "./Text";

const PREVIEW = 14;

function Code({ text, start }: { text: string; start: number }) {
  const [open, setOpen] = useState(false);
  const lines = text.split("\n");
  const shown = open ? lines : lines.slice(0, PREVIEW);
  return (
    <>
      <pre className="code">
        {shown.map((line, i) => (
          <span className="line" key={i} data-number={start + i}>
            {line + "\n"}
          </span>
        ))}
      </pre>
      {lines.length > PREVIEW && (
        <button className="quiet" onClick={() => setOpen(!open)}>
          {open ? "Show less" : `Show all ${lines.length} lines`}
        </button>
      )}
    </>
  );
}

function place(path: string, start: number, end = start) {
  return start === end ? `${path}:${start}` : `${path}:${start}-${end}`;
}

function SearchView({ hits }: SearchResult) {
  if (!hits.length) return <p className="empty">No matches. Try other words.</p>;
  return (
    <ol className="cards">
      {hits.map((hit) => (
        <li key={place(hit.path, hit.start, hit.end)}>
          <h3>
            <span className="path">{place(hit.path, hit.start, hit.end)}</span>
            <small>
              {hit.kind} {hit.name}
            </small>
            {!hit.shares_words && <small className="note">similar meaning, no shared words</small>}
          </h3>
          <Code text={hit.text} start={hit.start} />
        </li>
      ))}
    </ol>
  );
}

function DepsView({ file, imports, external, dependents }: DepsResult) {
  return (
    <>
      <h3 className="path">{file}</h3>
      <div className="columns">
        <section>
          <h4>Imports</h4>
          <ul className="rows">
            {imports.map((i) => (
              <li key={i.path}>
                <span className="path">{i.path}</span>
                <small>line {i.line}</small>
              </li>
            ))}
            {external.map((module) => (
              <li key={module}>
                <span className="path">{module}</span>
                <small>{module.startsWith(".") ? "not found" : "external"}</small>
              </li>
            ))}
          </ul>
          {!imports.length && !external.length && <p className="empty">Nothing.</p>}
        </section>
        <section>
          <h4>Used by</h4>
          <ul className="rows">
            {dependents.map((d) => (
              <li key={d.path}>
                <span className="path">{d.path}</span>
                <small>{d.steps === 1 ? "direct" : `${d.steps} steps`}</small>
              </li>
            ))}
          </ul>
          {!dependents.length && <p className="empty">No other file.</p>}
        </section>
      </div>
    </>
  );
}

function RefsView({ definitions, references }: RefsResult) {
  return (
    <>
      <h4>Defined</h4>
      <ul className="rows">
        {definitions.map((d) => (
          <li key={place(d.path, d.start, d.end)}>
            <span className="path">{place(d.path, d.start, d.end)}</span>
            <small>
              {d.kind} {d.qualname}
            </small>
          </li>
        ))}
      </ul>
      <h4>Used</h4>
      <ul className="rows">
        {references.map((r, i) => (
          <li key={i}>
            <span className="path">{place(r.path, r.line)}</span>
            <small>
              {r.is_call ? "call" : "use"}
              {r.scope && ` in ${r.scope}`}
            </small>
            {!r.targets.length && <small className="note">name match only</small>}
            {r.targets.length > 0 && definitions.length > 1 && (
              <small>
                of {r.targets.map((t) => `${t.qualname} at ${place(t.path, t.start)}`).join(" or ")}
              </small>
            )}
          </li>
        ))}
      </ul>
      {!references.length && <p className="empty">Nowhere in the indexed files.</p>}
    </>
  );
}

function AnswerView({ answer, evidence, problems }: Answer) {
  return (
    <>
      <Text>{answer}</Text>
      {problems.length > 0 && (
        <div className="warning">
          <h4>Not verified</h4>
          <ul>
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      {evidence.length > 0 && (
        <>
          <h4>Evidence</h4>
          <p className="help">These lines exist and Claude read them. Judge for yourself what they show.</p>
          <ol className="cards">
            {evidence.map((e) => (
              <li key={place(e.path, e.start, e.end)}>
                <h3 className="path">{place(e.path, e.start, e.end)}</h3>
                <Code text={e.code} start={e.start} />
              </li>
            ))}
          </ol>
        </>
      )}
    </>
  );
}

function Diff({ patch }: { patch: string }) {
  // Before the first @@ of a file, --- and +++ are its names. After it, they are changed lines.
  let header = true;
  return (
    <pre className="code diff">
      {patch
        .replace(/\n$/, "")
        .split("\n")
        .map((line, i) => {
          if (line.startsWith("diff ")) header = true;
          if (line.startsWith("@@")) header = false;
          const kind =
            header || line.startsWith("@@")
              ? "meta"
              : line.startsWith("+")
                ? "added"
                : line.startsWith("-")
                  ? "removed"
                  : "";
          return (
            <span className={`line ${kind}`} key={i}>
              {line + "\n"}
            </span>
          );
        })}
    </pre>
  );
}

function download(patch: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([patch], { type: "text/x-diff" }));
  link.download = "fix.patch";
  link.click();
  URL.revokeObjectURL(link.href);
}

function FixView({ cause, description, patch, verified, verification }: FixResult) {
  return (
    <>
      <h3>What causes it</h3>
      <AnswerView {...cause} />
      {patch && (
        <>
          <h3>Proposed fix</h3>
          <div className={verified ? "success" : "warning"}>
            {verified ? (
              <p>
                <strong>Verified.</strong> <code>{verification?.command}</code> fails without the fix
                and passes with it.
              </p>
            ) : (
              <>
                <p>
                  <strong>Not verified.</strong>{" "}
                  {verification?.problem ?? "The tests have not shown that this works."}
                </p>
                {verification?.output && <pre>{verification.output}</pre>}
              </>
            )}
          </div>
          <Text>{description}</Text>
          <Diff patch={patch} />
          <p className="help">
            Your files are unchanged. Download the patch and apply it with <code>git apply fix.patch</code>.
          </p>
          <button onClick={() => download(patch)}>Download patch</button>
        </>
      )}
    </>
  );
}

export function Results({ tool, result }: { tool: ToolName; result: unknown }) {
  const usage = (result as { usage?: Usage }).usage;
  return (
    <div className="results">
      {tool === "search" && <SearchView {...(result as SearchResult)} />}
      {tool === "deps" && <DepsView {...(result as DepsResult)} />}
      {tool === "refs" && <RefsView {...(result as RefsResult)} />}
      {(tool === "ask" || tool === "investigate") && <AnswerView {...(result as Answer)} />}
      {tool === "fix" && <FixView {...(result as FixResult)} />}
      {usage && (
        <p className="help">
          {usage.input_tokens.toLocaleString("en")} tokens in, {usage.output_tokens.toLocaleString("en")} out
        </p>
      )}
    </div>
  );
}
