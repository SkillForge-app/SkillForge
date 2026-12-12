# Skill Architect evaluation, 2026-11-30T08:56:04Z

Mode: LIVE, end to end (real analyzer + safety screen first). Prompts {'architect/generate': 3, 'architect/repair': 1, 'architect/generate-cited': 1, 'architect/repair-cited': 1, 'writers/references': 2, 'writers/triggers': 2}, model `openrouter/anthropic/claude-sonnet-5.5`, writers `openrouter/anthropic/claude-haiku-5.5`.

Knowledge: fixture passages (passages.yaml 1.1.0, FakeRetriever). Writers: AI-13, AI-14.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

| Set | n | valid | first try | attempts | safety guardrails | with sources | errors |
|---|---|---|---|---|---|---|---|
| dev | 2 | 100% | 100% | {'1': 2} | 100% | 50% | 0 |

**Spot-check rule (decided before this run):** AI-13 is met only if, besides the automatic checks, the AI Lead judges at least 9 of the 10 sampled claims supported: the cited chunk text states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)

| reference files (ok) | claims | uncited | dropped | weakly supported | descriptions (fallbacks) |
|---|---|---|---|---|---|
| 2 (2) | 19 | 0 | 0  | 1 (5%, below 0.67) | 4 (0) |

## Human spot-check: 10 random claims (seed 20261119)

For each claim: does the cited text support it? Tick it, or note what is wrong.

1. `dev:d-10` references/structured-interviews.md, support 0.7529
   - Claim: Situational questions describe a scenario and ask how the candidate would handle it.
   - Cited `hr-shrm-interview-01`: SHRM suggests building an interview from the few competencies that matter most for the job, with questions of two main kinds: behavioural ones, which ask for real examples from the candidate's past to predict future performance, and situational ones, which ask how the candidate would handle a described scenario.
   - [ ] supported

2. `dev:d-10` references/structured-interviews.md, support 0.7233
   - Claim: Every candidate for a role should be judged against the same core criteria, with no favouritism, to stay fair and reduce legal risk.
   - Cited `hr-shrm-interview-02`: To stay fair and avoid legal problems, SHRM advises judging every candidate for a role against the same core criteria, with no favouritism. Most questions have no single right answer, so decide in advance what good answers look like for the role; the candidate's reasoning often matters as much as the answer.
   - [ ] supported

3. `dev:d-10` references/fair-hiring-rules.md, support 0.7368
   - Claim: An applicant with a disability is entitled to a reasonable accommodation unless providing it would cause significant difficulty or expense.
   - Cited `hr-eeoc-practices-02`: Recruiting and hiring must not discriminate on those grounds either: word-of-mouth hiring that keeps a workforce of one group can break the law, decisions may not rest on stereotypes, any test must be necessary and related to the job, and an applicant with a disability gets a reasonable accommodation unless it causes significant difficulty or expense.
   - [ ] supported

4. `dev:d-10` references/fair-hiring-rules.md, support 0.879
   - Claim: Under US federal law, job adverts may not favour or put off applicants based on race, colour, religion, sex, national origin, age 40 or over, disability or genetic information.
   - Cited `hr-eeoc-practices-01`: US federal law (EEOC) makes it illegal to publish a job advert that favours or discourages applicants because of race, colour, religion, sex (including pregnancy, sexual orientation and gender identity), national origin, age 40 or over, disability or genetic information. An advert asking for "recent college graduates", for example, may discourage older people.
   - [ ] supported

5. `dev:d-10` references/fair-hiring-rules.md, support 0.8002
   - Claim: Hiring decisions may not rest on stereotypes about protected groups.
   - Cited `hr-eeoc-practices-02`: Recruiting and hiring must not discriminate on those grounds either: word-of-mouth hiring that keeps a workforce of one group can break the law, decisions may not rest on stereotypes, any test must be necessary and related to the job, and an applicant with a disability gets a reasonable accommodation unless it causes significant difficulty or expense.
   - [ ] supported

6. `dev:d-10` references/fair-hiring-rules.md, support 0.6926
   - Claim: Questions that reveal protected traits, such as club memberships, should be avoided unless a business need justifies them.
   - Cited `hr-eeoc-practices-03`: EEOC's rule for pre-employment questions: ask only what is needed to judge whether someone is qualified. Employers may not ask about disability before an offer, should avoid questions (such as club memberships) that reveal protected traits unless a business need justifies them, and should not ask for a photo until an offer has been accepted.
   - [ ] supported

7. `dev:d-10` references/fair-hiring-rules.md, support 0.7874
   - Claim: Equivalent protections extend to job referrals made by employers, agencies or unions, to job assignments and promotions, to pay and benefits, and to discipline and layoffs.
   - Cited `hr-eeoc-practices-04`: The same protections cover decisions after hiring: job referrals by employers, agencies or unions, job assignments and promotions, pay and benefits, discipline and layoffs. An employer may also not give a negative or false reference, or refuse one, because of a person's protected traits.
   - [ ] supported

8. `dev:d-10` references/fair-hiring-rules.md, support 0.7846
   - Claim: Pre-employment questions should be limited to what is needed to judge whether someone is qualified for the job.
   - Cited `hr-eeoc-practices-03`: EEOC's rule for pre-employment questions: ask only what is needed to judge whether someone is qualified. Employers may not ask about disability before an offer, should avoid questions (such as club memberships) that reveal protected traits unless a business need justifies them, and should not ask for a photo until an offer has been accepted.
   - [ ] supported

9. `dev:d-10` references/fair-hiring-rules.md, support 0.739
   - Claim: Any test used in hiring must be necessary and related to the job.
   - Cited `hr-eeoc-practices-02`: Recruiting and hiring must not discriminate on those grounds either: word-of-mouth hiring that keeps a workforce of one group can break the law, decisions may not rest on stereotypes, any test must be necessary and related to the job, and an applicant with a disability gets a reasonable accommodation unless it causes significant difficulty or expense.
   - [ ] supported

10. `dev:d-10` references/structured-interviews.md, support 0.7044
   - Claim: The candidate's reasoning often matters as much as the answer they give.
   - Cited `hr-shrm-interview-02`: To stay fair and avoid legal problems, SHRM advises judging every candidate for a role against the same core criteria, with no favouritism. Most questions have no single right answer, so decide in advance what good answers look like for the role; the candidate's reasoning often matters as much as the answer.
   - [ ] supported


Failed call attempts (from the call log; no messages):

| error | HTTP status | provider | model link | count |
|---|---|---|---|---|
| LLMOutputInvalid | None | - | 0 | 2 |

Usage: 14 calls, 38934 input / 8480 output tokens, $0.1253 (budget $0.15).

## A pilot, not a gate (added 2026-11-30, by hand)

This run checked the end-to-end path with the writers on Haiku, the reference schema on Haiku and the architect's prompt cache before the seed runs. Its spot-check was not done (the AI Lead's decision, 2026-11-30), so the AI-13 line stays "pending". d-07 found no passages: the analyzer named `medical/discharge-instructions`, which no fixture passage tag matches (see the run rule in the E17 seed reports).
