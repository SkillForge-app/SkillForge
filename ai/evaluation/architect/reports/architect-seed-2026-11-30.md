# Skill Architect evaluation, 2026-11-30T10:53:49Z

Mode: LIVE. Prompts {'architect/generate': 3, 'architect/repair': 1, 'architect/generate-cited': 1, 'architect/repair-cited': 1, 'writers/references': 2, 'writers/triggers': 2}, model `openrouter/anthropic/claude-sonnet-5.5`, writers `openrouter/anthropic/claude-haiku-5.5`.

Knowledge: fixture passages (passages.yaml 1.1.0, FakeRetriever). Writers: AI-13, AI-14.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

**AI-12 (all 10 seed skills generated with sources): PASSED**

| Set | n | valid | first try | attempts | safety guardrails | with sources | errors |
|---|---|---|---|---|---|---|---|
| seed | 10 | 100% | 80% | {'1': 8, '2': 2} | 100% | 100% | 0 |

**Spot-check rule (decided before this run):** AI-13 is met only if, besides the automatic checks, the AI Lead judges at least 9 of the 10 sampled claims supported: the cited chunk text states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)

**AI-13 (no uncited claims in the seed reference files): PASSED**

| reference files (ok) | claims | uncited | dropped | weakly supported | descriptions (fallbacks) |
|---|---|---|---|---|---|
| 22 (22) | 173 | 0 | 2 {'copied_text': 2} | 24 (14%, below 0.67) | 20 (0) |

## Human spot-check: 10 random claims (seed 20261119)

For each claim: does the cited text support it? Tick it, or note what is wrong.

Reviewed by ziad on 2026-11-30: 10 of 10 supported.

1. `seed:review-nda/req-1` references/nda-basics.md, support 0.715
   - Claim: Revealing protected material in spite of an NDA counts as a contract violation, and the agreement may last forever or stop on a set date.
   - Cited `legal-lii-nda-01`: Under US contract law, a non-disclosure agreement binds the people who sign it to keep certain information confidential and not share it with anyone the agreement does not authorise. NDAs commonly protect trade secrets, negotiations and client information. Disclosure despite one is a breach of contract; an NDA may run indefinitely or have an end date.
   - [x] supported

2. `seed:review-nda/req-1` references/contract-fundamentals.md, support 0.6922
   - Claim: Even informal agreements can be binding when the elements of a contract are present.
   - Cited `legal-lii-contract-02`: US contract law comes mostly from state common law, supplemented by statutes such as the Statute of Frauds, which requires some contracts to be in writing. The Uniform Commercial Code governs sales of goods, and the CISG covers cross-border sales. Even informal agreements can bind when the elements of a contract are present.
   - [x] supported

3. `seed:write-press-release/req-1` references/press-release-basics.md, support 0.838
   - Claim: A press release works as a brief pitch rather than a complete article.
   - Cited `pr-uw-release-01`: Newsrooms receive far more material than they can use, so a press release has to catch an editor's eye, give a reporter something useful and show that the event is genuinely newsworthy. The guide treats the release as a short pitch, not a full article.
   - [x] supported

4. `seed:explain-medical-results/req-1` references/lab-results-basics.md, support 0.8828
   - Claim: A reference range is the span of results found in large groups of healthy people.
   - Cited `med-mlp-labs-02`: A reference range is the span of results seen in large groups of healthy people, and it can differ by group and by lab. A result outside it is not always a sign of a problem, and one inside it does not guarantee good health. Compare a result only with the range on that lab's report, and use the same lab to follow a trend.
   - [x] supported

5. `seed:ai-engineer/req-1` references/ai-risk-management.md, support 0.8206
   - Claim: A Generative AI Profile, NIST AI 600-1, dating from July 2024, helps organisations spot the distinct risks of generative systems and pick actions to address them.
   - Cited `ai-nist-ai-rmf-02`: The AI RMF organises risk management into four functions: Govern, Map, Measure and Manage. NIST also publishes a companion Playbook and, since July 2024, a Generative AI Profile (NIST AI 600-1) that helps organisations identify the particular risks of generative AI and the actions that manage them.
   - [x] supported

6. `seed:explain-medical-results/req-1` references/lab-results-basics.md, support 0.6686 **(weakly supported)**
   - Claim: Hard exercise, menstruation, and skipping required preparation such as fasting can also affect lab results.
   - Cited `med-mlp-labs-03`: Negative means the test did not find what it looked for, positive means it did, and inconclusive means it could not tell, which usually leads to a repeat test. No test is perfect: false positives and false negatives happen. Food, medicines, supplements, hard exercise, menstruation or skipped preparation such as fasting can affect results.
   - [x] supported

7. `seed:small-business-budgeting/req-1` references/sba-finance-planning.md, support 0.7514
   - Claim: SBA-guaranteed loans are described as suited to creditworthy owners who cannot obtain conventional financing.
   - Cited `fin-sba-finances-02`: The SBA's free Financing Your Business course compares loans, grants, venture capital and crowdfunding and ends with a worksheet for assessing your own needs. SBA-guaranteed loans suit creditworthy owners who cannot get conventional financing, and the Lender Match tool connects them with participating lenders to compare rates, terms and fees.
   - [x] supported

8. `seed:marketing-strategist/req-1` references/ftc-advertising-basics.md, support 0.7427
   - Claim: The FTC's business guidance applies these basics to every medium, including online advertising.
   - Cited `mkt-ftc-advertising-01`: Under US law, advertising must be truthful and not misleading, and an advertiser needs evidence that backs up its claims before it makes them. The FTC's business guidance applies these basics to every medium, online ads included.
   - [x] supported

9. `seed:incident-postmortem/req-1` references/postmortem-template-practice.md, support 0.7675
   - Claim: The template records who responded, including the incident commander and scribe, along with a timeline in UTC of the main moments.
   - Cited `inc-pd-postmortem-03`: Impact is recorded with exact numbers: minutes at each severity level, share of notifications delivered late, events dropped, accounts and users affected and support tickets raised. The template also lists the responders (incident commander, scribe, others) and a UTC timeline of key moments, each linked to the logs or tools behind it.
   - [x] supported

10. `seed:ai-engineer/req-1` references/llm-evaluation-practice.md, support 0.6769
   - Claim: An LLM application is usually judged on several criteria at once, covering faithfulness to the task, steadiness of output, pertinence, style, data protection, handling of supplied context, response speed and cost.
   - Cited `ai-claude-evals-01`: Good success criteria are specific, measurable, achievable and relevant: instead of "classify sentiment well", set a target such as a minimum F1 score on a held-out test set. Most uses need several criteria, for example task fidelity, consistency, relevance, tone, privacy, use of context, latency and price.
   - [x] supported


Usage: 71 calls, 177743 input / 54749 output tokens, $0.3973 (budget $0.75).

## Run rule (decided 2026-11-30 by the AI Lead, before Run A and Run B; added to this report by hand)

The E17 pilot (`architect-dev-e2e-2026-11-30`) showed that, end to end, the analyzer can name a subdomain that matches no fixture passage tag (d-07: `medical/discharge-instructions` against `medical/patient-education`; retrieval matches an equal domain or a path prefix only), so that skill is designed without sources. Decided before either seed run:

- Run A (`architect-seed-e2e-2026-11-30`, end to end, as-shipped config at a499bab): the as-shipped baseline and the analyze step (safety + analysis) of each skill. Its AI-12 and AI-13 verdicts do not count.
- Run B (`architect-seed-2026-11-30`, labels mode, exactly E15's setup, tuned config at 7044347): the AI-12/AI-13 re-gate for the writers on Haiku.
- AI-20's cost per skill = Run B's design and writers + Run A's analyze step for the same skill; its latency the same way.
