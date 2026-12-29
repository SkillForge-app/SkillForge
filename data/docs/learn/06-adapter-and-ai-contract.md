# 06 - إزاي كودنا بيكلّم كود AI، والـ views كعقد

الملفات: `data/skillforge_data/interfaces.py` و`adapters/ai.py` و`pipeline/config.py`، والعقد: `data/db/knowledge_views.sql`. الاختبارات: `tests/test_ai_adapter.py` (13 اختبار بيشتغلوا دايمًا) و`tests/test_ai_adapter_real.py` (7 اختبارات، marker `ai_real`).

## المشكلة اللي الـ adapter بيحلها

AI عندها كود (`ai/core`، الباكدج اسمها `skillforge`) فيه 3 دوال بنحتاجها:

| دالة AI | بنستخدمها في | ليه |
|---|---|---|
| `extract_page(html, url=, retrieved=, config=)` | استخراج النص والـ chunks وحكم الجودة | AI بتقرر التقطيع والجودة، مش إحنا |
| `embed_sync(texts, model_role="embedding")` | تحويل النص لـ vector 384 رقم | AI بتقرر الموديل |
| `normalise_url(url)` | الـ URL الـ canonical | قاعدة واحدة للـ URL في المشروع كله |

لكن الباكدج **تقيلة** (spaCy وfastembed وlitellm...). ومش عايزين الـ CI بتاعنا ولا الاختبارات العادية تسطّبها. فعملنا طبقتين:

1. **Interfaces صغيرة** (`interfaces.py`): `ExtractPage` و`Embed` و`NormaliseUrl` و`ExtractConfigLike`، وأشكال البيانات (`ExtractedPage` و`ExtractedChunk`). الـ pipeline بيعتمد عليهم بس.
2. **Adapter** (`adapters/ai.py`): بيلف دوال AI الحقيقية ويحوّلها للـ interfaces. **كل import من كود AI جوه الدوال** (بـ `importlib.import_module("core.knowledge")`)، مش في أول الملف. نتيجة: تقدر تعمل `import skillforge_data.adapters.ai` من غير ما AI تكون متسطّبة. اختبار `test_importing_the_adapter_does_not_import_ai_code` بيثبّت ده في process منفصل.

الاختبارات العادية بتستخدم **fakes** (`tests/fakes.py`): `FakeExtract` و`FakeEmbed` و`fake_normalise_url` على شكل دوال AI.

## إيه اللي الـ adapter بيعمله بالظبط

| دالتنا | بتعمل إيه |
|---|---|
| `normalise_url(url)` | بتنادي AI. لو مش http(s) بترمي `ValueError` |
| `default_extract_config(site_boilerplate=())` | `ExtractConfig()` من AI، ومعاه hashes الـ boilerplate لو فيه |
| `make_extract(config)` | بترجّع دالة `extract` بتنادي `extract_page` وتحوّل النتيجة (`convert_page`) لـ `ExtractedPage` بتاعنا. `ValueError` من AI (الـ `ExtractionInputError`) بيتحوّل لـ `PipelineError` |
| `make_embed()` | بترجّع دالة `embed`: **نداء واحد لكل صفحة** لكل الـ chunks، وبتتأكد: العدد صح، 384 بُعد، وكل رقم finite (مش NaN ولا inf). غير كده `PipelineError` وما يتخزّنش حاجة. `RuntimeError` (مثلًا `embed_sync` اتنادت جوه event loop شغّال) بيتحوّل لـ `PipelineError` |
| `site_boilerplate(pages)` | بتنادي `find_site_boilerplate` عشان hashes الجمل المتكررة لكل host |
| `EMBEDDING_VERSION` و`embedding_version_from_ai()` | الصيغة الطويلة `repo@revision#file:sha256=<hash>`: `Qdrant/bge-small-en-v1.5-onnx-Q@aa8f8b060edb00e03bfdd08813a2949946c8ba55#model_optimized.onnx:sha256=51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431` |

**Threads:** `embed_sync` آمنة من worker thread. الممنوع بس من جوه event loop شغّال (والـ adapter بيحوّله لـ `PipelineError`). (من `docs/data-architecture.md`، رد AI.)

## الوحدات (مهم جدًا في العرض)

`size` و`overlap` في `chunk_config` هما `target_words` و`overlap_words` من `ExtractConfig.chunking`: **كلمات**، مش حروف ولا tokens. الـ default عند AI: 180 و40. **الهوية الحقيقية للإعدادات هي `extract_fingerprint`** (الـ default منه `f33bf1b5...5483`، نفس اللي في توثيق AI). تعديل أي إعداد استخراج بيغيّر الـ fingerprint، فبتتبني مجموعة chunks جديدة جنب القديمة.

## الـ views = العقد

الملف `db/knowledge_views.sql` هو **العقد بين DE وAI**. أي تغيير في اسم أو أعمدة أو أنواع أو فلاتر محتاج موافقة AI. AI بتقرا من `knowledge.knowledge_chunks` بس، بدور `skillforge_ai_reader` (READ ONLY، وبتعمل `SET LOCAL hnsw.iterative_scan` لو محتاجة).

| تغيير اتعمل في الـ PR | حالته |
|---|---|
| 4 أعمدة اتضافت في آخر `chunk_provenance`: `crawl_run_id` و`page_title` و`pipeline_version` و`chunk_config_hash` | زياد (AI) وافق في مراجعة PR #18 |
| الأعمدة الأصلية بتفضل بنفس الاسم والترتيب | - |
| `retrievable_chunks` و`knowledge_chunks` | **ما اتغيّروش** |
| CHECK `chunk_config`: بقى 5 مفاتيح إجباري (`extract_fingerprint`) | محتاج Backend يراجعه (الـ schema مشترك) |

## الكتابة: مين بيكتب في الجداول؟

Backend أكد إنه **مش بيكتب** في `knowledge.chunks` ولا `knowledge.embeddings`. فمسارات الكتابة الوحيدة هي اللي في `data/` (والاختبار `tests/test_chunk_config_writers.py` بيعدّد كل ملف بيعمل INSERT في `knowledge.chunks`، فأي كاتب جديد يتلقط).

## تسطيب كود AI (للاختبارات الحقيقية فقط)

**ما تعملش `pip install skillforge` أبدًا.** الاسم ده على PyPI مش بتاعنا (dependency confusion)، عشان كده شلنا extra الـ `ai` و`[tool.uv.sources]` من `pyproject.toml`. الطريقة (من `docs/ai-install.md`): `pip install -e ".[dev]"` ثم `uv export --locked --no-emit-project --format requirements-txt` من فولدر `ai/` ثم `pip install -r` ثم `pip install --no-deps -e ../ai` ثم `pip check`. وما فيش `data/uv.lock` عشان `devops/ci/run-project.sh` بيعمل `uv sync --locked --all-extras` لو لقاه.

**موديل الـ embedding:** في الـ CI مفيش حد بينزّله. في staging والإنتاج الـ DevOps هيحمّله مسبقًا (حوالي 66MB) على `SKILLFORGE_MODEL_CACHE` مع `HF_HUB_OFFLINE=1`.

## نتيجة `ai_real` (الحقيقية، 21 نوفمبر 2026)

اتشغلت مرة واحدة في venv منفصل (`E:\claude-tmp\ai-venv`) بعد التسطيب بالطريقة اللي فوق. `pip check`: "No broken requirements found". النتيجة: **7 passed، 0 failed، 0 skipped** (24.5 ثانية).

| الاختبار | بيثبّت إيه |
|---|---|
| `test_normalise_url_is_ai_s_documented_example` | `https://WWW.Example.org/Guide/?utm_source=x&id=2#top` ← `https://www.example.org/Guide?id=2`، و`ftp://` بيرمي `ValueError` |
| `test_the_default_config_has_the_pinned_fingerprint_and_the_chunking_we_read` | الـ fingerprint `f33bf1b5...5483`، و180/40 كلمة |
| `test_the_pipeline_config_takes_size_and_overlap_from_ais_config` | `chunk_config()` بقيم AI الحقيقية |
| `test_embedding_version_matches_models_yaml` | `EMBEDDING_VERSION` عندنا = اللي في `models.yaml` |
| `test_embed_with_ais_fake_gateway_gives_384_unit_vectors` | `embed` على `use_fake()`: 384 بُعد وطول 1 |
| `test_extract_page_through_the_adapter_gives_our_page` | `extract_page` حقيقية ← `ExtractedPage` بتاعنا |
| `test_a_url_ai_refuses_is_a_pipeline_error` | `ftp://...` ← `PipelineError` |

**ملحوظة صريحة:** الاختبارات دي **مش في الـ CI الافتراضي** (مارك `ai_real` + `addopts = "-m 'not ai_real'"` بيستبعدها). الـ DevOps هيعمل job اختياري لها. يعني لو AI غيّرت الموديل أو الـ fingerprint، اختلاف `PINNED_EMBEDDING` عندنا مش هيتلقط تلقائيًا (من `self-review.md`، النقطة 7).

## حدود الـ adapter (بصراحة)

- `PINNED_EMBEDDING` منسوخة يدويًا من `models.yaml`.
- `embed` مابتتأكدش من طول الـ vector = 1 (الداتابيز CHECK بيرفضه). الـ pipeline نفسه (`_embed_chunks`) بيتأكد قبل الكتابة.
- أسئلة مفتوحة لـ AI ما اتجاوبتش بعد: هل `chunk_config.size = target_words` مقبول؟ (AI قالت "قرار DE"، سجّلنا القرار.)
