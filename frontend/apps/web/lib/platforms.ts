// Display names of the target platforms the Backend compiles for. Product names: not translated.
const platformLabels: Record<string, string> = {
  claude_code: "Claude Code",
  codex: "Codex",
  chatgpt: "ChatGPT",
  generic: "Generic",
};

export function platformLabel(value: string) {
  return platformLabels[value] ?? value;
}
