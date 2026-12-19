"""Build-time check of the crawler image (crawler.Dockerfile, OPS-09): AI's normalise_url works through DE's adapter,
and the image holds no model client. Exit 1 on any failure, so the build fails.

AI's documented example is the one in ai/core/knowledge/urls.py and in DE's contract test
(data/tests: test_normalise_url_is_ai_s_documented_example).
"""

import importlib.util
import sys

from skillforge_data.adapters.ai import make_normalise_url

normalise = make_normalise_url()
failures = []

got = normalise("https://WWW.Example.org/Guide/?utm_source=x&id=2#top")
if got != "https://www.example.org/Guide?id=2":
    failures.append(f"AI's documented example gave {got!r}")
try:
    normalise("ftp://example.org/file")
    failures.append("ftp:// was accepted (AI's normalise_url raises ValueError)")
except ValueError:
    pass
# Nothing that talks to a model: AI's core.llm, its LLM libraries, or the extraction stack that imports them.
present = [name for name in ("core.llm", "core.agents", "litellm", "openai", "anthropic", "trafilatura")
           if importlib.util.find_spec(name) is not None]  # fmt: skip
if present:
    failures.append("model or extraction code in the image: " + ", ".join(present))

for failure in failures:
    print(f"crawler image: FAILED: {failure}", file=sys.stderr)
if failures:
    sys.exit(1)
print("crawler image: AI's normalise_url works through DE's adapter; no model client")
