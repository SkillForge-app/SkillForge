# 11 - قاموس المصطلحات

كل مصطلح اتذكر في ملفات `learn/`، بشرح سطر. (الترتيب أبجدي إنجليزي.)

| المصطلح | الشرح |
|---|---|
| **A→B→A** | صفحة محتواها اتغيّر لـ B وبعدين رجع لـ A. الدالة `record_document_version()` بترجّع الصف القديم A بدل ما تعمل insert (حالة 3) |
| **active_config** | جدول فيه صف واحد بيحدد أنهي chunk config وembedding version الـ views بتعرضهم |
| **adapter** | طبقة رفيعة (`adapters/ai.py`) بتلف دوال AI وتحوّلها لـ interfaces بتاعتنا |
| **advisory lock** | قفل في Postgres بتحدد اسمه إنت (`pg_advisory_xact_lock`)؛ بنستخدمه عشان كاتب واحد لكل source |
| **ai_real** | marker لاختبارات بتحتاج كود AI الحقيقي؛ مستبعدة افتراضيًا (deselected) |
| **backoff** | انتظار بيتضاعف بين المحاولات (1 ثم 2 ثانية...) |
| **band / banding (LSH)** | تقسيم توقيع MinHash لأجزاء (16 band × 8 rows) عشان نلاقي مرشحين متشابهين بسرعة |
| **canonical URL** | الشكل الموحّد للـ URL بعد `normalise_url` (حروف صغيرة، من غير fragment ولا utm...) |
| **canonical document** | في التكرار: المستند الأصلي (الأقدم `fetched_at`) والباقي نسخ منه |
| **CHECK constraint** | قاعدة في الداتابيز بترفض أي صف يخالفها |
| **chunk** | فقرة من الصفحة (بعد التقطيع)؛ وحدة الاسترجاع |
| **chunk_config / chunk_config_hash** | الإعدادات الخمسة اللي اتعمل بيها التقطيع (jsonb) وsha256 بتاعها المرتب |
| **chunk_id** | id بتاع AI: `<host>-<sha256(url)[:8]>-<sha256(text)[:8]>`؛ بيستخدمه الاستشهاد |
| **CI** | Continuous Integration: GitHub Actions بتشغّل lint والاختبارات على كل PR |
| **clean_deleted_at** | وقت مسح النص النضيف؛ بيتكتب في الداتابيز قبل مسح الملف |
| **CodeQL** | أداة أمان على GitHub بتفحص الكود وبتطلّع تنبيهات (مثلًا "Incomplete URL substring sanitization") |
| **content_hash** | sha256 للـ bytes الخام للمستند (أو لنص الـ chunk في جدول `chunks`) |
| **contract (عقد)** | واجهة مشتركة بين فريقين (الـ views، الـ schema)؛ تغييرها بـ PR يوافق عليه المستهلكين |
| **Crawl-delay** | سطر في robots.txt بيطلب فاصل أكبر بين الطلبات |
| **crawl_runs** | جدول تشغيلات الـ crawler مع العدّادات (`pages_fetched`...) |
| **cosine / `<=>`** | مقياس التشابه بين vectors؛ في pgvector العامل `<=>` هو مسافة cosine، والدرجة = `1 - المسافة` |
| **dataset_sha256** | بصمة release عند AI: sha256 لسطور `<path>:<sha256>` مرتبة للملفات التسعة |
| **dedup** | كشف التكرار (DE-07)، بـ MinHash للقريب وبـ `content_hash` للتام |
| **deselected** | pytest استبعد الاختبار من البداية (مش بيتحسب skipped) |
| **dependency confusion** | هجوم: تسطيب باكدج بنفس اسم باكدج داخلية من PyPI. عشان كده مفيش `pip install skillforge` |
| **domain (skill domain)** | تصنيف هرمي للمهارة مثل `technology/ai`؛ بيتخزّن في `source_domains` و`embeddings.domains` |
| **Docker / container** | تشغيل برنامج (Postgres) في صندوق معزول؛ الحاوية عندنا `skillforge-postgres` على بورت 5433 |
| **docker compose** | أمر بيشغّل مجموعة containers من ملف `compose.yaml` (بتاع DevOps) |
| **embed / embedding** | تحويل نص لـ vector 384 رقم بموديل `BAAI/bge-small-en-v1.5`؛ AI بتعمله |
| **embedding_version** | هوية نسخة الموديل: `repo@revision#file:sha256=<hash>` |
| **ETag / Last-Modified** | رؤوس HTTP بتعرّف نسخة الصفحة؛ بنرجّعها في `If-None-Match`/`If-Modified-Since` |
| **extract_fingerprint** | `ExtractConfig.fingerprint()` من AI: sha256 لكل إعدادات الاستخراج ما عدا `site_boilerplate` (الافتراضي `f33bf1b5...5483`) |
| **extract_page** | دالة AI: بتاخد HTML وترجّع نص نضيف + chunks + حكم الجودة |
| **fake** | نسخة تجريبية بسيطة من دالة حقيقية (لاختبارات سريعة من غير AI) |
| **fetched_at** | وقت جلب الصفحة (بيظهر كـ `retrieved_at` في الـ provenance) |
| **fingerprint** | بصمة (hash) لإعدادات؛ اختلافها = إعدادات مختلفة |
| **foreign key** | عمود لازم يشاور على صف موجود في جدول تاني |
| **freshness** | قاعدة "الصفحة لسه جديدة" (30 يوم للويب، 90 لـ skill_md) في `FreshnessRules` |
| **GIN** | نوع فهرس في Postgres للمصفوفات؛ بنستخدمه على `embeddings.domains` |
| **GitHub Actions** | نظام الـ CI على GitHub (ملف `.github/workflows/data.yml`) |
| **host_key** | مفتاح الـ host (مع الـ port لو مش الافتراضي) في `urls.py`، بيستخدمه الـ rate limit وrobots |
| **HNSW** | فهرس تقريبي للبحث عن أقرب vectors (`m=16`, `ef_construction=64`) |
| **hnsw.ef_search** | عدد المرشحين اللي HNSW بيبحث فيهم (الافتراضي 40) |
| **hnsw.iterative_scan** | بيخلّي HNSW يكمّل البحث لما الفلتر يشيل مرشحين؛ من غيره البحث المفلتر بيرجّع أقل من 10 |
| **idempotent** | تشغيله أكتر من مرة بيدّي نفس النتيجة من غير تكرار |
| **injection (prompt injection)** | نص في الصفحة بيحاول يوجّه الموديل؛ AI بترفض الصفحة وسببها `injection` |
| **is_current** | النسخة الحالية للـ source (واحدة بس لكل source) |
| **iterative scan** | انظر `hnsw.iterative_scan` |
| **Jaccard** | نسبة التقاطع على الاتحاد بين مجموعتين؛ MinHash بيقدّرها |
| **JUnit** | ملف XML بنتيجة الاختبارات؛ الـ CI بيقراه عشان يفشل لو فيه skipped |
| **knowledge_chunks** | الـ view اللي AI بتقرا منه فقط |
| **lazy import** | استيراد داخل الدالة وقت الاحتياج، مش في أول الملف |
| **licence / license** | الترخيص؛ SPDX id مثل `MIT` أو `unknown` |
| **MinHash** | توقيع صغير (128 رقم، 1024 بايت) بيقدّر تشابه نصين |
| **normalise_url** | دالة AI بتوحّد شكل الـ URL |
| **object storage** | تخزين ملفات كبيرة بمفاتيح (S3/MinIO)؛ buckets: raw وclean وpackages |
| **orphan** | ملف في object storage ومفيش صف بيشاور عليه؛ بيتمسح بعد 24 ساعة |
| **partial index** | فهرس على الصفوف اللي بتحقق شرط بس (مثل `WHERE is_current`) |
| **pgvector** | امتداد Postgres لتخزين vectors والبحث فيها |
| **PipelineError** | الخطأ المتوقع في معالجة صفحة؛ النسخة القديمة بتفضل |
| **Playwright** | متصفح آلي للصفحات اللي بتحتاج JavaScript (**مش مكتوب لسه**) |
| **PR (Pull Request)** | طلب دمج branch في `main`؛ PR #32 هو بتاعنا |
| **primary key** | العمود الفريد للصف |
| **provenance** | المصدر: URL وتاريخ الجلب والترخيص والـ hash لكل chunk (`chunk_provenance`) |
| **quality_ok / quality_reasons** | حكم AI على الصفحة (مقبولة؟) والأسباب (`paywall_or_login`, `injection`...) |
| **rate limit** | حد أدنى بين طلبين لنفس الـ host |
| **raw / clean** | الـ HTML الخام (30 يوم) والنص النضيف بعد `extract_page` |
| **recall@10** | كام من أول 10 نتايج دقيقة رجّعها الفهرس التقريبي |
| **retention** | مدة الاحتفاظ بالبيانات قبل المسح |
| **retrievable_chunks** | view لـ retrieval API |
| **Retry-After** | رأس HTTP بيقول السيرفر عايزنا نستنى كام |
| **robots.txt** | ملف بيحدد مسموح للـ crawler يجيب إيه (RFC 9309) |
| **rollback** | إلغاء ترانزاكشن وإرجاع الداتابيز لحالتها |
| **ruff / RUF100** | أداة lint؛ `RUF100` = تعليق `noqa` مش مستخدم |
| **schema** | فولدر للجداول (`knowledge`)، أو شكل الجداول نفسه |
| **screening** | نتيجة فحص الـ injection من AI (jsonb) |
| **shingle** | مجموعة كلمات متداخلة (5 كلمات) بتتحول لـ hashes في MinHash |
| **site_boilerplate** | جمل متكررة في موقع (menu...) بتتشال؛ مش جزء من الـ fingerprint |
| **skipped** | اختبار اتعدّى (مثلًا الداتابيز مش متاحة)؛ الـ CI بيفشل عليه |
| **source / sources** | الـ URL المسموح نعرفه؛ جدول `sources` |
| **SPDX id** | اسم قياسي للترخيص (`MIT`, `Apache-2.0`, `CC-BY-4.0`) |
| **status (documents)** | `fetched` ثم `cleaned` ثم `chunked` ثم `embedded` أو `failed` |
| **transaction** | مجموعة أوامر تنجح كلها أو تتلغي كلها |
| **UNLOGGED** | جدول من غير WAL (أسرع وأقل ديسك)؛ بنستخدمه في الـ benchmark |
| **unit norm** | vector طوله 1؛ CHECK `embeddings_unit_norm` |
| **uv / uv.lock** | أداة تسطيب باكدجات؛ `uv.lock` عندنا ممنوع في `data/` |
| **user agent** | هوية الـ crawler: `SkillForgeBot/0.1 (...)` |
| **validators** | ETag وLast-Modified المخزّنة للجلب الشرطي (`ValidatorStore`) |
| **vector(384)** | نوع pgvector: 384 رقم |
| **view** | استعلام محفوظ بتتعامل معاه كجدول |
| **volume (Docker)** | تخزين دائم للـ container؛ `docker compose down -v` بيمسحه |
| **withdraw** | في الـ corpus: مسح ملف اتخزّن قبل كده وترخيص مستودعه بقى ممنوع |
| **worker** | عملية بتشغّل المعالجة (الـ AI pipeline أو المحمّل) |
