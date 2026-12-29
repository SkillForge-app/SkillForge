# 05 - التخزين والتكرار (MinHash) والـ cache وسياسة التراخيص

## أ) التخزين (DE-03)

الملفات: `data/skillforge_data/storage/` (`base.py` و`keys.py` و`memory.py` و`s3.py` و`jobs.py` و`retention.py` و`daily.py`). الوثيقة: `data/docs/object-storage.md`.

**ليه object storage أصلًا؟** Postgres بيخزّن الـ metadata والـ chunks والـ embeddings (حاجات بتتسأل وتتفلتر). الملفات الكبيرة (HTML خام، نص نضيف) تتخزّن كملفات، والداتابيز بتخزّن **المفتاح (key) بس**. AI مابتقراش من object storage خالص، بتقرا `knowledge_chunks` بس.

| Bucket | الاسم | فيه إيه |
|---|---|---|
| raw | `skillforge-raw` | HTML الخام |
| clean | `skillforge-clean` | النص النضيف من `extract_page` |
| packages | `skillforge-packages` | حزم الـ skills (بتاع DevOps وBackend. **DE ما بيستخدمهوش**) |

### شكل المفاتيح (`keys.py`)

- **raw:** `<host>/<hash[0:2]>/<hash>.<ext>` مثل `docs.python.org/3f/3f9a....html` (المثال من `object-storage.md`). المفتاح مبني على **content hash**، فنفس الـ bytes من نفس الـ host = نفس المفتاح، وإعادة التشغيل مابتكتبش حاجة جديدة (دي اللي بتخلّي DE-05 idempotent). الامتداد من `extension_for`: `text/html`→`html`، `text/markdown`→`md`، `text/plain`→`txt`، `application/pdf`→`pdf`، وغير معروف → `bin`.
- **clean:** `<document_id>/<extract_fingerprint>.txt`. **ليه `document_id`؟** صفحتين ممكن يبقى ليهم نفس الـ content hash (نفس النص في موقعين). لو المفتاح hash بس، مسح النسخة القديمة من واحدة هيمسح النص اللي التانية لسه محتاجاه. **ليه الـ fingerprint؟** لو إعدادات الاستخراج اتغيّرت بيطلع نص مختلف، فنخليهم جنب بعض وقت الـ rebuild.

### ترتيب الكتابة والمسح (مهم)

Postgres وobject storage مابيشتركوش في ترانزاكشن، فالترتيب هو الأمان:

- **كتابة:** ارفع الملف **الأول**، وبعدين ترانزاكشن الداتابيز تخزّن المفتاح. لو الترانزاكشن فشلت الملف بيفضل "يتيم" (orphan) وبيتمسح لاحقًا.
- **مسح:** الداتابيز **الأول** (امسح المفتاح واكتب `*_deleted_at`)، وبعد الـ COMMIT امسح الملف. فمفيش صف بيشاور على ملف مش موجود.

### الـ jobs اليومية (`jobs.py` و`retention.py` و`daily.py`)

| Job | القاعدة | القيمة |
|---|---|---|
| `expire_raw` | امسح raw بعد **30 يوم من أول رفع** (إعادة جلب نفس المحتوى ما بتمدّش المدة) | `RAW_RETENTION = 30 days` |
| `reconcile_raw` | إصلاح الصفوف اللي بتشاور على ملف مش موجود | - |
| `sweep_orphans` | امسح الملفات اللي مفيش صف بيشاور عليها وعمرها أكتر من 24 ساعة | `ORPHAN_AGE = 24 hours` |
| `run_daily_storage_job` | بيشغّل التلاتة | - |
| retention (DE-13) | documents القديمة (`is_current = false`): **90 يوم**. وتشغيلات `crawl_runs`: **365 يوم** (12 شهر) | `SUPERSEDED_RETENTION`, `CRAWL_RUN_RETENTION`, `BATCH = 500` |

تفاصيل `retention.py`: بيمسح من الداتابيز الأول وبعدين الملفات، مرة لكل batch من 500. تشغيلة `running` ما بتتمسحش أبدًا. **قرار اتاخد (محتاج تأكيد):** عمر النسخة القديمة بيتحسب من `fetched_at` لأن مفيش عمود "superseded at".

**عيب اتصلّح (race condition):** الـ DELETE كانت شروطها في الـ SELECT الداخلي بس. لو session تانية خلّت المستند current بين الـ SELECT والـ DELETE (حالة A→B→A) كان ممكن يتمسح مستند current. دلوقتي الشروط متكررة في الـ WHERE الخارجي (Postgres بيعيد فحصها). فيه اختبار بـ connection اتنين حقيقيين بيثبّت ده. (`docs/p4-progress.md`، قسم Review of the retention job.)

`MemoryStorage` للاختبارات، و`S3Storage` (بـ boto3، بيتستورد lazy) للإنتاج. **المنطق ماتجرّبش على MinIO/S3 حقيقي** (محتاج DevOps).

## ب) التكرار: MinHash (DE-07)

الملف: `data/skillforge_data/dedup.py`. الاختبارات: `tests/test_dedup.py` (17 اختبار).

### الفكرة

تكرار **تام** (نفس الـ bytes) بيتعرف بـ `content_hash`. لكن صفحتين ممكن يبقوا شبه بعض مع اختلاف كلمة. فبنقيس **التشابه**:

1. النص النضيف يتقطّع لـ **shingles**: مجموعات كلمات متداخلة (`shingle_words = 5`)، بحروف صغيرة.
2. التوقيع (signature) = أقل قيمة hash لكل واحدة من `num_perm = 128` permutation على الـ shingles. حجمه **1024 بايت** (128 × 8) متخزّن في `documents.minhash`.
3. نسبة المواضع المتساوية بين توقيعين ≈ تشابه Jaccard بين مجموعتي الـ shingles.
4. الصفحة = **نسخة** لو التشابه التقديري ≥ `threshold = 0.85` مع مستند **من source تاني**.

أرقام حقيقية من الاختبار `test_the_estimated_similarity_follows_the_text`: نفس النص = 1.0. تغيير **كلمة واحدة من 150** = أكبر من 0.85. نص مالوش علاقة = أقل من 0.1.

### الفهرس (LSH banding)

`DuplicateFinder` بيحتفظ في الذاكرة بفهرس: 16 band × 8 rows. أي مرشّح بيشارك band واحد على الأقل. **الفهرس بيقترح مرشحين بس، والداتابيز هي اللي بتقرر** (current؟ مش duplicate؟ مقروء؟ source تاني؟)، فلو الفهرس متأخر ما يعملش علامة غلط.

### ليه MinHash بتاعنا مش مكتبة `datasketch`؟

التوقيع بيتخزّن سنين. `datasketch 2.0` غيّرت طريقة تمثيل التوقيع (argument جديد `scheme`، قيم 32-bit)، فتوقيع من نسخة مش بيتقري في نسخة تانية. تنفيذنا حوالي 40 سطر، حتمي (`blake2b`، seed ثابت `20261108`)، فنفس النص = نفس الـ bytes على أي جهاز. (وبالتالي شلنا `datasketch` من dependencies.) **تحذير:** تغيير `seed` أو `num_perm` أو `shingle_words` يبوّظ التواقيع المخزّنة وتتطلب إعادة حساب.

### قواعد مهمة (من ملاحظة DE-07 في `data-architecture.md`)

- **نسخ نفس الـ source مش تكرار** (صفحة اتغيّرت شوية = نسخة جديدة، مش copy). اختبار `test_a_new_version_of_the_same_page_is_never_its_own_duplicate`.
- **المستند الأصلي (canonical) = الأقدم بـ `fetched_at`.**
- النسخة المكرّرة **بتحتفظ بـ chunks وembeddings**، والـ views بتخبّيها (`duplicate_of IS NULL`).
- لو الأصلي ما بقاش current (جت منه نسخة جديدة أو اترفض) **نسخة current بتتـ promote في نفس الترانزاكشن** (`promote_duplicates`). **ليه:** عشان المحتوى ما يختفيش. اختبارات: `test_when_the_canonical_page_changes_its_copy_is_shown` و`test_a_rejected_new_version_also_promotes_the_copy`.
- **نسبة التكرار لكل crawl** = `pages_duplicate / pages_fetched` (`duplicate_rate`). لو مفيش صفحات: `None`. ده شرط DE-07 "duplicate rate reported per crawl".

**حد:** كشف اللغة وفلاتر الجودة بتاعت AI (`extract_page`)، إحنا بس بنخزّن نتيجتها. ده قراءتي لمهمة DE-07 وطلبت من AI تأكيدها (**غير مؤكد لحد الآن**).

## ج) الـ cache (DE-09)

الملفات: `cache.py` و`freshness.py`. الاختبارات: `tests/test_cache.py` (14 اختبار).

**الهدف (من `CLAUDE.md`):** "2nd request in same domain reuses cache".

### إزاي بيقرر؟ `plan_domain(conn, domain, rules, now)`

| `action` | معناه |
|---|---|
| `reuse` | في مستندات fresh كفاية: استخدم اللي موجود |
| `refresh` | فيه sources معروفة كفاية لكن بعضها قديم: أعد جلب القديم |
| `crawl` | sources قليلة: محتاج تزحف على عدد ناقص (`missing`) |

**المستند "الصالح للاستخدام"** = current، مش duplicate، `quality_ok`، `status = 'embedded'`، وفي نافذة الحداثة.

**نافذة الحداثة (`FreshnessRules`)، كلها إعدادات مش أعمدة، وكلها افتراضات لحد ما AI تدّي الرقم الحقيقي:**

- صفحات الويب: **30 يوم**.
- `skill_md` و`repo_file`: **90 يوم** (بيتغيّروا ببطء).
- **5** مستندات fresh = domain "مغطّى" (`min_documents = 5`).

**الـ domain بيعدّ الـ parents والـ children:** `domain_and_parents('marketing/email/newsletters')` = `['marketing', 'marketing/email', 'marketing/email/newsletters']`. نفس قاعدة فلتر AI. source واحد ممكن يخدم أكتر من skill.

`ensure_domain` بيستدعي الـ crawl **لو محتاج بس**، فالطلب التاني لنفس الـ domain بيعمل reuse. اختبار: `test_a_second_request_in_the_same_domain_reuses_the_cache`. و`due_for_recrawl` = جدول إعادة الزحف: الأقدم الأول، اللي ما اتجابش قبل كده الأول، وsources اللي robots بتمنعها ما بتتعرضش.

**الدوال دي دوال في (الداتابيز + `now`)** فتتجرّب بأي ساعة وأي scheduler (DE-14) يقدر يستدعيها. **ما فيش scheduler لسه** (محتاج DevOps).

**لسه ناقص:** سجل "site boilerplate" لكل host (جدول صغير). اقتراح فقط: `docs/proposals/de-09-host-boilerplate.md`.

## د) سياسة التراخيص (DE-08)

الملف: `data/skillforge_data/licensing.py`. القرار من AI (Zeyad). فيه سياستين منفصلتين:

### (1) ملفات SKILL.md العامة (أمثلة ممكن ننقل منها): **تراخيص مفتوحة فقط**

`OPEN_LICENCES` = `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `CC0-1.0`, `Unlicense`, `CC-BY-4.0`.

**مرفوض:** CC-BY-SA، أي GPL (و LGPL وAGPL)، MPL، أي NC أو ND، و**`unknown`** (من غير ترخيص = كل الحقوق محفوظة).

`check_skill_file_licence` بترجّع `allowed` + السبب. ولو التعبير `A OR B` فـ "مسموح" لو واحد منهم مفتوح (المستخدم يختار). `A AND B` لازم الكل مفتوح. الأقواس و`WITH` **مش مفهومة فمرفوضة**. ملف بيذكر MIT وGPL مع بعض بيتقري كـ **الأشد** (فيترفض، ما يتسمحش بالغلط). `register_skill_file` بيخزّن الملف المسموح بس كـ `skill_md` مع `url` والترخيص. ملف مرفوض **مابيتخزّنش**.

### (2) صفحات الويب من قايمة AI (`crawl_list()`)

القايمة بتدّي label لكل موقع، ونحوّله:

| label | `sources.license` | `sources.license_source` |
|---|---|---|
| `public-domain-us-gov` | `LicenseRef-us-gov-public-domain` | `manual` |
| `cc-by-4.0` | `CC-BY-4.0` | `manual` |
| `cc-by-sa-4.0` | `CC-BY-SA-4.0` | `manual` |
| `copyright-summarise-and-cite` | `unknown` | `unknown` (الاستخدام الافتراضي: تلخيص واستشهاد بس) |

label مش معروف أو ناقص = `unknown`، **عمره ما يتقري إذن**. وترخيص الصفحة نفسها (`detect_license`) **بيكسب دايمًا**.

**ملحوظة مهمة:** مفيش view بيفلتر على الترخيص. AI بتطبّق قاعدة واحدة على كل الـ passages: **استشهد ولا تلصق نص طويل منسوخ** (حسب `retrieval.md` عند AI). (`docs/p4-progress.md`، Task 3.)

### الـ corpus collector (`skillforge_data/corpus/`)

بيجمع ملفات SKILL.md من GitHub **بترخيص المستودع** (GitHub بيرجّع SPDX id واحد للمستودع). الملف أكبر من 1MB بيتخطّى. ملف ترخيصه مرفوض أو مجهول **ما بيتنزّلش ولا بيتخزّن**، وملف اتخزّن قبل كده وترخيص المستودع بقى مرفوض **بيتسحب (يتمسح)**. اختبارات: 18 اختبار بـ client وهمي. **مفيش client حقيقي لـ GitHub** (محتاج شبكة وtoken ومن OPS-09).
