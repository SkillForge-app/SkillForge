// OPS-08: OpenNext config for PR previews (DevOps-owned). Copied into frontend/apps/web/ on the
// runner. No incremental cache, tag cache or queue: a preview serves the build output as is, and
// needs no KV, R2 or D1 (the free plan has them, but nothing to clean up is better).
import { defineCloudflareConfig } from "@opennextjs/cloudflare";

export default defineCloudflareConfig();
