# 07 - الاختبارات والـ CI

الملفات: `data/tests/` (اختبارات + `conftest.py` + `fakes.py`)، و`.github/workflows/data.yml` (بتاع DevOps، **أنا ما لمستوش**)، و`data/pyproject.toml` (إعدادات pytest).

## الأرقام الحقيقية دلوقتي

- `ruff check .`: **All checks passed**.
- `pytest -q -rs` (من `data/`): **338 passed، 0 skipped، 7 deselected**. الـ 7 هما اختبارات `ai_real`.
- `ai_real`: اتشغلوا مرة وحدة في بيئة منفصلة: **7 passed** (`docs/p6-progress.md`).
- **مفيش type checker** في `data/` (مفيش mypy ولا pyright). Definition of Done في `CLAUDE.md` بيقول "lint + type checks"، فده نقص نقوله بصراحة.

## ليه الاختبارات على داتابيز حقيقية؟

أهم منطق عندنا **جوه Postgres نفسه**: دالة `record_document_version()` (3 حالات + advisory lock)، فهرس unique جزئي `documents_one_current_idx`، قيود الـ CHECK (`is_valid_chunk_config` و`embeddings_unit_norm`)، الـ views الثلاثة، والـ cascade. لو عملنا mock للداتابيز هنختبر الـ mock، مش القواعد. فالاختبارات بتشتغل على Postgres + pgvector حقيقي.

**إزاي بتتعزل (`tests/conftest.py`):**

1. مرة واحدة لكل session: بنعمل **داتابيز مؤقتة** على نفس السيرفر باسم `skillforge_test_<8 hex>`، وبنحمّل فيها `schema-draft.sql` ثم `knowledge_views.sql` (بالترتيب ده، لأن الـ views بتقرا الجداول)، وفي الآخر بنمسحها (`DROP DATABASE ... WITH (FORCE)`).
2. كل اختبار بياخد connection جوه **ترانزاكشن بتتعمل لها ROLLBACK** في الآخر، فالاختبارات ما بتشوفش بيانات بعض. وكود الـ pipeline اللي بيستخدم `conn.transaction()` بيبقى savepoint.

الداتابيز الحقيقية للمشروع **عمرها ما بتتلمس**. الاتصال من `DATABASE_URL` (الافتراضي `postgresql://skillforge:skillforge_dev@127.0.0.1:5433/skillforge`).

الـ crawler بيتجرّب على **سيرفر HTTP محلي** بيشتغل جوه الاختبار على `127.0.0.1` (مفيش شبكة حقيقية).

## معنى "skipped" وليه الـ CI بيفشل عليه

لو الداتابيز مش شغّالة، `conftest.py` بيعمل `pytest.skip("database not reachable: ...")` للاختبارات اللي محتاجاها. pytest بيحسبها "skipped" مش "failed"، فكل حاجة تبان **خضرا** حتى لو ما اتجرّبش حاجة. ده خطر: الـ CI ممكن "ينجح" من غير ما يختبر.

عشان كده `data.yml` فيه خطوة **"Fail if any test was skipped"**: بتقرا تقرير JUnit وتعمل `exit 1` لو في أي `<skipped>`، وبتطبع `::error::skipped: ...`. وفي الـ CI الداتابيز بتشتغل كـ service (`pgvector/pgvector:0.8.6-pg18`) فمفروض مفيش skip.

**حصل معانا فعلًا:** لما Docker كان واقف على جهازي طلع `164 passed, 157 skipped`. بعد تشغيل Docker والـ container: `321 passed, 0 skipped` (وقتها). **القاعدة عندنا: لازم 0 skipped.**

## الـ marker `ai_real` والـ deselect

اختبارات `tests/test_ai_adapter_real.py` محتاجة كود AI الحقيقي المتسطّب. فعليها `pytestmark = pytest.mark.ai_real`، وفي `pyproject.toml`:

```
addopts = "-m 'not ai_real'"
markers = ["ai_real: contract tests against the real `skillforge` package ..."]
```

**الفرق مهم:** `deselected` = pytest **استبعدها من البداية** ومش بتتحسب skipped (فالـ CI ما بيفشلش). أما لو سبناها تعمل `skip` كانت هتفشّل الـ CI. تشغيلها: `pytest -m ai_real -rs` في بيئة فيها AI. النتيجة الافتراضية: `338 passed, 7 deselected`.

## ازاي بنكتب الاختبارات

- **أسماء الاختبارات جمل** (مثلًا `test_a_failed_run_leaves_the_old_content_untouched_and_is_recorded`)، فقراءة الأسماء = قراءة المواصفات.
- **fakes شكلها شكل AI:** `FakeExtract` بيحوّل JSON بسيط ("title" و"paragraphs") لـ `ExtractedPage` بـ chunk لكل فقرة وid بصيغة AI. `FakeEmbed` بيرجّع vectors طولها 1. و`fake_normalise_url` بيطبّق القواعد على اختبار.
- **قيم ما بتطابقش defaults AI عمدًا:** `FakeChunking(target_words=123, overlap_words=17)`. لو الكود كان كاتب 180/40 جوّاه الاختبار هيفشل: بيثبّت إن القيم **بتيجي من الـ config**.
- **اختبارات "بتكسّر" على قصد:** مثلًا `test_chunk_config_writers.py` بيعدّد ملفات بتعمل INSERT في `knowledge.chunks`؛ ضفنا `test_retention.py` فاتلقط ولازم اتضاف للقايمة.
- **mutation checks يدويًا:** في مراجعة الـ retention شلت `NOT is_current` من الشرط فـ 4 اختبارات فشلت، وشلت الـ guard الخارجي فاختبار الـ two-connection بس فشل (فهو اللي بيحمي الإصلاح). اتعادت الأكواد بعدها.

## قصة الـ CI في PR #32

### 1. RUF100 (ruff)

- **اللي حصل:** الـ CI أحمر بـ `RUF100: Unused noqa directive (unused: B008)` في `data/skillforge_data/dedup.py` سطور 62 و95 و102، على `def __init__(self, config: DedupConfig = DedupConfig())  # noqa: B008`.
- **السبب:** `data/pyproject.toml` بيحدد `ruff>=0.5` (من غير حد أقصى). الـ CI بينزّل **آخر نسخة** (جربت: 0.17.6). عندي محليًا 0.17.3. في النسخة الأحدث قاعدة `B008` ما بقتش بتتفعّل على السطور دي، فالتعليق `noqa` بقى "مش مستخدم" و`RUF100` بتشتكي منه. **غير متأكد** ليه بالظبط اتغيّر سلوك `B008` بين 0.17.3 و0.17.6 (ما قريتش الـ changelog).
- **الإصلاح:** بدل `DedupConfig()` كـ default، عرّفنا ثابت على مستوى الموديول `_DEFAULT_DEDUP_CONFIG = DedupConfig()` (الـ dataclass `frozen` فمشاركته آمنة) واستخدمناه في التوقيعات الثلاثة، وشلنا تعليقات `noqa: B008`. فالكود بيعدّي على النسختين من غير أي `noqa`. جرّبت النسختين (0.17.3 و0.17.6): الاتنين نضاف.
- **الدرس:** لو لينت الـ CI أحدث من اللي عندك، شغّل نفس النسخة محليًا. وما تحطّش `noqa` لو ممكن تتفادى المشكلة.

### 2. CodeQL "Incomplete URL substring sanitization" (High)

- **اللي حصل:** تنبيه على `data/tests/test_crawler.py` سطر 266: `assert any("another host" in r.message and "www.example.org" in r.message ...)`. CodeQL بيشوف `"hostname" in string` كأنه فحص URL بالـ substring (نمط معروف للثغرة: `evil.com/www.example.org` بيعدّي).
- **الحقيقة:** ده اختبار، مش كود إنتاج. لكن الإصلاح سهل: استخدمنا `re.search(r"\banother host\b", ...)` و`re.search(r"\bwww\.example\.org\b", ...)`.
- **غلطة عملتها أثناء الإصلاح:** كتبت `\b` غلط (طلعت backspace)، فـ ruff رفضها (`PLE2510`) والاختبار فشل. اتصلّحت قبل الـ commit.
- **نفس القصة حصلت قبل كده** في PR #18 (`docs/p2-progress.md`): تنبيه CodeQL في `tests/test_pipeline.py` اتصلّح بمقارنة أول segment من المسار بالـ host (`key.split("/")[0] == "docs.example.org"`).

الإصلاحين اتعملوا في commit `e067a2c` (`DE-07: fix lint (unused noqa) and CodeQL pattern in tests`). بعدها الـ CI بقى أخضر.

## اللي مش مغطّى (بصراحة)

- مفيش اختبار على **MinIO/S3 حقيقي** (بنستخدم `MemoryStorage`)، ولا على Playwright (مش مكتوب)، ولا على شبكة حقيقية.
- **اتغطّى بعد ما كان ناقص:** تغيير الـ domain لنفس الصفحة (`tests/test_pipeline.py`، `self-review.md` النقطة 1)، وrobots wildcard (`tests/test_robots_rfc9309.py`، النقطة 2).
- الـ benchmark على vectors عشوائية (شوف `08-benchmark.md`).
