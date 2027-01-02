/** Platforms a published version can be packaged for (Backend `RegistryPlatform`). */
export const registryPackagePlatforms = ["claude_code", "codex", "chatgpt", "generic"] as const;
export type RegistryPackagePlatform = (typeof registryPackagePlatforms)[number];

// Display names of the target platforms the Backend compiles for. Product names: not translated.
const platformLabels: Record<string, string> = {
  claude: "Claude Code",
  claude_code: "Claude Code",
  codex: "Codex",
  chatgpt: "ChatGPT",
  generic: "Generic",
};

export function platformLabel(value: string) {
  return platformLabels[value] ?? value;
}

/**
 * The package platform for one SkillSpec target. Specs name Claude Code "claude"; packages and
 * compilers call it "claude_code" (Backend `services/registry_package.py`). Unknown targets: null.
 */
export function packagePlatformForTarget(target: string): RegistryPackagePlatform | null {
  const platform = target === "claude" ? "claude_code" : target;
  return (registryPackagePlatforms as readonly string[]).includes(platform)
    ? (platform as RegistryPackagePlatform)
    : null;
}

/** The distinct package platforms of a version's targets, in the spec's order. */
export function packagePlatforms(targets: readonly string[]): RegistryPackagePlatform[] {
  const platforms: RegistryPackagePlatform[] = [];
  for (const target of targets) {
    const platform = packagePlatformForTarget(target);
    if (platform && !platforms.includes(platform)) platforms.push(platform);
  }
  return platforms;
}
