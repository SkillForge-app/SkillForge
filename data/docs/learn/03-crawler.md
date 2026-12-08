# 03 - الـ Crawler: بيتصرف إزاي في كل حالة

الكود: `data/skillforge_data/crawler/` (ملفات `fetcher.py` و`robots.py` و`robots_rules.py` و`ratelimit.py` و`license.py` و`run.py`). الاختبارات: `data/tests/test_crawler.py` (بتشتغل على سيرفر HTTP محلي صغير على 127.0.0.1، **مفيش شبكة حقيقية**).

**الهدف المكتوب في `CLAUDE.md` للمهمة DE-04:** "disallowed URLs never fetched (tested)". يعني URL ممنوع في robots.txt **مابيتطلبش خالص**. الاختبار: `test_a_url_disallowed_by_robots_txt_is_never_requested`.

## الإعدادات الافتراضية (`FetchConfig` في `fetcher.py`)

| إعداد | قيمة | معناه |
|---|---|---|
| `user_agent` | `SkillForgeBot/0.1 (+https://github.com/SkillForge-app/SkillForge; knowledge collection for agent skills)` | هوية معروفة، مش متخفّية |
| `timeout` | 15.0 ثانية | للاتصال ولكل قراءة |
| `max_bytes` | 20 MB | أكبر صفحة نقبلها |
| `max_redirects` | 5 | عدد التحويلات |
| `retries` | 3 | محاولات إضافية بعد الأولى، لـ 429/5xx وأخطاء الشبكة |
| `backoff_base` | 1.0 ثانية | الانتظار بيتضاعف مع كل محاولة |
| `max_wait` | 60.0 ثانية | أطول انتظار نقبله |
| `min_interval` | 1.0 ثانية | أقل فاصل بين طلبين لنفس الـ host |
| `denylist` | فاضية | hosts ممنوعة (قرار يدوي بعد مراجعة شروط الاستخدام) |

## مسار طلب واحد (`HttpFetcher.fetch`)

```
URL
 |-- مش http/https؟ ............ failed ("not an http(s) URL")
 |-- host في الـ denylist؟ ..... blocked (من غير أي طلب)
 |-- robots.txt بيمنع؟ ......... blocked (الصفحة نفسها ما اتطلبتش)
 |-- rate limit: استنى لو لسه ما عدّاش min_interval
 |-- GET (مع If-None-Match / If-Modified-Since لو معانا validators)
 |      |-- تحويل 301/302/303/307/308؟ ← كمّل hop بـ hop (كل hop يعدّي على نفس الفحوصات)
 |      |-- 304 ← not_modified
 |      |-- 200 ← حمّل الـ body (وقف لو عدّى 20MB) ← ok
 |      |-- 429/500/502/503/504 ← retry بـ backoff
 |      |-- أي status تاني (مثل 404) ← failed، من غير retry
```

## robots.txt (`robots.py` + `robots_rules.py` + `_fetch_robots`)

بيتجاب **مرة لكل origin** ويتخزّن 24 ساعة (`TTL_OK_SECONDS`). التفسير (اختبار `test_how_the_robots_txt_answer_is_read`):

| رد robots.txt | النتيجة | ليه |
|---|---|---|
| 200 | يتحلّل، وقواعد `SkillForgeBot` بتكسب على `*` | بروتوكول |
| 404 أو 410 | **كل حاجة مسموحة** | مفيش قواعد |
| 401 أو 403 | **ممنوع كل الـ origin** | الـ RFC 9309 بيسمح بالزحف هنا، لكن إحنا اخترنا الأحوط: ما نزحفش على موقع بيقفل علينا |
| 500 أو أي خطأ أو فشل الاتصال | **ممنوع الـ origin لمدة 10 دقايق** ثم نسأل تاني (`TTL_ERROR_SECONDS`) | حذر |

مثال من الاختبار `test_robots_rules_for_our_token_win_over_the_star_group_and_crawl_delay_is_read`: الملف فيه `User-agent: *  Disallow: /` وبعده `User-agent: SkillForgeBot  Disallow: /admin  Crawl-delay: 3`. النتيجة: `/guide` مسموح، `/admin/x` ممنوع، والـ Crawl-delay = 3.0.

**تحويلات robots.txt:** الـ fetcher بيتبع لحد 5 تحويلات (http→https، →www) حسب RFC 9309. التحويل رقم 6 أو حلقة (loop) = "robots مش متاح" (الـ origin ممنوع 10 دقايق). تحويل لـ host تاني بيتتبع **لكن بيتسجّل** (warning + `RobotsResponse.redirects`). تحويل لـ host في الـ denylist ما بيتتبعش. اختبارات: `test_a_chain_of_five_robots_redirects_is_followed` و`test_six_robots_redirects_make_robots_txt_unavailable` و`test_a_robots_redirect_loop_is_unavailable_and_ends`.

## الـ rate limit (`ratelimit.py`، `HostRateLimiter`)

أقل `min_interval` ثانية بين طلبين لنفس الـ host. و`Crawl-delay` من robots.txt بيرفع الفاصل. اختبار `test_requests_to_one_host_are_spaced` بقيم حقيقية: فاصل 2.0 ← الطلب الأول من غير انتظار، الثاني بعد 0.5 ثانية بيستنى 1.5، host تاني ما بيستناش، و`crawl_delay=5.0` بيخلّي الانتظار 5.0.

مفتاح الـ host بيجي من `skillforge_data/urls.py` (`host_key`): نفس القاعدة للـ rate limit وللـ robots، فـ `https://example.org:443/x` و`https://example.org/x` بيشاركوا نفس الـ bucket.

## الـ retries و `Retry-After`

- محاولة فاشلة (503 مثلًا) ← انتظار `backoff_base * 2**attempt`. اختبار `test_a_503_is_retried_with_backoff_until_it_works`: الانتظارات `[1.0, 2.0]`، وبعدها الصفحة تنجح.
- بعد انتهاء المحاولات: `failed` مع `http_status = 503`. اختبار `test_retries_end_and_the_failure_is_reported`: `/always503` اتطلب **3 مرات** (الأولى + محاولتين لما `retries=2`).
- `404` **ما بيتعاد** (test_a_404_is_not_retried).
- **`Retry-After`** (ثواني أو تاريخ HTTP): لو السيرفر طلب انتظار **داخل** `max_wait` بنستنى بالقيمة دي ونعيد. اختبار `test_retry_after_is_honoured_but_capped`: السيرفر طلب 7 ثواني ← الانتظار `[7.0]`.
- لو الطلب **أكبر** من `max_wait`: الصفحة **تفشل فورًا** من غير انتظار ولا retry، وبرسالة واضحة ("asked to wait 7s (more than max_wait 3s), not retried"). وتتحسب في `pages_failed`. ليه؟ ما نضغطش على السيرفر ومانستناش دقايق. الـ re-crawl schedule بيرجع يجيبها بعدين. اختبار: `test_a_retry_after_longer_than_max_wait_fails_the_page_without_waiting_or_retrying`.
- تاريخ HTTP في الماضي = إعادة فورية. قيمة مش مفهومة = backoff عادي.

## ETag و304 (conditional GET)

- في أول طلب: بنخزّن `ETag` و`Last-Modified` في `ValidatorStore` (في الذاكرة).
- في الطلب الثاني: بنبعت `If-None-Match` و`If-Modified-Since`. لو السيرفر رد 304 فالنتيجة `not_modified` ومفيش body. اختبار `test_etag_gives_a_304_the_second_time`: ETag `"v1"`، و`Last-Modified: Wed, 04 Nov 2026 10:00:00 GMT`.
- **قاعدتين:** (1) الـ validators بتتحدّث بعد **200 ناجح بس**؛ 304 أو فشل أو block ما يلمسهاش. (2) 200 بيبدّل الاتنين مع بعض، فلو الصفحة بطّلت تبعت ETag ما نحتفظش بقديم.
- **حد معروف:** الـ validators في الذاكرة فقط (مفيش أعمدة في الداتابيز لسه). الاقتراح: `docs/proposals/de-04-conditional-get.md` (مش متطبّق).

## حد الحجم وحدود تانية

- `Content-Length` أكبر من 20MB أو body عدّى الحد أثناء التحميل ← `too_large`. وجسم **بالظبط** على الحد بيتقبل (اختبار `test_a_body_exactly_at_the_limit_is_accepted`).
- أكتر من 5 تحويلات للصفحة ← failed.

## الترخيص (`license.py` + `licensing.py`)

القاعدة: **بنستخدم بس اللي الصفحة بتقوله عن نفسها**: `<link rel="license">` أو `<a rel="license">` أو `<meta name="license">` (و`dcterms.license`) أو `"license"` في JSON-LD. وبنحوّله لـ SPDX id. اختبار `test_licence_urls_map_to_spdx_ids` بقيم حقيقية:

| القيمة | النتيجة |
|---|---|
| `https://creativecommons.org/licenses/by/4.0/` | `CC-BY-4.0` |
| `https://creativecommons.org/licenses/by-nc-sa/3.0/` | `CC-BY-NC-SA-3.0` |
| `https://creativecommons.org/publicdomain/zero/1.0/` | `CC0-1.0` |
| `https://opensource.org/licenses/MIT` | `MIT` |
| `https://www.apache.org/licenses/LICENSE-2.0` | `Apache-2.0` |
| `All rights reserved` | `unknown` |
| `https://example.org/our-own-terms` | `unknown` |

**مابنخمّنش.** لو الصفحة ما صرّحتش ← `unknown`. والترخيص اللي الصفحة بتصرّح بيه **بيكسب** على اللي في قايمة AI (`crawl_list()`)؛ و`unknown` من القايمة ما بيمسحش ترخيص معروف.

## إيه اللي بيتحسب في `crawl_runs` (`run.py`)

| الحالة | العدّاد |
|---|---|
| 200 ونزل الـ body | `pages_fetched` |
| 304، أو الـ pipeline لقى نفس المحتوى | `pages_unchanged` |
| robots أو denylist منعوا | `pages_blocked` (وما اتطلبتش) |
| الـ pipeline لقاها نسخة من صفحة تانية | `pages_duplicate` |
| خطأ شبكة/HTTP/كبيرة/URL مش http/خطأ معالجة | `pages_failed` |

**حالة التشغيلة:** `succeeded` لو مفيش فشل. `partial` لو فيه فشل وفيه حاجة نجحت. `failed` لو الفشل بس. تشغيلة من غير URLs بتنتهي `succeeded` وكل العدّادات 0 (تنبيه "empty run" بتاع DE-11 هو اللي يلقطها).

الـ crawler بيجيب الـ URL **الأصلي** لكن بيخزّن الـ **canonical** (`test_the_original_url_is_fetched_and_the_canonical_one_is_stored`).

## اللي لسه ناقص (بصراحة)

- **Playwright** (للصفحات اللي محتاجة JavaScript): **مش مكتوب**. فيه بس الـ interface `PageFetcher`. محتاج OPS-09 (شبكة للـ scraping).
- **فحص شروط الاستخدام (terms)** مش أوتوماتيكي: فيه denylist يدوية فقط.
- الـ validators مش في الداتابيز.
