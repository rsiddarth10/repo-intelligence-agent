import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";

type Sent = { url: string; init: RequestInit; body: Record<string, unknown> };
let sent: Sent[];
let push: (event: object | string) => void;
let end: () => void;

/** A server whose reply the test writes bit by bit. */
beforeEach(() => {
  sent = [];
  localStorage.clear();
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    sent.push({ url, init, body: JSON.parse(init.body as string) });
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        const encoder = new TextEncoder();
        push = (event) =>
          stream.enqueue(
            encoder.encode(typeof event === "string" ? event : JSON.stringify(event) + "\n"),
          );
        end = () => stream.close();
        init.signal!.addEventListener("abort", () =>
          stream.error(new DOMException("Aborted", "AbortError")),
        );
      },
    });
    return Promise.resolve(new Response(body));
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const user = userEvent.setup();

async function open(tool: string, repo = "C:\\shop") {
  render(<App token="secret" />);
  await user.type(screen.getByLabelText("Repository"), repo);
  await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: tool }));
}

const answer = {
  answer: "It is in `cart.py:2`.\n\n**Cause**: <img src=x onerror=alert(1)>",
  evidence: [{ path: "cart.py", start: 2, end: 2, code: "<script>alert(1)</script>" }],
  problems: ["tax.py:9 was not read"],
  usage: { input_tokens: 1200, output_tokens: 34 },
};

test("F008_AC2 search sends the form and shows the hits", async () => {
  await open("Search");
  await user.type(screen.getByLabelText("What are you looking for?"), "total");
  await user.click(screen.getByLabelText("Also search by meaning"));
  await user.click(within(screen.getByRole("main")).getByRole("button", { name: "Search" }));
  expect(sent[0]!.body).toEqual({ command: "search", repo: "C:\\shop", query: "total", no_vectors: true });
  expect(new Headers(sent[0]!.init.headers).get("X-Repointel-Token")).toBe("secret");
  const text = Array.from({ length: 20 }, (_, i) => `line ${i}`).join("\n");
  const hit = { path: "cart.py", start: 5, end: 24, kind: "function", name: "total", text, shares_words: false };
  push({ result: { hits: [hit] }, error: null });
  expect(await screen.findByText("cart.py:5-24")).toBeTruthy();
  expect(screen.getByText(/similar meaning/)).toBeTruthy();
  expect(screen.queryByText("line 19")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Show all 20 lines" }));
  expect(screen.getByText("line 19").dataset.number).toBe("24");
});

test("F008_AC2 dependencies and references", async () => {
  await open("Dependencies", "https://github.com/octo/shop");
  await user.type(screen.getByLabelText("Branch, tag or commit"), "v1");
  await user.type(screen.getByLabelText("File"), "cart.py");
  await user.click(screen.getByRole("button", { name: "Show dependencies" }));
  expect(sent[0]!.body).toEqual({ command: "deps", repo: "https://github.com/octo/shop", file: "cart.py", ref: "v1" });
  push({
    result: { file: "cart.py", imports: [{ path: "tax.py", line: 3 }], external: ["os", "./gone"], dependents: [{ path: "a.py", steps: 2 }] },
    error: null,
  });
  expect(await screen.findByText("tax.py")).toBeTruthy();
  for (const shown of ["line 3", "external", "not found", "2 steps"]) expect(screen.getByText(shown)).toBeTruthy();

  await user.click(screen.getByRole("button", { name: "References" }));
  await user.type(screen.getByLabelText(/^Function/), "add");
  await user.click(screen.getByRole("button", { name: "Find references" }));
  expect(sent[1]!.body).toMatchObject({ command: "refs", symbol: "add" });
  const definition = { path: "tax.py", start: 1, end: 2, kind: "function", qualname: "add" };
  push({
    result: { symbol: "add", definitions: [definition], references: [{ path: "a.py", line: 6, scope: "f", is_call: true, targets: [] }] },
    error: null,
  });
  expect(await screen.findByText("tax.py:1-2")).toBeTruthy();
  expect(screen.getByText("a.py:6")).toBeTruthy();
  expect(screen.getByText("name match only")).toBeTruthy();
});

test("F008_AC2 a bug can be a GitHub issue", async () => {
  await open("Investigate");
  await user.click(screen.getByLabelText("GitHub issue"));
  await user.type(screen.getByLabelText("Issue number"), "12");
  await user.selectOptions(screen.getByLabelText("Effort"), "low");
  await user.click(screen.getByRole("button", { name: "Find the cause" }));
  expect(sent[0]!.body).toEqual({ command: "investigate", repo: "C:\\shop", issue: 12, effort: "low" });
});

test("F008_AC3 progress is shown, also when it arrives in pieces, and Stop aborts", async () => {
  await open("Ask");
  await user.type(screen.getByLabelText("Question"), "Why?");
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  push('\n{"step": "read_');
  push('file cart.py"}\n\n');
  expect((await screen.findAllByText("read_file cart.py")).length).toBeGreaterThan(0);
  expect(screen.getByRole("button", { name: "Working" })).toHaveProperty("disabled", true);
  await user.click(screen.getByRole("button", { name: "Stop" }));
  expect(sent[0]!.init.signal!.aborted).toBe(true);
  expect(await screen.findByText("Stopped.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("button", { name: "Ask Claude" })).toHaveProperty("disabled", false);
});

test("F008_AC4 text from the repository and Claude never becomes HTML", async () => {
  await open("Ask");
  await user.type(screen.getByLabelText("Question"), "Why?");
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  push({ result: answer, error: null });
  expect(await screen.findByText("<script>alert(1)</script>")).toBeTruthy();
  expect(document.querySelector("main img, main script")).toBeNull();
  expect(screen.getByText(/<img src=x/)).toBeTruthy();
  expect(screen.getByText("cart.py:2", { selector: "code" })).toBeTruthy();
  expect(screen.getByText("tax.py:9 was not read")).toBeTruthy();
  expect(screen.getByText("1,200 tokens in, 34 out")).toBeTruthy();
});

test("F008_AC5 Claude's tools name the cost and wait for their button", async () => {
  await open("Search");
  expect(screen.queryByText(/costs money/)).toBeNull();
  for (const tool of ["Ask", "Investigate", "Fix"]) {
    await user.click(screen.getByRole("button", { name: tool }));
    expect(screen.getByText(/Sends the code .* to the Claude API, which costs money/)).toBeTruthy();
  }
  expect(sent).toEqual([]);
});

test("F008_AC5 Enter in a field does not start a run that costs money", async () => {
  await open("Fix");
  await user.type(screen.getByLabelText("What goes wrong?"), "Total");
  await user.type(screen.getByLabelText("Test command (optional)"), "pytest{Enter}");
  expect(sent).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Search" }));
  await user.type(screen.getByLabelText("What are you looking for?"), "total{Enter}");
  expect(sent).toHaveLength(1);
});

test("F008_AC6 a test command comes with a warning and only if typed", async () => {
  await open("Fix");
  await user.type(screen.getByLabelText("What goes wrong?"), "Total");
  expect(screen.queryByText(/not a sandbox/)).toBeNull();
  await user.click(screen.getByRole("button", { name: "Propose a fix" }));
  expect(sent[0]!.body).toEqual({ command: "fix", repo: "C:\\shop", bug: "Total", effort: "high" });
  push({ result: null, error: "x" });
  await screen.findByRole("alert");
  await user.type(screen.getByLabelText("Test command (optional)"), "pytest {{tests}");
  expect(screen.getByText(/not a sandbox/)).toBeTruthy();
  await user.type(screen.getByLabelText("Setup command (optional)"), "npm ci");
  await user.click(screen.getByRole("button", { name: "Propose a fix" }));
  expect(sent[1]!.body).toMatchObject({ test_command: "pytest {tests}", setup_command: "npm ci" });
  expect(screen.queryByText(/pull request/i)).toBeNull();
});

const fix = {
  cause: { ...answer, usage: undefined },
  description: "Sums every item.",
  patch: "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-old\n--- comment\n+new\n",
  verified: true,
  verification: { command: "pytest", problem: null, output: "" },
};

test.each([
  [fix, /Verified\./, null],
  [{ ...fix, verified: false, verification: { command: "pytest", problem: "It still fails.", output: "1 failed" } }, /Not verified\./, "1 failed"],
  [{ ...fix, verified: false, verification: null }, /Not verified\./, null],
])("F008_AC2 a fix says whether it is proven", async (result, verdict, output) => {
  await open("Fix");
  await user.type(screen.getByLabelText("What goes wrong?"), "Total");
  await user.click(screen.getByRole("button", { name: "Propose a fix" }));
  push({ result, error: null });
  expect(await screen.findByText(verdict)).toBeTruthy();
  if (output) expect(screen.getByText(output)).toBeTruthy();
  expect(screen.getByText("+new").className).toContain("added");
  expect(screen.getByText("-old").className).toContain("removed");
  expect(screen.getByText("--- a/a").className).toContain("meta");
  expect(screen.getByText("--- comment").className).toContain("removed");
  expect(screen.getByRole("button", { name: "Download patch" })).toBeTruthy();
});

test("F008_AC8 an error is shown together with the result before it", async () => {
  await open("Fix");
  await user.type(screen.getByLabelText("What goes wrong?"), "Total");
  await user.click(screen.getByRole("button", { name: "Propose a fix" }));
  push({ result: { ...fix, verified: false }, error: "The Claude API could not be reached." });
  expect((await screen.findByRole("alert")).textContent).toBe("The Claude API could not be reached.");
  expect(screen.getByText("Sums every item.")).toBeTruthy();
});

test("F008_AC8 a lost server and a refused request are explained", async () => {
  await open("Ask");
  await user.type(screen.getByLabelText("Question"), "Why?");
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  end();
  expect((await screen.findByRole("alert")).textContent).toMatch(/connection to repointel was lost/);
  vi.stubGlobal("fetch", () => Promise.resolve(new Response('{"error": "Enter a folder"}', { status: 400 })));
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  expect(await screen.findByText("Enter a folder")).toBeTruthy();
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  expect(await screen.findByText(/can't be reached/)).toBeTruthy();
});

test("each tool keeps its result while another one is open", async () => {
  await open("Ask");
  await user.type(screen.getByLabelText("Question"), "Why?");
  await user.click(screen.getByRole("button", { name: "Ask Claude" }));
  await user.click(screen.getByRole("button", { name: "Search" }));
  push({ result: answer, error: null });
  await user.click(screen.getByRole("button", { name: /^Ask/ }));
  expect(await screen.findByText("tax.py:9 was not read")).toBeTruthy();
});
