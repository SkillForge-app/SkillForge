# 02 - الداتابيز: الجداول والـ views والـ CHECK ولماذا

الملف الحقيقي: `data/db/schema-draft.sql` (316 سطر) و`data/db/knowledge_views.sql` (91 سطر). كله جوه schema اسمها `knowledge`، عشان ما يتلخبطش مع جداول Backend.

## أساسيات Postgres في 5 سطور (لو لسه بتتعلم)

- **Schema** = فولدر للجداول. `knowledge.documents` = جدول `documents` جوه الـ schema `knowledge`.
- **PRIMARY KEY** = المفتاح الفريد للصف. **FOREIGN KEY** (`REFERENCES`) = العمود لازم يشاور على صف موجود.
- **CHECK** = قاعدة بتترفض أي صف يخالفها. دي أقوى من أي كود في التطبيق لأن الداتابيز نفسها بتمنع الغلط.
- **View** = استعلام محفوظ بتتعامل معاه كأنه جدول (مابيخزنش بيانات).
- **Transaction** = مجموعة أوامر يا بتنجح كلها يا بتتلغي كلها.

## خريطة الجداول

```
sources  1 --- * source_domains
   |
   1
   |
   *
documents ---> crawl_runs (crawl_run_id، ON DELETE SET NULL)
   |
   1
   |
   *
chunks  1 --- * embeddings
active_config (صف واحد بس)
```

### `sources`: الـ URL اللي مسموح نعرفه

| عمود | معناه |
|---|---|
| `url` (UNIQUE) | الـ URL المطبّع (canonical). CHECK إنه `http(s)://...` (إلا `repo_file`) |
| `host` | الـ host بحروف صغيرة (للـ rate limit والـ robots) |
| `source_type` | `web_page` أو `skill_md` أو `repo_file` |
| `license`, `license_source` | آخر ترخيص معروف (SPDX id أو `unknown`) وإزاي عرفناه: `page` أو `repo` أو `manual` أو `unknown` |
| `robots_allowed`, `robots_checked_at` | نتيجة robots.txt (NULL = لسه ما اتفحصش، أو ممكن كمان "القواعد مش معروفة": `robots.txt` ما قدرناش نقراه) |

### `source_domains`: الصفحة دي اتجمعت لأنهي skill domain

مثال: `technology/ai`. المفتاح `(source_id, skill_domain)`. صفحة واحدة ممكن تخدم أكتر من domain. بنستخدم فهرس `text_pattern_ops` عشان بحث البادئة `LIKE 'technology/%'` يشتغل.

### `crawl_runs`: كل تشغيلة للـ crawler

`status` من أربعة: `running` و`succeeded` و`partial` و`failed`. وعدّادات: `pages_fetched` و`pages_unchanged` و`pages_duplicate` و`pages_blocked` و`pages_failed`. من هنا بنطلّع نسبة التكرار لكل crawl (DE-07) وتنبيهات التشغيلات الفاشلة والفاضية (DE-11).

### `documents`: محتوى مختلف واحد جاي من source

أهم الأعمدة:

| عمود | معناه وليه |
|---|---|
| `content_hash` | sha256 للـ bytes الخام. **ليه:** نعرف لو الصفحة اتغيرت من غير ما نقارن نصوص. UNIQUE مع `source_id` → إعادة تشغيل الـ crawler على محتوى مطابق ما تدخلش حاجة. |
| `is_current` | النسخة الحالية للـ source. فهرس unique جزئي `documents_one_current_idx ... WHERE is_current` → **مستحيل** يبقى فيه أكتر من نسخة حالية للـ source. **ليه:** الـ views بتعرض النسخة الحالية بس. |
| `quality_ok`, `quality_reasons` | حكم AI على الصفحة (مثلًا `paywall_or_login` أو `injection`). CHECK: لو `quality_ok = false` لازم فيه سبب واحد على الأقل. صفحة مرفوضة بتحتفظ بصفها وسببها، لكن من غير chunks. |
| `screening` | نتيجة فحص الـ prompt-injection من AI، متخزنة زي ما رجعت (jsonb) |
| `minhash` | توقيع MinHash (bytea) للكشف عن التكرار القريب (DE-07) |
| `duplicate_of` | لو الصفحة نسخة من document تاني: يشاور عليه. CHECK إنه مش بيشاور على نفسه |
| `status` | `fetched` ← `cleaned` ← `chunked` ← `embedded` أو `failed` |
| `raw_object_key`, `raw_deleted_at` | مفتاح الـ HTML الخام في object storage. بيتمسح بعد 30 يوم |
| `clean_object_key`, `clean_deleted_at` | النص النضيف. **ليه `clean_deleted_at`:** النص النضيف بيفضل لحد ما نسخة جديدة تحل محله. وقتها بنكتب `clean_deleted_at` في الداتابيز **الأول** وبعدين نمسح الملف، فمفيش صف يشاور على ملف مش موجود. |
| `title` | CHECK: مش فاضي وأقل من أو يساوي 200 حرف. الصفحة من غير عنوان صالح = فشل، مش عنوان بديل. |
| `language` | ISO 639-1. V1 بيقبل `en` بس |

### `chunks`: الفقرات

| عمود | معناه |
|---|---|
| `chunk_id` | id بتاع AI: `<host>-<sha256(url)[:8]>-<sha256(text)[:8]>`. ده اللي بيستخدمه الاستشهاد (citation)، مش `id` الداخلي. نفس النص على نفس الصفحة = نفس الـ id في كل crawl. |
| `text` | CHECK: أقل من أو يساوي 2000 حرف |
| `chunk_config` (jsonb) و`chunk_config_hash` | الإعدادات اللي اتعمل بيها التقطيع. التفاصيل تحت |
| قيود UNIQUE | `(document_id, chunk_index, chunk_config_hash)` و`(document_id, chunk_config_hash, chunk_id)` |

### `embeddings`: vector لكل chunk

- `embedding vector(384)`. **ليه 384:** الموديل `BAAI/bge-small-en-v1.5` (أكدته AI).
- `embedding_model` CHECK يساوي بالظبط `local/BAAI/bge-small-en-v1.5`.
- CHECK `embeddings_unit_norm`: `abs(vector_norm(embedding) - 1) < 0.001`. **ليه:** البحث cosine، والـ vectors لازم تبقى طولها 1.
- `domains text[]` منقولة من `source_domains` وقت الـ embed. **ليه:** عشان فلتر الـ domain والبحث بالـ vector يلمسوا جدول واحد.
- فهرسين: HNSW (`m = 16`, `ef_construction = 64`, cosine) وGIN على `domains`.

### `active_config`: صف واحد بس

`id boolean PRIMARY KEY CHECK (id)` → مستحيل يبقى فيه أكتر من صف. فيه `chunk_config_hash` و`embedding_version`. الـ views بتعرض **المجموعة النشطة بس**. **ليه:** وقت إعادة بناء (rebuild) ممكن يبقى فيه مجموعتين chunks جنب بعض، ومش عايزين نفس النص يظهر مرتين.

## الـ CHECK على `chunk_config` (`is_valid_chunk_config`)

بالظبط **5 مفاتيح مطلوبة**:

```json
{"size": 123, "overlap": 17, "splitter": "sentence",
 "pipeline_version": "p1", "extract_fingerprint": "<64 hex>"}
```

- `size` و`overlap` أرقام (**بالكلمات**، مش حروف ولا tokens: `target_words` و`overlap_words` من AI).
- `splitter` و`pipeline_version` نصوص.
- `extract_fingerprint` = 64 حرف hex. هو sha256 لكل إعدادات الاستخراج ماعدا `site_boilerplate`.

**ليه `extract_fingerprint` إجباري؟** هو هوية إعدادات الاستخراج الحقيقية. لو AI غيّرت إعدادات الاستخراج بيتغير الـ fingerprint ← `chunk_config_hash` مختلف ← مجموعة chunks جديدة جنب القديمة بدل ما نحط chunks مختلفة فوق بعض. الـ default عند AI: `f33bf1b5...5483`.

**تغيير نوفمبر 2026 (محتاج Backend يعرفه):** كان المفتاح الخامس اختياري وبقى إجباري. أي chunks أقدم من 4 نوفمبر هتتمسح، والـ volume المحلي لازم يتصفّر (`docker compose down -v` ثم `up -d`) لأن `compose.yaml` بيطبّق الـ schema أول مرة بس.

## الـ views الثلاثة (العقد مع AI)

الملف: `db/knowledge_views.sql`. **أي تغيير فيه محتاج موافقة AI.**

| View | ليه | بيعرض إيه |
|---|---|---|
| `chunk_provenance` | أي chunk قديم أو جديد يتتبّع | 14 عمود: `chunk_id`, `chunk_uuid`, `chunk_hash`, `document_id`, `document_hash`, `source_id`, `url`, `host`, `retrieved_at`, `license`, **`crawl_run_id`, `page_title`, `pipeline_version`, `chunk_config_hash`** (الأربعة الأخيرة اتضافت في آخر الـ view) |
| `retrievable_chunks` | اللي الـ retrieval API يرجّعه | النسخة الحالية فقط، `quality_ok`، مش `duplicate_of`، والمجموعة النشطة |
| `knowledge_chunks` | **AI بتقرا من هنا بس** (دور `skillforge_ai_reader`، READ ONLY) | `chunk_id, source_url, title, retrieved, text, section, concepts, content_hash, domains, embedding_model, embedding` |

شرط الظهور في `knowledge_chunks`: `d.is_current AND d.quality_ok AND d.duplicate_of IS NULL`، ومرتبط بـ `active_config` بنسخة الـ embedding ونسخة الـ chunk config.

**نتيجة عملية:** صفحة مرفوضة أو نسخة قديمة أو نسخة مكررة **مابتظهرش** لـ AI، حتى لو chunks بتاعتها لسه في الجدول.

## `record_document_version()`: الدالة اللي بتحافظ على "نسخة حالية واحدة"

بتتكلم عليها بالتفصيل في `04-pipeline.md`. باختصار: 3 حالات (نفس المحتوى / محتوى جديد / رجع محتوى قديم A→B→A)، وبتاخد `pg_advisory_xact_lock` على الـ source عشان عاملين (workers) اتنين ما يعملوش demote وinsert مع بعض.

## أمور مش متأكد منها / مش متطبقة

- الـ schema اسمها `schema-draft.sql` يعني **draft**: مفيش فولدر `migrations/` ولا `alembic/` جوه `data/` (مكتبة `alembic` موجودة في dependencies في `pyproject.toml` بس). `data/docs/data-architecture.md` بيقول "Migrations are DE's responsibility"، فالـ migrations الحقيقية لسه ماتكتبتش.
- schema `evaluation` و`analytics` مجرد **اقتراحات** في `docs/proposals/`، مش في الداتابيز.
