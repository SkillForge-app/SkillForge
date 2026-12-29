# 01 - رحلة صفحة واحدة خطوة بخطوة

المثال كله من اختبار حقيقي: `data/tests/test_pipeline.py`، الاختبار `test_first_run_stores_everything_and_the_view_shows_it`.

- الـ URL اللي الـ crawler لقاه: `https://Docs.Example.org/guide/#intro`
- الـ URL بعد `normalise_url` (الـ canonical): `https://docs.example.org/guide`
- الصفحة **A** فيها 3 فقرات: `"alpha one"` و`"alpha two"` و`"alpha three"`، والعنوان `"Guide A"`.
- الـ domain: `technology/ai`
- الوقت: `T0 = 2026-11-05 10:00 UTC` (من `tests/fakes.py`)

الاختبار بيستخدم fakes لدوال AI (نفس الشكل). الأرقام الطويلة (hash) هكتبها `<64 hex>` لأني ما حسبتهاش لكل مثال.

## الخطوة 1: الـ crawler يجيب الصفحة (`crawler/fetcher.py`)

1. يتأكد من robots.txt لـ `https://docs.example.org`. لو مسموح يكمل.
2. ينتظر لو لسه ما عدّتش ثانية (`min_interval = 1.0`) من آخر طلب لنفس الـ host.
3. يبعت GET بـ User-Agent: `SkillForgeBot/0.1 (+https://github.com/SkillForge-app/SkillForge; knowledge collection for agent skills)`.
4. ياخد 200 والـ bytes. بيحتفظ بـ ETag وLast-Modified (`ValidatorStore`) للمرة الجاية.
5. `Crawler.run` بيكتب/يحدّث صف في `knowledge.sources` وبيزوّد `pages_fetched` في `crawl_runs`، وبعدين يسلّم `RawPage` لـ `process_document`.

تفاصيل أكتر في `03-crawler.md`.

## الخطوة 2: الـ pipeline (`pipeline/process.py : _process`)

بالترتيب:

1. `normalise_url` ← الـ canonical.
2. `upsert_source` + `set_source_domains` ← صف في `sources` وصف في `source_domains`.
3. `content_hash = sha256(page.content)`.
4. لو نفس المحتوى اتعالج قبل كده ونفس الإعدادات ← **unchanged**: يحدّث `fetched_at` بس ويقف.
5. يرفع الـ raw bytes لـ object storage بمفتاح `docs.example.org/<hash[0:2]>/<hash>.html`.
6. `extract_page` (كود AI) ← نص نضيف + chunks + حكم الجودة.
7. `embed` ← vector لكل chunk، ويتأكد إنه 384 رقم وطوله 1 تقريبًا.
8. **ترانزاكشن واحدة** تكتب كل حاجة في الداتابيز (تفاصيل في `04-pipeline.md`).
9. بعد الـ COMMIT: يرفع النص النضيف لـ object storage ويكتب `clean_object_key`.

## شكل الصفوف بعد كل خطوة (الـ run الأول للصفحة A)

### بعد `upsert_source` + `set_source_domains`

`knowledge.sources`:

| عمود | قيمة |
|---|---|
| `url` | `https://docs.example.org/guide` |
| `host` | `docs.example.org` |
| `source_type` | `web_page` |
| `license` / `license_source` | `unknown` / `unknown` (لو الصفحة ما صرّحتش بترخيص) |

`knowledge.source_domains`: صف واحد `(source_id, 'technology/ai')`.

مفيش `documents` ولا `chunks` لسه.

### بعد `record_document_version` (داخل الترانزاكشن)

`knowledge.documents` (صف جديد، الحالة 2 من الدالة):

| عمود | قيمة |
|---|---|
| `content_hash` | `<64 hex>` = sha256 بتاع bytes الصفحة |
| `is_current` | `true` |
| `status` | `fetched` (مؤقتًا) |
| `title` | `Guide A` (بتتحدّث من `extract_page`) |
| `fetched_at` | `2026-11-05 10:00 UTC` |
| `raw_object_key` | `docs.example.org/<hash[0:2]>/<hash>.bin` أو `.html` حسب الـ content-type (الدالة `extension_for`) |
| `pipeline_version` | `p1` (إعداد الاختبار) |

### بعد `UPDATE documents SET language, quality_ok...`

نفس الصف:

| عمود | قيمة |
|---|---|
| `language` | `en` |
| `quality_ok` | `true` |
| `quality_reasons` | `{}` |
| `status` | `embedded` |

وصفحة اترفضت بتاخد `status = 'cleaned'` وـ `quality_ok = false` ومعاها `quality_reasons` (مثال من الاختبار: `["injection"]`).

### بعد `INSERT INTO active_config` (لو أول مرة)

`knowledge.active_config`: صف واحد بس (`id = true`) فيه `chunk_config_hash` و`embedding_version`. من غيره الـ views بترجّع **صفر صفوف**.

### بعد `_insert_chunks`

`knowledge.chunks` (3 صفوف):

| عمود | مثال |
|---|---|
| `chunk_id` | `docs.example.org-<8 hex من sha256(url)>-<8 hex من sha256(text)>` |
| `chunk_index` | 0 و1 و2 |
| `text` | `alpha one` ... |
| `word_count` | 2 أو 2 أو 2 (عدد الكلمات في الفقرة) |
| `content_hash` | sha256 للنص |
| `chunk_config` | `{"size": 123, "overlap": 17, "splitter": "sentence", "pipeline_version": "p1", "extract_fingerprint": "<64 hex>"}` (قيم الـ fake config في الاختبار. الـ default الحقيقي عند AI: 180 و40) |
| `chunk_config_hash` | sha256 بتاع `chunk_config` كـ JSON مرتب |

`knowledge.embeddings` (3 صفوف، صف لكل chunk):

| عمود | قيمة |
|---|---|
| `embedding` | `vector(384)` طوله 1 |
| `embedding_model` | `local/BAAI/bge-small-en-v1.5` |
| `embedding_version` | `rev-1` في الاختبار. الحقيقي: `Qdrant/bge-small-en-v1.5-onnx-Q@aa8f8b06...#model_optimized.onnx:sha256=51f1bd0a...` |
| `domains` | `{technology/ai}` (منقولة من `source_domains`) |

### بعد الـ COMMIT

- `documents.clean_object_key` = `<document_id>/<extract_fingerprint>.txt` (النص النضيف اترفع).
- الـ view `knowledge_chunks` بترجّع **3 صفوف** فيها `source_url = https://docs.example.org/guide` و`title = Guide A`.

الاختبار نفسه بيتأكد من الحاجات دي: `count(*) FROM knowledge.chunks == 3` و`count(*) FROM knowledge.embeddings == 3` وأن الـ view فيها 3 صفوف.

## لو الصفحة اتجابت تاني؟

- **نفس المحتوى**: الـ pipeline بيرجّع `status = "unchanged"` ومابيعملش extract ولا embed ولا رفع تاني. اختبار: `test_running_twice_on_the_same_content_changes_nothing`.
- **محتوى مختلف (B: فقرتين "bravo one" و"bravo two")**: صف document جديد `is_current = true`، والقديم `is_current = false`، وchunks القديم بتتمسح **في نفس الترانزاكشن**. اختبار: `test_a_new_version_replaces_the_old_chunks_in_the_same_run`.
- **رجع المحتوى القديم (A → B → A)**: الصف القديم بيرجع `is_current`، مش بيتعمل صف جديد. التفاصيل في `04-pipeline.md`.
