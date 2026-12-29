# 04 - الـ Pipeline: `process_document` والترانزاكشن الواحدة

الكود: `data/skillforge_data/pipeline/process.py` (356 سطر) و`config.py`. الدالة `process_document(conn, page, *, config, extract, embed, normalise_url, storage, dedup)` بتعالج **صفحة واحدة**. الاختبارات: `data/tests/test_pipeline.py` (20 اختبار على Postgres حقيقي).

## مفهوم الـ Transaction (لو لسه بتتعلم)

الترانزاكشن = `BEGIN ... COMMIT`. كل الأوامر جواها بتتنفذ كلها أو **ولا واحد**. لو حصل خطأ في النص بيحصل `ROLLBACK` والداتابيز بترجع كأن مفيش حاجة حصلت. في الكود: `with conn.transaction():`.

## الترتيب في `_process`، وليه

```
1) كل حاجة ممكن تفشل، قبل ما الداتابيز تتغيّر:
     normalise_url -> upsert_source -> هل اتعالجت قبل كده؟ (unchanged) -> رفع raw ->
     extract_page -> فحص العنوان والجودة -> إسقاط chunk_id المتكرر -> embed -> فحص الـ vectors
2) ترانزاكشن واحدة (with conn.transaction()):
     record_document_version  (النسخة الجديدة تبقى current والقديمة تتخفّى)
     UPDATE documents (language, quality, screening, status)
     INSERT active_config (لو مش موجود)
     DELETE chunks القديمة لنفس الـ config (لو إعادة محاولة)
     INSERT chunks + embeddings
     _remove_superseded: امسح chunks وembeddings النسخ القديمة + clean_deleted_at
     promote_duplicates + dedup.find (DE-07)
3) بعد الـ COMMIT:
     امسح ملفات النص النضيف القديمة، ارفع النص النضيف الجديد، اكتب clean_object_key
```

**ليه كل ده في ترانزاكشن واحدة؟** عشان **شرط Backend**: "الـ chunks القديمة تتمسح بس بعد ما الجديدة تتخزن، وفي نفس الترانزاكشن". وبكده الصفحة **فضلت ظاهرة** لحد ما المحتوى الجديد يبقى جاهز. لو أي خطوة فشلت: النسخة القديمة لسه `is_current` وبـ chunks بتاعتها. (الشرح في مقدمة `process.py` ووثيقة `docs/proposals/de-05-record-version.md`.)

**ليه الشغل اللي ممكن يفشل قبل الترانزاكشن؟** extract وembed بيستهلكوا وقت وممكن يفشلوا (شبكة، موديل). لو فشلوا بعد ما غيّرنا الداتابيز هنكون محتاجين نرجّع. أحسن ما نغيّرش حاجة إلا لما كل حاجة جاهزة.

**ليه رفع النص النضيف بعد الـ COMMIT؟** مفتاحه فيه `document_id`، و`document_id` ما بيتعرفش إلا بعد `record_document_version`. وبنكتب `clean_object_key` في الصف **بعد** ما الملف يتوجد، فمفيش صف بيشاور على ملف مش موجود. (ولو الرفع فشل بعد الـ COMMIT: **تحذير** في `ProcessResult.warnings`، مش فشل، لأن الداتابيز سليمة. اختبار: `test_a_storage_problem_after_the_commit_is_a_warning_not_a_failure`.)

## الحالة A → B → A

الدالة `knowledge.record_document_version()` (في `schema-draft.sql`) بتغطي 3 حالات:

| الحالة | الشرط | اللي بيحصل |
|---|---|---|
| 1 | نفس المحتوى والصف `is_current` | بس `fetched_at` واتحدّث |
| 2 | محتوى جديد | الحالي يتنزّل (`is_current = false`) والجديد يتضاف `is_current = true` |
| 3 | **محتوى قديم رجع (A→B→A)** | الحالي يتنزّل والصف **القديم A** يرجع `is_current = true` |

**ليه الحالة 3 مهمة؟** عشان `UNIQUE (source_id, content_hash)` بيخلّي الـ INSERT العادي يفشل (A موجود). ولو استخدمنا "insert أو تجاهل" كان B هيفضل current والصفحة بتقدّم A فعليًا. لو النص النضيف بتاع A اتمسح، الصف بيرجع `status = 'fetched'` عشان يتنضّف تاني، لكن chunks وembeddings بتاعت A لو لسه موجودة ما بتتعملش تاني.

مثال من الاختبار `test_a_b_a_processes_the_returning_version_again` (A: 3 فقرات، B: فقرتين):

```
run(A)  -> document1: is_current=true,  3 chunks
run(B)  -> document2: is_current=true,  2 chunks   | document1: is_current=false، chunks اتمسحت
run(A)  -> document1: is_current=true,  3 chunks   | document2: is_current=false، chunks اتمسحت
النهاية: documents = 2، منهم 1 current، chunks = 3، embeddings = 3
```

واتأكد الاختبار إن `third.document_id == first.document_id` ("the old row came back").

كمان الدالة بتاخد `pg_advisory_xact_lock(hashtextextended(source_id::text, 0))`: **كاتب واحد في كل مرة لكل source**، عشان workers اتنين ما يعملوش demote وinsert مع بعض.

## لو فشلت؟

- `process_document` **مابيرميش exception أبدًا**: بيلتقط أي خطأ، بيعمل `logger.exception`، وبيسجّل فشل في `crawl_runs.pages_failed` (مع نص الخطأ لو فيه run id)، وبيرجّع `ProcessResult(status="failed", error=...)`. ليه: صفحة واحدة وحشة ما توقّفش crawl كامل.
- فشل **قبل** الترانزاكشن (مثلًا vector مش طوله 1، أو العنوان فاضي): الداتابيز ما اتلمسّتش. اختبارات: `test_bad_vectors_are_refused_before_the_database_is_touched` و`test_a_page_without_a_usable_title_is_a_failure_and_stores_nothing`.
- فشل **جوه** الترانزاكشن (مثلًا خطأ داتابيز): `ROLLBACK` كامل، والنسخة القديمة لسه current وظاهرة. اختبار: `test_a_database_error_after_the_flip_rolls_everything_back`.
- الفشل المسجّل بـ run: `test_a_failed_run_leaves_the_old_content_untouched_and_is_recorded`.

## حالات خاصة

- **صفحة اترفضت بسبب `injection`** (`test_a_page_rejected_for_injection_keeps_its_verdict_and_removes_the_old_chunks`): الصف بيفضل (`quality_ok = false`, `quality_reasons = ["injection"]`, `status = cleaned`) والـ `screening` متخزّن، **مفيش chunks**، وchunks النسخة القديمة بتتمسح، فمفيش حاجة منها بتظهر. ولو نفس الصفحة المرفوضة جت تاني: `unchanged` ومفيش extract تاني (`env.extract.calls == 2` بس).
- **`chunk_id` متكرر على الصفحة:** بنحتفظ بالأول (أقل `position`) ونسجّل warning. `chunk_index` = `position` من AI (ممكن يبقى فيه فجوات).
- **vectors:** الدالة `_embed_chunks` بتتأكد: العدد = عدد الـ chunks، 384 بُعد، وطول كل vector ≈ 1 (فرق أقل من 0.001). وإلا `PipelineError`.
- **الـ domains:** الصفحة لازم يبقى ليها domain واحد على الأقل غير فاضي من غير تكرار (`_check_domains`).
- **إعدادات جديدة (fingerprint جديد):** مجموعة chunks جديدة **جنب** القديمة (لأن `chunk_config_hash` مختلف)، ومفيش حاجة بتتكتب فوق. اختبار `test_a_new_extraction_fingerprint_is_a_new_chunk_set_beside_the_old_one`.
- `active_config` بيتعمل في أول run، و**الـ pipeline مش بيبدّله أبدًا** (مفيش rebuild job لسه). `ProcessResult.active` بتقول لو المجموعة المتخزنة هي الظاهرة.

## "نفس الناتج لو أعدت التشغيل" (idempotency)

شرط DE-05 في `CLAUDE.md`: "re-run gives same output". الاختبار `test_running_twice_on_the_same_content_changes_nothing`: التشغيلة الثانية بترجّع `unchanged`، وما بتعملش extract ولا embed ولا رفع تاني.

## حد معروف

- لو `extract_page` اتغيّر عند AI (حسب `EXTRACTION_VERSION`)، الـ `extract_fingerprint` بيتغيّر وبنبني مجموعة chunks جديدة. التبديل (rebuild job اللي يحرّك `active_config`) **لسه ماتكتبش**. ده TODO مكتوب في `docs/p1-progress.md`.
