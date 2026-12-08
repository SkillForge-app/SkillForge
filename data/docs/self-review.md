# مراجعة ذاتية لفرع `Data-Engineering` (PR #32)، 21 نوفمبر 2026

**إيه ده:** قراءة صعبة للكود زي مراجع متشدد. **قراءة بس: ما عدّلتش أي كود.** الـ docs اللي فيها تناقض مكتوبة هنا ومش متصلّحة (التصليح قرارك).
**اللي اتقرا:** `git diff origin/main...HEAD` في `data/`: 75 ملف، +6,472 سطر و-152، و45 commit (مش "حوالي 40 ملف و24 commit" زي ما مكتوب في `p4-progress.md`، شوف النقطة 12). قريت بالكامل: `pipeline/process.py` و`store.py` و`urls.py` و`dedup.py` و`cache.py` و`freshness.py` و`crawler/*` و`licensing.py` و`corpus/*` و`monitoring/checks.py` و`provenance.py` و`storage/retention.py` و`storage/jobs.py` و`adapters/ai.py` و`pipeline/config.py` و`db/schema-draft.sql` و`db/knowledge_views.sql`. **ما قريتش بتفصيل:** `storage/s3.py` و`storage/memory.py` و`monitoring/alerts.py` و`monitoring/runner.py` و`scripts/restore_drill.py` و`bench/*` وأغلب ملفات الاختبارات (قريت أسماءها وأجزاء منها).
**الثقة:** "عالية" = شفت الكود وجرّبت السلوك أو واضح منه. "متوسطة" = مستنتج من القراءة ومحتاج اختبار. وفي النقطتين 2 و3 جرّبت `urllib.robotparser` على Python 3.11.9 بـ `python -I -c` من غير ما أكتب أي ملف.

## ملخص سريع

| # | الخطورة | موضوع |
|---|---|---|
| 1 | عالية | `embeddings.domains` بتفضل قديمة لو نفس الصفحة اتطلبت لـ domain جديد، والـ docs بتقول العكس |
| 2 | عالية | `robots.txt`: wildcard `*` و`$` ومبدأ "أطول match يكسب" مش مدعومين → ممكن نجيب URL ممنوع |
| 3 | عالية | robots.txt أكبر من 512KB بيتفسّر "فاضي" = كل حاجة مسموحة |
| 4 | عالية | الـ `ValidatorStore` بتتحدّث قبل ما الـ pipeline ينجح → صفحة فشلت معالجتها ما بتتعادش |
| 5 | عالية | الـ corpus بيمسح (`_withdraw`) ملفات متخزنة لو GitHub رجّع `None` للترخيص (ممكن يكون خطأ مؤقت) |
| 6 | متوسطة | الـ corpus بيكتب `raw_object_key` في الداتابيز قبل ما يرفع الملف (عكس قاعدة object storage) |
| 7 | متوسطة | `PINNED_EMBEDDING` منسوخة يدويًا من `models.yaml`، والـ test الوحيد اللي بيلقط الاختلاف `ai_real` (مش بيشتغل في الـ CI) |
| 8 | متوسطة | تعليق في `schema-draft.sql` بيقول إن chunks النسخة القديمة لسه موجودة، والكود بيمسحها |
| 9 | متوسطة | `_remove_superseded` بيمسح chunks النسخة القديمة حتى لو الجديدة اتعملت بـ config مش active (وقت rebuild) |
| 10 | متوسطة | JSON-LD: لو فيه أكتر من block في الصفحة الترخيص مابيتلقاش |
| 11 | متوسطة | التواقيع (MinHash) في فهرس الذاكرة لكل process: worker تاني ما بيشوفش إضافاتك |
| 12 | متوسطة | docs قديمة: `p4-progress.md` و`p5-plan.md` (ثلاث أماكن على الأقل) |
| 13 | منخفضة | عدّاد `pages_fetched` بيعدّ كمان الصفحات "unchanged" فنسبة التكرار بتتخفض |
| 14 | منخفضة | إملاء متضارب: `license` و`licence`، و`normalize_url` و`normalise_url` |
| 15 | منخفضة | باقي النقاط الصغيرة (تفاصيل تحت) |

---

## 1. `embeddings.domains` قديمة لو نفس الصفحة اتطلبت لـ domain جديد (الأخطر)

- **المكان:** `skillforge_data/pipeline/process.py:122` (`set_source_domains`) و`:126-131` (مسار "unchanged") و`:288-293` (`_insert_chunks` بتنسخ الـ domains وقت الـ embed بس). و`store.py:54-62` (`set_source_domains` بتضيف بـ `ON CONFLICT DO NOTHING`). والتناقض مع `docs/data-architecture.md:388-389`.
- **المشكلة:** الـ docs بتقول: "When `source_domains` of a source changes, the pipeline updates `embeddings.domains` for that source's chunks in the same transaction". **الكود مابيعملش كده.** `set_source_domains` بتضيف الـ domain الجديد في `source_domains`، لكن لو المحتوى زي ما هو فالمسار بيرجع `unchanged` من غير ما يلمس `embeddings.domains`. وكمان الـ docs بتقول إن DE-11 هيعمل check "أي embedding `domains` بتاعه مختلف عن `source_domains` بتاعت الـ source = فشل" (`data-architecture.md:390-391`): **الـ check ده مش موجود** في `monitoring/checks.py` (الـ 7 checks مفيهمش ده)، ومفيش اختبار لتغيير الـ domains (`tests/test_pipeline.py` بس عنده `domains=()` كحالة خطأ).
- **سيناريو:** domain `technology/ai` طلب `https://x.org/guide`. بعدين طلب تاني على domain `data/analytics` لنفس الـ URL والمحتوى ما اتغيرش. الـ cache (`cache.py`) بيحسب `source_domains` فيشوف `data/analytics` "مغطّى" ويقرر `reuse`. لكن AI بتفلتر بـ `embeddings.domains` (فيه `technology/ai` بس) فمش هتلاقي الـ passages دي لـ `data/analytics`. **الـ cache بيقول "عندي" والـ retrieval بيرجّع فاضي.**
- **التصليح:** في `_process` (ومسار unchanged كمان) بعد `set_source_domains`: `UPDATE knowledge.embeddings e SET domains = <المجموعة المرتبة من source_domains> FROM knowledge.chunks c JOIN knowledge.documents d ... WHERE d.source_id = %s` في نفس الترانزاكشن. وإضافة check في `monitoring/checks.py` وأربع اختبارات (domain اتضاف، domain اتشال، unchanged، الـ check نفسه). لو القرار إن الـ domains لا تتغير: عدّل الـ docs.
- **الثقة:** عالية (قريت المسارين). التأثير على الـ retrieval عالي لو الـ domain ممكن يتغير بعد الـ crawl الأول.

## 2. robots.txt: الـ wildcard وترتيب الـ Allow/Disallow

- **المكان:** `skillforge_data/crawler/robots.py:69` (`RobotFileParser().parse`) و`:85` (`can_fetch`).
- **المشكلة:** استخدمنا `urllib.robotparser` بتاع Python. جرّبته على Python 3.11.9:
  - `Disallow: /*.pdf$` ← `can_fetch(..., "https://x.org/a/file.pdf")` رجّع **`True`** (المفروض ممنوع). الـ `*` والـ `$` (اللي RFC 9309 بيدعمهم) مش مفهومين.
  - ملف فيه `Allow: /` قبل `Disallow: /secret/` ← `/secret/x` رجّع **`True`**. الـ RFC بيقول "أطول match (الأكثر تحديدًا) يكسب"، والـ parser ده بياخد **أول** قاعدة تطابق بالترتيب.
- **ليه مهم:** شرط DE-04 الأساسي "disallowed URLs never fetched (tested)". الاختبارات اللي عندنا مفيهاش wildcard ولا ترتيب. موقع بيمنع `/*.pdf$` أو بيحط `Allow: /` الأول هنزحف عليه غلط.
- **التصليح:** parser بتاعنا (نسخة صغيرة تطبّق RFC 9309: longest match و`*` و`$`)، أو مكتبة تدعمهم، مع اختبارات للحالتين. ولحد ما يتصلّح: اكتب الحد ده في الـ docs.
- **الثقة:** عالية (اتجرّب).

## 3. robots.txt أكبر من 512KB = "كل حاجة مسموحة"

- **المكان:** `skillforge_data/crawler/fetcher.py:147`.
- **المشكلة:** `text = response.text if status == 200 and len(response.content) <= 512 * 1024 else ""`. لو الملف أكبر من 512KB النص بيبقى `""` والـ status لسه 200، فـ `robots.py:69` بيعمل `parse([])` = **مفيش قواعد = كل حاجة مسموحة**. الـ RFC 9309 بيقول يتقري أول 500KiB على الأقل ويتجاهل الباقي، مش يتجاهل الملف كله. كمان `response.content` بيحمّل الملف كله في الذاكرة قبل الفحص (مفيش stream).
- **التصليح:** اقطع النص عند أول 512KiB (مش `""`)، واقرا بـ stream بحد أقصى. اختبار: ملف 600KB فيه `Disallow: /` في أوله.
- **الثقة:** عالية.

## 4. الـ validators (ETag) بتتحدّث قبل ما المعالجة تنجح

- **المكان:** `skillforge_data/crawler/run.py:182` (`self._validators.replace(...)`) قبل `on_page` اللي بعده.
- **المشكلة:** القاعدة المكتوبة "تتحدّث بعد 200 ناجح". لكن "ناجح" هنا = الـ fetch نجح، مش الـ pipeline. لو `process_document` رجّع `failed` (مثلًا `extract_page` فشل أو الـ vector غلط): الـ validators اتخزّنت. في الـ crawl الجاي بنبعت `If-None-Match`، السيرفر يرد 304، فبنحسبها `unchanged` ونعدّي. **الصفحة اللي فشلت ما بتتعاد أبدًا** طول ما محتواها ما اتغيرش (طول عمر الـ process، لأن الـ store في الذاكرة).
- **التصليح:** حدّث الـ validators بعد ما `on_page` يرجّع حالة مش `failed`. اختبار: handler بيرجّع `failed` في الـ crawl الأول ← الـ crawl التاني لازم يبعت من غير `If-None-Match`.
- **الثقة:** عالية في الكود (متأكد من الترتيب)، والتأثير مقيّد بكون الـ store في الذاكرة.

## 5. الـ corpus بيمسح بيانات من غير guard لما GitHub يرجّع `None`

- **المكان:** `skillforge_data/corpus/collector.py:94-103` (`_handle`) و`:133-140` (`_withdraw`). و`corpus/github.py:27-29`.
- **المشكلة:** `repo_licence` بترجّع `None` "when it has none **or does not know**". `_handle` بيعامل `None` كـ `unknown` ← مرفوض ← `_withdraw(hit.url)` بيعمل `DELETE FROM knowledge.sources WHERE url = ... AND source_type = 'skill_md'` (والـ documents بتروح بالـ cascade). **أي خطأ مؤقت أو rate limit أو تأخر من GitHub (لو الـ client الحقيقي رجّع `None` بدل ما يرمي exception) هيمسح ملفات اتخزنت كويس.** مفيش guard (مثلًا: ما تمسحش إلا لو الرفض بسبب ترخيص **معروف** ومحظور، مش بسبب `None`).
- **التصليح:** `repo_licence` ترمي exception لو ما عرفتش (وتفرّق بين "مفيش ترخيص" و"مش عارف")؛ و`_withdraw` بس لما الترخيص معروف ومرفوض بعد قراءتين متتاليتين أو بتأكيد. اختبار بـ fake client بيرجّع `None` لملف متخزن ← لازم ما يتمسحش.
- **الثقة:** متوسطة-عالية (الـ client الحقيقي لسه ما اتكتبش، فالخطر في العقد نفسه).

## 6. الـ corpus بيكتب المفتاح في الداتابيز قبل رفع الملف

- **المكان:** `corpus/collector.py:113-125`: `record_document_version(... key)` جوه الترانزاكشن، وبعدها `self._storage.put(...)`.
- **المشكلة:** `docs/object-storage.md` بيقول: ارفع الملف **الأول** وبعدين الداتابيز، عشان ما يبقاش فيه صف بيشاور على ملف مش موجود. هنا العكس. لو `put` فشل، الصف متكوميت وبيشاور على ملف مش موجود، والـ exception بتتحسب `failed` والمفتاح فضل. `reconcile_raw` (في `jobs.py:56-70`) بيصلّحه بعدين (بيمسح المفتاح)، فالضرر مؤقت، لكنه مخالف للقاعدة المكتوبة.
- **التصليح:** اعمل `put` قبل الترانزاكشن (المفتاح content-addressed فآمن).
- **الثقة:** عالية في الترتيب، التأثير صغير بسبب `reconcile_raw`.

## 7. `PINNED_EMBEDDING` منسوخة يدويًا

- **المكان:** `skillforge_data/adapters/ai.py:43-56`.
- **المشكلة:** القيم (repo وrevision `aa8f8b06...` وfile وsha256) متكتوبة عندنا ومنسوخة من `ai/core/llm/models.yaml`. لو AI غيّرت الموديل، الـ pipeline هيكتب `embedding_version` القديم على vectors من موديل جديد (provenance غلط، و`active_config` مش هتتغير). الاختبار اللي بيلقط الاختلاف هو `test_embedding_version_matches_models_yaml` وده `ai_real`: **مش في الـ CI الافتراضي** (وJob الـ `ai_real` الاختياري لسه DevOps هيعمله).
- **التصليح:** في الـ pipeline، قارن وقت التشغيل مع `embedding_version_from_ai()` (لو AI متسطّبة) وارمي خطأ لو اختلفوا، أو خلّي الـ CI job الاختياري required بمجرد ما يتعمل.
- **الثقة:** متوسطة (التأثير بيحصل بس لما AI تغيّر الموديل).

## 8. تعليق قديم في `db/schema-draft.sql`

- **المكان:** `db/schema-draft.sql:246-247` (تعليق `record_document_version`): "its chunks and embeddings are still there, so nothing is embedded twice."
- **المشكلة:** ده كان صح قبل قاعدة "امسح chunks النسخة القديمة لما الجديدة تتخزن". دلوقتي `process.py:296-315` (`_remove_superseded`) بيمسحها. الاختبار `test_a_b_a_processes_the_returning_version_again` بيثبت إنها بتتعمل من الأول (A بيرجع بـ 3 chunks جداد). **فالتعليق غلط.**
- **التصليح:** اشطب الجملة. **ما عدّلتش الملف** لأن `schema-draft.sql` ممنوع تتغيّر في الشغل ده؛ محتاجة commit منفصل بموافقتك (تعليق بس، من غير تغيير سلوك). وفي الـ PR هو ملف contract، فأي تعديل فيه بيرجّع Backend للمراجعة.
- **الثقة:** عالية.

## 9. `_remove_superseded` وقت rebuild بـ config جديد

- **المكان:** `pipeline/process.py:171` و`:296-315`.
- **المشكلة:** `_remove_superseded` بيمسح chunks **كل** النسخ القديمة للـ source بغض النظر عن الـ config. لو صفحة اتغيّرت أثناء rebuild بـ config Y (مش `active_config` الحالي X)، النسخة الجديدة بتتعمل بـ Y بس، وchunks النسخة القديمة (بـ X، اللي الـ views بتعرضها) بتتمسح ← **الصفحة بتختفي من الـ retrieval لحد ما `active_config` يتبدّل.** مفيش rebuild job لسه، فده افتراضي. `ProcessResult.active` بتنبّه بس.
- **التصليح:** ما تمسحش chunks النسخة القديمة لـ config هو الـ active إلا لو الجديدة بنفس الـ config؛ أو اكتب قرار "الصفحة بتختفي" في الـ docs.
- **الثقة:** متوسطة (سيناريو rebuild، مش متجرّب).

## 10. JSON-LD: أكتر من block بيبوّظ قراءة الترخيص

- **المكان:** `crawler/license.py:72` و`:88-89` و`:94`.
- **المشكلة:** `handle_data` بيجمّع نص **كل** `<script type="application/ld+json">` في قايمة واحدة وبعدين `json.loads("".join(...))`. جرّبت: block واحد صح، لكن اتنين ملصوقين = `Extra data` ← `ValueError` ← مفيش ترخيص (يرجع `unknown`). صفحات كتير فيها أكتر من JSON-LD.
- **الأثر:** الاتجاه آمن (بنقع على `unknown`، مش ترخيص غلط)، لكن بنضيّع تراخيص صحيحة.
- **التصليح:** اجمع نص كل block لوحده وقراه لوحده (قايمة من النصوص). اختبار بصفحة فيها block للـ breadcrumbs وblock فيه `license`.
- **الثقة:** عالية.
- **ملحوظة مرتبطة (منخفضة):** `<a rel="license">` بتتقري من أي مكان في الصفحة (حتى محتوى المستخدمين أو footer قالب الموقع)، وأول واحد معروف بيكسب. ده قرار تصميم مكتوب، لكن ممكن ينسب ترخيص الموقع لمحتوى طرف تالت. **غير متأكد** لو ده مشكلة عملية.

## 11. فهرس MinHash في ذاكرة كل process

- **المكان:** `dedup.py:98-102` (`DuplicateFinder`)، و`load` في `:104-113`.
- **المشكلة:** الفهرس بيتبني مرة (`load`) وبعدين بيتحدّث بس بإضافات الـ process نفسه. لو شغّلنا أكتر من worker، كل واحد مش شايف مستندات التاني، فبيفوّت تكرار (false negative: صفحتين نسخة من بعض بيفضلوا ظاهرين). مش بيعمل علامة غلط لأن الداتابيز بتقرر، لكنه بيخفّض الجودة.
- **التصليح:** `load` دوري أو قبل كل crawl، أو بحث في الداتابيز بدل الذاكرة. واكتب الحد في `data-architecture.md`.
- **الثقة:** متوسطة (مبني على إن الـ workers هتتعدد، ده لسه ما اتقررش).

## 12. docs قديمة أو متناقضة

- **`docs/p4-progress.md:5`:** "about 40 files, 3,000 added lines, 24 commits". الحقيقي دلوقتي (`git diff origin/main...HEAD` في `data/` و`git log origin/main..HEAD`): **75 ملف، +6,472 سطر، 45 commit**. وفي نفس القسم: "7 tests marked `ai_real` ... never run against the real AI code" ← **اتشغلوا (7 passed)** (شوف `p6-progress.md`). و"Status: 16 November" و"228 passed" أرقام تاريخية. **التصليح:** حدّث القسم الأول بس (هو اللي المراجع بيبدأ منه).
- **`docs/p5-plan.md`:** فيها قسم "Status of 21 November" لكن جدول "The state of each task" ورقم 4 و10 في "Differences from the PDF" لسه بيقولوا "DE-10 not started" و"the collector: nothing talks to GitHub... (the next batch)" و"DE-13 not enforced" و"no drill": **متناقضين مع القسم اللي فوقهم** (اللي اتنفذ في جولة 17 نوفمبر). **التصليح:** حدّث الصفوف أو احذف عمود "Our real state" القديم.
- **`docs/data-architecture.md:380-391`** (نقطة 1) و**`:680-683`** (جدول الـ retention): صفوف "inactive chunk config 30 days" و"sources 12 months" و"logs 90 days" مكتوبة كقواعد لكن **مفيش job بينفّذها** (بس الصفين الأولين مكتوب فيهم "Enforced"). العنوان بيقول "the rest is PROPOSED" فمش تناقض صريح، بس يستاهل عمود "enforced: yes/no" واضح.
- **PR #32 body:** بيقول 321 passed. دلوقتي محليًا 338 (بعد DE-10)، **بس الـ commits دي ما اتدفعتش** فمفيش تناقض لحد الـ push.
- **`data/CLAUDE.md`:** الـ Stack بيذكر Playwright وRedis. Playwright مش مكتوب (فقط الـ interface)، وما لقيتش أي استخدام لـ Redis في الكود (`grep -ri redis` ما رجّعش غير كلمة "Redistribution" في اختبارات الترخيص). **غير متأكد** لو Redis للمستقبل أو للـ compose بس.
- **الثقة:** عالية.

## 13. عدّادات `crawl_runs` وحساب نسبة التكرار

- **المكان:** `crawler/run.py` (`pages_fetched` بيتزوّد، وبعدها لو `unchanged` بيتزوّد `pages_unchanged` كمان) و`dedup.py:191-198` (`duplicate_rate = pages_duplicate / pages_fetched`).
- **المشكلة:** صفحة جت 200 ثم اتبيّن إنها unchanged بتتحسب في **العدّادين**. فمجموع العدّادات أكبر من عدد الصفحات الحقيقي، والمقام في `duplicate_rate` فيه صفحات "unchanged" فبتطلع النسبة أقل من الحقيقة في الـ re-crawl. مكتوب في docstring إن `pages_fetched` = "a body was downloaded"، فده قرار، بس الـ DE-07 "duplicate rate per crawl" المفروض يتحسب على صفحات جديدة أو متغيّرة. **غير متأكد** هل ده المقصود.
- **التصليح:** عرّف المقام في الـ docs أو غيّره لـ `fetched - unchanged`.
- **الثقة:** متوسطة.

## 14. أسماء متضاربة

- **`license` (أمريكي) و`licence` (بريطاني):** `crawler/license.py` و`detect_license` و`LicenseInfo` و`to_spdx` و`DB: license` ضد `licensing.py` (`check_skill_file_licence` و`WEB_LICENCE_LABELS` و`normalise_licence` و`register_skill_file(... licence)`) وكلمة `licence` في الـ docs. في الاستدعاء `source_fields.update(license=...)` جنب `check_skill_file_licence(licence)` في نفس الشغل. بيسبب أخطاء إملاء عند الاستخدام.
- **`normalize_url` في `data-architecture.md:6` و`:188`** (عنوان قسم) مقابل `normalise_url` في الكود وعند AI.
- **`host` و`host_key`:** مقصود ومكتوب في `urls.py` (الـ column من غير port والـ key فيه)، لكن لسه سؤال مفتوح في `p4-progress.md`.
- **الثقة:** عالية. **التصليح:** اختار إملاء واحد للأسماء الجديدة (الأفضل `license` لأنه اسم العمود)، وسيب القديم.

## 15. نقاط صغيرة

- `crawler/fetcher.py:47-53`: `FetchConfig.as_dict()` (اللي بيتكتب في `crawl_runs.config`) **مش فيه `max_wait`**، مع إنه بيغيّر السلوك (الـ Retry-After الطويل بيفشّل الصفحة). التشغيلة مش قابلة للتكرار من الـ config المسجّل. *ثقة عالية.*
- `fetcher.py:161`: `denylist` بتقارن `parts.hostname.lower() in denylist`، لكن عناصر الـ denylist نفسها مش بتتحوّل لحروف صغيرة. `FetchConfig(denylist=frozenset({"Bad.Example"}))` ما يمنعش. *ثقة عالية، تأثير صغير.*
- `fetcher.py:248-249`: أي 200 بيتقبل مهما كان الـ content-type (صورة، PDF). الـ raw بيترفع (`process.py:132-139`) قبل `extract_page`، فملف 20MB ثنائي بيترفع وبعدين `extract` بيفشل ويبقى orphan لحد الـ sweep. *ثقة متوسطة.*
- `cache.py:74` (`_DOMAIN_FILTER`): `LIKE %(domain)s || '/%%'`: لو الـ domain فيه `_` أو `%` بيتحوّلوا لـ wildcard. المفردات الحالية بـ `-` فمفيش مشكلة. نفس الشكل عند AI. *ثقة منخفضة.*
- `provenance.py:101-111`: `check_provenance(conn, storage)` بيقرا **كل** الملفات الخام ويعمل sha256 لكل واحد، فلو اتشغّل كـ check يومي على بيانات كبيرة هيبقى تقيل. *ثقة عالية في السلوك، التأثير لما الحجم يكبر.*
- `storage/jobs.py:38`: `expire_raw` بيعمل `list` لكل الـ raw bucket كل يوم (O(N)). *تقدير حجم مش مقاس.*
- `tests/test_licensing.py:3`: بيستورد fixtures (`crawl`, `site`) من `test_crawler.py` بـ `# noqa: F401` و`# noqa: F811` في سطر 157؛ اتصال خفي بين ملفين اختبار. الأنظف نقلهم لـ `conftest.py`. *ثقة عالية.*
- `adapters/ai.py` (`default_extract_config`): `model_copy(update=...)` في pydantic **مابيعملش validation** للقيم. الـ hashes tuple من `str` فبسيط، لكن لو بعتنا نوع غلط هيعدّي. *ثقة متوسطة.*

## اللي فحصته وطلع سليم (عشان ما تتعبش تاني)

- **`retention.delete_superseded_documents`:** الشروط متكررة في الـ WHERE الخارجي (حل الـ race اتثبّت باختبار بـ connection اتنين). `_delete_unreferenced` بيتحقق إن مفيش صف تاني بيشاور على المفتاح (المفتاح الخام ممكن يتشارك). لا مسح بدون guard.
- **`crawl_runs` delete:** `status <> 'running'`، والـ FK `ON DELETE SET NULL`، فمفيش مستند بيتمسح.
- **`store.bump_crawl_run`:** الـ f-string للعدّاد محمي بقايمة `CRAWL_COUNTERS` (مفيش SQL injection).
- **`record_document_version`:** الحالات التلاتة وقفل `pg_advisory_xact_lock` سليمين، وفهرس `documents_one_current_idx` بيضمن نسخة حالية واحدة.
- **`upsert_source`:** الترخيص المعروف ما بيتمسحش بـ `unknown` وعلم robots ما بيتمسحش بـ NULL.
- **`datasets/loader.py`:** بيقرا كل ملف مرة وبيحسب hash نفس الـ bytes اللي بيحللها، وبيرفض المسارات الخطرة.

## ترتيب الإصلاح اللي أقترحه

1. النقطة 1 (domains)، 2 و3 (robots)، 4 (validators)، 5 (corpus): كلهم أخطاء سلوك. كل واحدة اختبار + إصلاح صغير.
2. النقطة 12 (docs القديمة) لأنها أول حاجة المراجع هيقراها.
3. 7 و9 و11 قرارات تصميم محتاجة رأي AI/DevOps.
4. الباقي تحسينات.
