import type { ReactNode } from "react";

/** The Markdown that Claude's answers use. React escapes everything, so no HTML can get in. */
export function Text({ children }: { children: string }) {
  const parts = children.split(/^```[^\n]*\n([\s\S]*?)^```[ \t]*$/m);
  return (
    <div className="prose">
      {parts.map((part, i) =>
        i % 2 ? (
          <pre key={i}>{part.replace(/\n$/, "")}</pre>
        ) : (
          part
            .split(/\n{2,}/)
            .filter((block) => block.trim())
            .map((block, j) => <Block key={`${i}.${j}`}>{block.replace(/^\n+|\n+$/g, "")}</Block>)
        ),
      )}
    </div>
  );
}

function Block({ children }: { children: string }) {
  const heading = /^#{1,6} +([^\n]*)(?:\n([\s\S]+))?$/.exec(children);
  if (heading) {
    return (
      <>
        <h4>{inline(heading[1]!)}</h4>
        {heading[2] && <Block>{heading[2]}</Block>}
      </>
    );
  }
  return <p>{inline(children)}</p>;
}

function inline(text: string): ReactNode[] {
  return text
    .split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)
    .map((part, i) =>
      i % 2 === 0 ? (
        part
      ) : part.startsWith("`") ? (
        <code key={i}>{part.slice(1, -1)}</code>
      ) : (
        <strong key={i}>{inline(part.slice(2, -2))}</strong>
      ),
    );
}
