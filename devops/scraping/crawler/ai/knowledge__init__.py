"""The crawler image's `core.knowledge` (OPS-09): AI's `normalise_url`, and nothing else.

AI's real package (ai/core/knowledge/__init__.py) imports extraction, retrieval, the injection screen and, through
them, `core.llm` (LiteLLM and the model keys). The crawler needs one function of it: DE's adapter
(data/skillforge_data/adapters/ai.py) calls `core.knowledge.normalise_url` for every URL it crawls or removes. So
crawler.Dockerfile copies AI's urls.py unchanged and puts this file in place of the package's __init__.py.

Same function, same code: `normalise_url` here IS ai/core/knowledge/urls.py's (the file is copied, not rewritten),
and the image build checks AI's documented example. Any other name from `core.knowledge` fails with an
AttributeError, on purpose: the crawler image has no model client.
"""

from core.knowledge.urls import normalise_url

__all__ = ["normalise_url"]
