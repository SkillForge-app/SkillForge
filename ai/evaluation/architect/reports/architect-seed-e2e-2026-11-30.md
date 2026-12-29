# Skill Architect evaluation, 2026-11-30T09:11:06Z

Mode: LIVE, end to end (real analyzer + safety screen first). Prompts {'architect/generate': 3, 'architect/repair': 1, 'architect/generate-cited': 1, 'architect/repair-cited': 1, 'writers/references': 1, 'writers/triggers': 1}, model `openrouter/anthropic/claude-sonnet-5.5`.

Knowledge: fixture passages (passages.yaml 1.1.0, FakeRetriever). Writers: AI-13, AI-14.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

**AI-12 (all 10 seed skills generated with sources): FAILED**
- 7 seed skills have no cited sources

| Set | n | valid | first try | attempts | safety guardrails | with sources | errors |
|---|---|---|---|---|---|---|---|
| seed | 10 | 100% | 100% | {'1': 10} | 100% | 30% | 0 |

**Spot-check rule (decided before this run):** AI-13 is met only if, besides the automatic checks, the AI Lead judges at least 9 of the 10 sampled claims supported: the cited chunk text states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)

**AI-13 (no uncited claims in the seed reference files): FAILED**
- the human spot-check is pending (review-spot-check)

| reference files (ok) | claims | uncited | dropped | weakly supported | descriptions (fallbacks) |
|---|---|---|---|---|---|
| 7 (7) | 56 | 0 | 1 {'copied_text': 1} | 6 (11%, below 0.67) | 20 (0) |

## Human spot-check: 10 random claims (seed 20261119)

For each claim: does the cited text support it? Tick it, or note what is wrong.

1. `seed:marketing-strategist/req-1` references/us-email-rules.md, support 0.6513 **(weakly supported)**
   - Claim: A business remains responsible for compliance even if another company sends its email marketing for it.
   - Cited `mkt-can-spam-02`: Each commercial email must include a valid physical postal address and a clear way to opt out of future email. Opt-out requests must be honoured within 10 business days, the opt-out mechanism must keep working for at least 30 days after sending, and a business stays responsible even when another company sends its email marketing.
   - [ ] supported

2. `seed:hr-recruiter/req-1` references/fair-hiring-rules.md, support 0.7581
   - Claim: An applicant with a disability must be given a reasonable accommodation unless doing so would cause significant difficulty or expense.
   - Cited `hr-eeoc-practices-02`: Recruiting and hiring must not discriminate on those grounds either: word-of-mouth hiring that keeps a workforce of one group can break the law, decisions may not rest on stereotypes, any test must be necessary and related to the job, and an applicant with a disability gets a reasonable accommodation unless it causes significant difficulty or expense.
   - [ ] supported

3. `seed:marketing-strategist/req-1` references/us-email-rules.md, support 0.625 **(weakly supported)**
   - Claim: Subject lines must not be deceptive.
   - Cited `mkt-can-spam-01`: The US CAN-SPAM Act covers all commercial email, business-to-business messages included. The header information (From, To, Reply-To and routing) must be accurate, the subject line must not deceive, and the message must disclose clearly that it is an advertisement.
   - [ ] supported

4. `seed:hr-recruiter/req-1` references/fair-hiring-rules.md, support 0.6935
   - Claim: Questions that reveal protected traits, such as ones about club memberships, should be avoided unless a business need justifies them.
   - Cited `hr-eeoc-practices-03`: EEOC's rule for pre-employment questions: ask only what is needed to judge whether someone is qualified. Employers may not ask about disability before an offer, should avoid questions (such as club memberships) that reveal protected traits unless a business need justifies them, and should not ask for a photo until an offer has been accepted.
   - [ ] supported

5. `seed:marketing-strategist/req-1` references/us-ftc-advertising-basics.md, support 0.7384
   - Claim: The FTC's business guidance applies these basics to every medium, including online ads.
   - Cited `mkt-ftc-advertising-01`: Under US law, advertising must be truthful and not misleading, and an advertiser needs evidence that backs up its claims before it makes them. The FTC's business guidance applies these basics to every medium, online ads included.
   - [ ] supported

6. `seed:marketing-strategist/req-1` references/us-email-rules.md, support 0.8402
   - Claim: The opt-out mechanism must remain functional for at least 30 days after the email is sent.
   - Cited `mkt-can-spam-02`: Each commercial email must include a valid physical postal address and a clear way to opt out of future email. Opt-out requests must be honoured within 10 business days, the opt-out mechanism must keep working for at least 30 days after sending, and a business stays responsible even when another company sends its email marketing.
   - [ ] supported

7. `seed:marketing-strategist/req-1` references/uk-cap-code-basics.md, support 0.6867
   - Claim: The Code's main principle is that marketing should be lawful, decent, honest and truthful.
   - Cited `mkt-asa-cap-code-01`: In the UK, non-broadcast marketing, including online ads, brand and influencer posts on social media, direct marketing and sales promotions, falls under the CAP Code. The Committee of Advertising Practice writes it and the Advertising Standards Authority enforces it. Its central rule is that marketing must be legal, decent, honest and truthful.
   - [ ] supported

8. `seed:data-analyst/req-1` references/communicating-results.md, support 0.6758
   - Claim: Bars suit comparisons, scatterplots or heat maps suit correlation, histograms suit distributions, and choropleths suit maps.
   - Cited `data-ct-viz-02`: Pick the points or trends that tell the story, give each chart one clear purpose, then match the chart to the job: lines or bars for change over time, pie or stacked bars for parts of a whole, bars for comparisons, scatterplots or heat maps for correlation, histograms for distributions and choropleths for maps.
   - [ ] supported

9. `seed:data-analyst/req-1` references/analytics-service-principles.md, support 0.6483 **(weakly supported)**
   - Claim: Analysts agree the research questions and the scope with stakeholders before doing the work.
   - Cited `data-alx-analytics-01`: The City of Alexandria's analytics office aims to turn data into better policy, investment and services. Its guidelines start from the organisation's priority questions and from what end users need: analysts agree research questions and scope with stakeholders, and treat the user's need, not a chosen tool, as the starting point.
   - [ ] supported

10. `seed:data-analyst/req-1` references/communicating-results.md, support 0.7033
   - Claim: Label data directly and use plain words.
   - Cited `data-ct-viz-03`: For clarity the guidelines advise removing clutter such as borders, gridlines and repeated labels, writing a title a newcomer understands (often the main finding), labelling data directly, using plain words, and testing a draft on someone who does not know the data well.
   - [ ] supported


Usage: 54 calls, 144543 input / 30105 output tokens, $0.5901 (budget $1.1).

## Run rule (decided 2026-11-30 by the AI Lead, before Run A and Run B; added to this report by hand)

The E17 pilot (`architect-dev-e2e-2026-11-30`) showed that, end to end, the analyzer can name a subdomain that matches no fixture passage tag (d-07: `medical/discharge-instructions` against `medical/patient-education`; retrieval matches an equal domain or a path prefix only), so that skill is designed without sources. Decided before either seed run:

- Run A (`architect-seed-e2e-2026-11-30`, end to end, as-shipped config at a499bab): the as-shipped baseline and the analyze step (safety + analysis) of each skill. Its AI-12 and AI-13 verdicts do not count.
- Run B (`architect-seed-2026-11-30`, labels mode, exactly E15's setup, tuned config at 7044347): the AI-12/AI-13 re-gate for the writers on Haiku.
- AI-20's cost per skill = Run B's design and writers + Run A's analyze step for the same skill; its latency the same way.

Not a gate: the spot-check above was not done (the AI Lead's decision, 2026-11-30), so the AI-13 line stays "pending". 7 of 10 skills found no passages end to end (the gap above), so AI-12 fails here for that reason.
