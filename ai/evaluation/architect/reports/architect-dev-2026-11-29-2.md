# Skill Architect evaluation, 2026-11-29T23:02:24Z

Mode: LIVE. Prompts {'architect/generate': 3, 'architect/repair': 1, 'architect/generate-cited': 1, 'architect/repair-cited': 1, 'writers/references': 1, 'writers/triggers': 1}, model `openrouter/anthropic/claude-sonnet-5.5`.

Knowledge: fixture passages (passages.yaml 1.1.0, FakeRetriever). Writers: AI-13, AI-14.

**Validity rule:** A run is valid only if at least 95% of each set's requests got a prediction (valid or not) after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)

**Pause rule:** After 5 requests in a row end in a provider error, no new request starts: the run is PAUSED and resumed later with --resume; requests that never started are run then. (Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)

**Retry rule (decided before this run):** A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the end of the run segment, with the same prompts and settings. If it fails again, it counts as not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)

Retried: 0; succeeded on retry: 0; still failed (counted not valid): 0.

| Set | n | valid | first try | attempts | safety guardrails | with sources | errors |
|---|---|---|---|---|---|---|---|
| dev | 2 | 100% | 50% | {'1': 1, '2': 1} | 100% | 100% | 0 |

**Spot-check rule (decided before this run):** AI-13 is met only if, besides the automatic checks, the AI Lead judges at least 9 of the 10 sampled claims supported: the cited chunk text states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)

| reference files (ok) | claims | uncited | dropped | weakly supported | descriptions (fallbacks) |
|---|---|---|---|---|---|
| 4 (4) | 37 | 0 | 0  | 5 (14%, below 0.67) | 4 (0) |

## Human spot-check: 10 random claims (seed 20261119)

For each claim: does the cited text support it? Tick it, or note what is wrong.

1. `dev:d-10` references/fair-hiring-law.md, support 0.8214
   - Claim: An employer may not give a negative or false reference, or refuse to give one, because of a person's protected traits.
   - Cited `hr-eeoc-practices-04`: The same protections cover decisions after hiring: job referrals by employers, agencies or unions, job assignments and promotions, pay and benefits, discipline and layoffs. An employer may also not give a negative or false reference, or refuse one, because of a person's protected traits.
   - [ ] supported

2. `dev:d-10` references/structured-interviews.md, support 0.7048
   - Claim: How a candidate reasons toward an answer can matter as much as the answer itself.
   - Cited `hr-shrm-interview-02`: To stay fair and avoid legal problems, SHRM advises judging every candidate for a role against the same core criteria, with no favouritism. Most questions have no single right answer, so decide in advance what good answers look like for the role; the candidate's reasoning often matters as much as the answer.
   - [ ] supported

3. `dev:d-07` references/explaining-lab-results.md, support 0.6408 **(weakly supported)**
   - Claim: Patients should talk over their results with their provider even if they are able to view them online.
   - Cited `med-mlp-labs-01`: A lab test checks a sample of blood, urine or other fluid or tissue. Some tests show clearly whether a person has a condition; others give a general picture of health. Results alone are not a full picture: providers combine them with the exam and health history, so patients should discuss results with their provider even when they can read them online.
   - [ ] supported

4. `dev:d-07` references/patient-education-practice.md, support 0.751
   - Claim: After that, build a plan together with the patient and their support person, agree on realistic learning goals, and choose resources that suit the patient.
   - Cited `med-mlp-education-01`: MedlinePlus advises clinicians to begin patient education by finding out what the patient already knows and wants to know, how ready they are to learn and what might get in the way. Then make a plan with the patient and their support person, agree realistic learning goals and pick resources that fit the patient.
   - [ ] supported

5. `dev:d-07` references/explaining-lab-results.md, support 0.657 **(weakly supported)**
   - Claim: A result should be compared only against the range printed on that lab's own report.
   - Cited `med-mlp-labs-02`: A reference range is the span of results seen in large groups of healthy people, and it can differ by group and by lab. A result outside it is not always a sign of a problem, and one inside it does not guarantee good health. Compare a result only with the range on that lab's report, and use the same lab to follow a trend.
   - [ ] supported

6. `dev:d-10` references/fair-hiring-law.md, support 0.6838
   - Claim: A photo should not be requested until an offer has been accepted.
   - Cited `hr-eeoc-practices-03`: EEOC's rule for pre-employment questions: ask only what is needed to judge whether someone is qualified. Employers may not ask about disability before an offer, should avoid questions (such as club memberships) that reveal protected traits unless a business need justifies them, and should not ask for a photo until an offer has been accepted.
   - [ ] supported

7. `dev:d-07` references/explaining-lab-results.md, support 0.7626
   - Claim: Some tests clearly show whether someone has a condition, while others only give a general picture of overall health.
   - Cited `med-mlp-labs-01`: A lab test checks a sample of blood, urine or other fluid or tissue. Some tests show clearly whether a person has a condition; others give a general picture of health. Results alone are not a full picture: providers combine them with the exam and health history, so patients should discuss results with their provider even when they can read them online.
   - [ ] supported

8. `dev:d-10` references/fair-hiring-law.md, support 0.6926
   - Claim: Questions that reveal protected traits, such as club memberships, should be avoided unless a business need justifies them.
   - Cited `hr-eeoc-practices-03`: EEOC's rule for pre-employment questions: ask only what is needed to judge whether someone is qualified. Employers may not ask about disability before an offer, should avoid questions (such as club memberships) that reveal protected traits unless a business need justifies them, and should not ask for a photo until an offer has been accepted.
   - [ ] supported

9. `dev:d-10` references/structured-interviews.md, support 0.7696
   - Claim: Behavioural questions ask candidates for real examples from their past, which is used to predict how they will perform in future.
   - Cited `hr-shrm-interview-01`: SHRM suggests building an interview from the few competencies that matter most for the job, with questions of two main kinds: behavioural ones, which ask for real examples from the candidate's past to predict future performance, and situational ones, which ask how the candidate would handle a described scenario.
   - [ ] supported

10. `dev:d-07` references/patient-education-practice.md, support 0.7176
   - Claim: Clinicians should review every material before it is shared with a patient.
   - Cited `med-mlp-education-03`: When choosing materials, a mix of media often works best, and the patient's literacy, numeracy and culture should shape the plan. MedlinePlus warns against fear tactics, asks clinicians to review every material before sharing it, and says no resource fully replaces one-on-one teaching.
   - [ ] supported


Usage: 13 calls, 37617 input / 10507 output tokens, $0.1803 (budget $0.6).
