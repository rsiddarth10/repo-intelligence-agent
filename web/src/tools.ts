import type { ToolName } from "./api";

export type Tool = {
  name: ToolName;
  title: string;
  field: string;
  label: string;
  hint: string;
  button: string;
  long?: boolean;
  claude?: boolean;
  issue?: boolean;
  effort?: "medium" | "high";
};

export const TOOLS: Tool[] = [
  { name: "search", title: "Search", field: "query", label: "What are you looking for?", hint: "retry a failed payment", button: "Search" },
  { name: "deps", title: "Dependencies", field: "file", label: "File", hint: "src/cart.py", button: "Show dependencies" },
  { name: "refs", title: "References", field: "symbol", label: "Function, method, class or type", hint: "Cart.total", button: "Find references" },
  { name: "ask", title: "Ask", field: "question", label: "Question", hint: "How are expired sessions detected?", button: "Ask Claude", long: true, claude: true, effort: "medium" },
  { name: "investigate", title: "Investigate", field: "bug", label: "What goes wrong?", hint: "The total is too low when a coupon is used twice", button: "Find the cause", long: true, claude: true, issue: true, effort: "high" },
  { name: "fix", title: "Fix", field: "bug", label: "What goes wrong?", hint: "The total is too low when a coupon is used twice", button: "Propose a fix", long: true, claude: true, issue: true, effort: "high" },
];
