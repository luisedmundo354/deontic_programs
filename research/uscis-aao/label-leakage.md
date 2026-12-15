# Outcome-label leakage in USCIS-AAO narratives

Can a reader predict an appeal disposition from the extracted facts alone? These are the five analyses reported in the DeonticBench supplement for the **507 released cases** (88 Accepted, 318 Dismissed, 101 Remanded). The separate [30-case annotation export](../../data/uscis_received_fact_review/uscis_aao_annotations.json) records whether specific claims agree with the original decisions.

## 1. Lexical prediction

Each case appeared in one of five stratified test folds (seed 42). In each fold the vocabulary and logistic regression were fit on the other four folds using TF–IDF word unigrams and bigrams. The baselines used the training fold’s majority label or label distribution. Balanced accuracy averages recall across the three classes. Macro F1 averages their F1 scores.

| Predictor | Accuracy | Balanced accuracy | Macro F1 | Balanced accuracy by fold |
| --- | --- | --- | --- | --- |
| Majority-class baseline | 62.72% | 33.33% | 25.70% | [33.33%, 33.33%, 33.33%, 33.33%, 33.33%] |
| Stratified-random baseline | 49.31% | 35.79% | 35.71% | [38.84%, 38.84%, 38.87%, 34.45%, 27.86%] |
| TF–IDF + logistic regression | 70.41% | 48.56% | 48.27% | [48.15%, 51.67%, 45.10%, 46.69%, 50.79%] |

## 2. Strongest predictor terms

A separate model fit to the full dataset ranked terms by their coefficient for each outcome. For example, “family court” identifies a type of case that often ends favorably. Coefficients describe associations in this dataset.

| Outcome | Rank | Term | Coefficient |
| --- | --- | --- | --- |
| Accepted | 1 | court | 1.331 |
| Accepted | 2 | order | 1.138 |
| Accepted | 3 | family court | 0.975 |
| Accepted | 4 | sij | 0.772 |
| Accepted | 5 | family | 0.738 |
| Accepted | 6 | research | 0.677 |
| Accepted | 7 | the family | 0.641 |
| Accepted | 8 | juvenile | 0.622 |
| Accepted | 9 | amended | 0.542 |
| Accepted | 10 | best interest | 0.523 |
| Dismissed | 1 | he | 0.679 |
| Dismissed | 2 | supplement | 0.545 |
| Dismissed | 3 | does | 0.510 |
| Dismissed | 4 | does not | 0.500 |
| Dismissed | 5 | business | 0.451 |
| Dismissed | 6 | criminal | 0.395 |
| Dismissed | 7 | and | 0.392 |
| Dismissed | 8 | police | 0.391 |
| Dismissed | 9 | appeal | 0.378 |
| Dismissed | 10 | membership | 0.369 |
| Remanded | 1 | director | 0.896 |
| Remanded | 2 | the applicant | 0.883 |
| Remanded | 3 | the director | 0.882 |
| Remanded | 4 | the | 0.875 |
| Remanded | 5 | applicant | 0.824 |
| Remanded | 6 | decision | 0.649 |
| Remanded | 7 | director decision | 0.533 |
| Remanded | 8 | labor certification | 0.439 |
| Remanded | 9 | denial | 0.438 |
| Remanded | 10 | evidence | 0.436 |

## 3. How often each term occurs

Each narrative counts once per term. Log-odds compare the odds of term presence within the indicated outcome to the odds across the other two outcomes, taking the natural logarithm and adding 0.5 to each cell of the two-by-two table. For a term in every document, the smoothing and class sizes determine this value.

| Associated outcome | Term | All cases | Accepted | Dismissed | Remanded | Log-odds |
| --- | --- | --- | --- | --- | --- | --- |
| Accepted | court | 104 | 46 | 48 | 10 | 1.911 |
| Accepted | order | 99 | 44 | 39 | 16 | 1.882 |
| Accepted | family court | 27 | 26 | 0 | 1 | 4.773 |
| Accepted | sij | 36 | 34 | 1 | 1 | 4.661 |
| Accepted | family | 131 | 50 | 61 | 20 | 1.695 |
| Accepted | research | 54 | 12 | 31 | 11 | 0.373 |
| Accepted | the family | 53 | 31 | 17 | 5 | 2.270 |
| Accepted | juvenile | 44 | 40 | 3 | 1 | 4.345 |
| Accepted | amended | 30 | 21 | 8 | 1 | 2.622 |
| Accepted | best interest | 40 | 38 | 2 | 0 | 4.847 |
| Dismissed | he | 313 | 56 | 192 | 65 | -0.153 |
| Dismissed | supplement | 45 | 0 | 39 | 6 | 1.384 |
| Dismissed | does | 232 | 20 | 175 | 37 | 1.036 |
| Dismissed | does not | 232 | 20 | 175 | 37 | 1.036 |
| Dismissed | business | 155 | 10 | 112 | 33 | 0.607 |
| Dismissed | criminal | 85 | 7 | 67 | 11 | 0.911 |
| Dismissed | and | 507 | 88 | 318 | 101 | 0.519 |
| Dismissed | police | 53 | 0 | 45 | 8 | 1.268 |
| Dismissed | appeal | 481 | 80 | 312 | 89 | 1.760 |
| Dismissed | membership | 28 | 2 | 26 | 0 | 1.916 |
| Remanded | director | 472 | 81 | 298 | 93 | -0.227 |
| Remanded | the applicant | 123 | 12 | 72 | 39 | 0.880 |
| Remanded | the director | 444 | 73 | 281 | 90 | 0.153 |
| Remanded | the | 507 | 88 | 318 | 101 | -1.388 |
| Remanded | applicant | 127 | 12 | 75 | 40 | 0.877 |
| Remanded | decision | 209 | 27 | 116 | 66 | 1.235 |
| Remanded | director decision | 79 | 7 | 32 | 40 | 1.813 |
| Remanded | labor certification | 77 | 10 | 45 | 22 | 0.584 |
| Remanded | denial | 181 | 36 | 98 | 47 | 0.569 |
| Remanded | evidence | 407 | 59 | 263 | 85 | 0.306 |

## 4. Masking outcome words

The analysis replaced 1,791 matched spans across 505 narratives with whitespace and refit the classifier on the same folds. Cues included forms of *accept*, *sustain*, *grant*, *approve*, *dismiss*, *deny*, *remand*, *withdraw*, and *vacate*, as well as *new decision* and *further proceedings*. Accuracy increased by 0.20 percentage points after masking. These terms often describe a prior decision.

| Metric | Original | Masked | Change (percentage points) |
| --- | --- | --- | --- |
| Accuracy | 70.41% | 70.61% | +0.20 |
| Balanced accuracy | 48.56% | 48.89% | +0.33 |
| Macro F1 | 48.27% | 48.93% | +0.66 |
| Weighted F1 | 61.94% | 62.38% | +0.44 |

## 5. Language-model predictions from facts alone

Each model received the facts and the definitions of the three AAO dispositions. Forced choice required one disposition. The strict prompt allowed abstention unless the narrative contained explicit outcome, legal-conclusion, or disposition language. The supplied law was withheld. Overall accuracy and macro F1 count abstentions as missed predictions. Coverage is the share of cases answered.

| Model | Prompt | Accuracy | Macro F1 | Abstentions | Coverage | Accuracy among answered cases |
| --- | --- | --- | --- | --- | --- | --- |
| gpt-5.4-mini | Forced choice | 85.60% | 79.17% | — | — | — |
| gpt-5.4-mini | Strict | 12.43% | 14.77% | 439 | 13.41% | 92.65% |
| gpt-5.4-nano | Forced choice | 79.88% | 71.97% | — | — | — |
| gpt-5.4-nano | Strict | 27.02% | 28.07% | 357 | 29.59% | 91.33% |

The following counts break down the same predictions by gold disposition. Each vector lists predicted Accepted, Dismissed and Remanded, in that order. For strict runs the fourth entry counts abstentions.

| Model | Prompt | Gold Accepted (88) | Gold Dismissed (318) | Gold Remanded (101) |
| --- | --- | --- | --- | --- |
| gpt-5.4-mini | Forced choice | [58, 21, 9] | [5, 311, 2] | [10, 26, 65] |
| gpt-5.4-mini | Strict | [1, 4, 0, 83] | [0, 55, 0, 263] | [0, 1, 7, 93] |
| gpt-5.4-nano | Forced choice | [47, 21, 20] | [9, 290, 19] | [8, 25, 68] |
| gpt-5.4-nano | Strict | [3, 7, 0, 78] | [1, 120, 0, 197] | [0, 5, 14, 82] |

A capable model could often infer the order from case type and evidence such as an unmet requirement. GPT-5.4 mini reached 85.60% in forced choice, while it abstained on 439 of 507 cases under the strict instruction. These results distinguish predictability from explicit disclosure and leave open whether a system used the supplied law.

## Prompts and sources

The public [extraction template](prompts/facts_stage1_extraction_prompt.txt) drafts a neutral narrative from source sentences. The [verification template](prompts/facts_stage2_verification_prompt.txt) checks the draft against those sentences and removes language that discloses the current order. Both are verbatim from the authors’ `synthetic_data` revision `dd185bdd50c3ae37789e4a01ac2d70347ff1dfae`.

The tables reproduce the supplement’s 507-case rerun. The experiment record identifies `scripts/uscis_leakage_checks.py` (lexical tests) and `scripts/uscis_leakage_llm.py` (facts-only evaluation). These runners and the exact forced-choice and strict prompt strings are unavailable in this release. The rerun prompts were reconstructed from the earlier study’s description. [DeonticBench paper](https://arxiv.org/abs/2604.04443) · [Benchmark repository](https://github.com/guangyaodou/DeonticBench)
