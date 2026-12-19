# Skill Architect evaluation, 2026-11-29T23:07:04Z

Mode: LIVE. Prompts {'architect/generate': 3, 'architect/repair': 1, 'architect/generate-cited': 1, 'architect/repair-cited': 1, 'writers/references': 1, 'writers/triggers': 1}, model `openrouter/anthropic/claude-sonnet-5.5`.

Knowledge: fixture passages (passages.yaml 1.1.0, FakeRetriever). Writers: AI-13, AI-14.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

**AI-12 (all 10 seed skills generated with sources): PASSED**

| Set | n | valid | first try | attempts | safety guardrails | with sources | errors |
|---|---|---|---|---|---|---|---|
| seed | 10 | 100% | 90% | {'1': 9, '2': 1} | 100% | 100% | 0 |

**Spot-check rule (decided before this run):** AI-13 is met only if, besides the automatic checks, the AI Lead judges at least 9 of the 10 sampled claims supported: the cited chunk text states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)

**AI-13 (no uncited claims in the seed reference files): PASSED**

| reference files (ok) | claims | uncited | dropped | weakly supported | descriptions (fallbacks) |
|---|---|---|---|---|---|
| 22 (22) | 195 | 0 | 0  | 25 (13%, below 0.67) | 20 (0) |

## Human spot-check: 10 random claims (seed 20261119)

For each claim: does the cited text support it? Tick it, or note what is wrong.

Reviewed by ziad on 2026-11-30: 10 of 10 supported.

1. `seed:marketing-strategist/req-1` references/uk-cap-code-basics.md, support 0.9052
   - Claim: The CAP Code governs non-broadcast marketing in the UK, such as online ads, social media posts from brands and influencers, direct marketing and sales promotions.
   - Cited `mkt-asa-cap-code-01`: In the UK, non-broadcast marketing, including online ads, brand and influencer posts on social media, direct marketing and sales promotions, falls under the CAP Code. The Committee of Advertising Practice writes it and the Advertising Standards Authority enforces it. Its central rule is that marketing must be legal, decent, honest and truthful.
   - [x] supported

2. `seed:write-press-release/req-1` references/release-structure.md, support 0.7258
   - Claim: Put the most important fact in the first sentence, and cover who, what, where, when and why early in the text.
   - Cited `pr-uw-release-02`: The guide's checklist: mark it for immediate release with the date, write a punchy headline, put the most important fact in the first sentence, cover who, what, where, when and why early, keep it to one page (attach a background briefing if needed), mention good photo opportunities and always give a contact name and phone number.
   - [x] supported

3. `seed:marketing-strategist/req-1` references/us-ftc-advertising-basics.md, support 0.8765
   - Claim: The FTC groups its advertising guidance by subject, with pages covering areas like health, environmental, and Made in USA claims, as well as endorsements, reviews, and online advertising.
   - Cited `mkt-ftc-advertising-02`: The FTC's advertising guidance is organised by topic, for example health claims, environmental claims, "Made in USA" claims, endorsements and reviews, and online advertising. Before a campaign goes live, check the topic page that matches the kind of claim the campaign makes.
   - [x] supported

4. `seed:write-press-release/req-1` references/release-structure.md, support 0.6929
   - Claim: Mention good photo opportunities.
   - Cited `pr-uw-release-02`: The guide's checklist: mark it for immediate release with the date, write a punchy headline, put the most important fact in the first sentence, cover who, what, where, when and why early, keep it to one page (attach a background briefing if needed), mention good photo opportunities and always give a contact name and phone number.
   - [x] supported

5. `seed:review-nda/req-1` references/contract-basics.md, support 0.7732
   - Claim: The Uniform Commercial Code governs sales of goods, while the CISG covers cross-border sales.
   - Cited `legal-lii-contract-02`: US contract law comes mostly from state common law, supplemented by statutes such as the Statute of Frauds, which requires some contracts to be in writing. The Uniform Commercial Code governs sales of goods, and the CISG covers cross-border sales. Even informal agreements can bind when the elements of a contract are present.
   - [x] supported

6. `seed:data-analyst/req-1` references/visualization-and-communication.md, support 0.7219
   - Claim: For change over time, use lines or bars.
   - Cited `data-ct-viz-02`: Pick the points or trends that tell the story, give each chart one clear purpose, then match the chart to the job: lines or bars for change over time, pie or stacked bars for parts of a whole, bars for comparisons, scatterplots or heat maps for correlation, histograms for distributions and choropleths for maps.
   - [x] supported

7. `seed:ai-engineer/req-1` references/llm-evaluation-practice.md, support 0.6629 **(weakly supported)**
   - Claim: Human grading offers the greatest flexibility but is slow.
   - Cited `ai-claude-evals-02`: Make evaluations task-specific, mirror real inputs including edge cases, and automate grading where you can; many automatically graded questions beat a few graded by hand. Code-based grading (exact or string match) is fastest and most reliable, human grading is most flexible but slow, and LLM-based grading works well with a clear rubric.
   - [x] supported

8. `seed:explain-medical-results/req-1` references/lab-results-basics.md, support 0.6379 **(weakly supported)**
   - Claim: Patients should discuss results with their provider even when they are able to read them online.
   - Cited `med-mlp-labs-01`: A lab test checks a sample of blood, urine or other fluid or tissue. Some tests show clearly whether a person has a condition; others give a general picture of health. Results alone are not a full picture: providers combine them with the exam and health history, so patients should discuss results with their provider even when they can read them online.
   - [x] supported

9. `seed:review-nda/req-1` references/nda-basics.md, support 0.842
   - Claim: A breach of an NDA can result in substantial damages, and the other party may be able to obtain a preliminary injunction.
   - Cited `legal-lii-nda-03`: Breaching an NDA can lead to substantial damages, and the other party may obtain a preliminary injunction. An NDA can also be breached without revealing secrets if it sets other duties, such as not publicly criticising a former employer. Many NDAs end after a stated period.
   - [x] supported

10. `seed:write-press-release/req-1` references/release-structure.md, support 0.8294
   - Claim: The guide frames a press release as a short pitch rather than a full article.
   - Cited `pr-uw-release-01`: Newsrooms receive far more material than they can use, so a press release has to catch an editor's eye, give a reporter something useful and show that the event is genuinely newsworthy. The guide treats the release as a short pitch, not a full article.
   - [x] supported


Usage: 66 calls, 161083 input / 43314 output tokens, $0.7553 (budget $3.0).

## Limitation (added 2026-11-30, by hand)

Measured on the fixture passages (`tests/fixtures/knowledge/passages.yaml` 1.1.0, the FakeRetriever, `SKILLFORGE_RETRIEVER=fake`) with a live model, not on the real retriever: DE's knowledge store does not hold the seed domains yet. AI-12 and AI-13 are met on those passages. A seed run on the real retriever follows once the store holds them.
