// The web image's /api rewrite (OPS-03), checked inside the built image by the compose workflow:
//   docker compose ... exec -T web node - < devops/compose/web-rewrite-check.js
// Passes when the Next.js standalone build forwards /api/* to API_INTERNAL_URL (the api service),
// and the browser code holds no API origin: the browser calls /api on its own origin, the only one
// the CSP allows. Expected values come from the environment: EXPECT_API (default http://api:8000).
const fs = require("fs");
const path = require("path");

const expected = (process.env.EXPECT_API || "http://api:8000").replace(/\/$/, "");
const dir = "apps/web/.next";
const manifest = JSON.parse(fs.readFileSync(path.join(dir, "routes-manifest.json"), "utf8"));
const groups = Array.isArray(manifest.rewrites)
  ? manifest.rewrites
  : [].concat(...Object.values(manifest.rewrites || {}));
const api = groups.filter((r) => r.source === "/api/:path*");
if (api.length !== 1) {
  console.error(`expected one /api/:path* rewrite, found ${api.length}`);
  process.exit(1);
}
if (!api[0].destination.startsWith(`${expected}/`)) {
  console.error(`/api/:path* goes to ${api[0].destination}, not ${expected}/... (API_INTERNAL_URL at build time?)`);
  process.exit(1);
}
console.log(`rewrite: /api/:path* -> ${api[0].destination}`);

// No API origin in the browser code: not the internal one, not the localhost default.
const needles = [expected, "http://127.0.0.1:8000", "http://localhost:8000"];
const hits = [];
const walk = (d) => {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, e.name);
    if (e.isDirectory()) walk(p);
    else if (/\.(js|css|html)$/.test(e.name)) {
      const text = fs.readFileSync(p, "utf8");
      for (const n of needles) if (text.includes(n)) hits.push(`${p}: ${n}`);
    }
  }
};
walk(path.join(dir, "static"));
if (hits.length) {
  console.error(`the browser code names an API origin:\n${hits.join("\n")}`);
  process.exit(1);
}
console.log("browser code: no API origin (same-origin /api only)");
