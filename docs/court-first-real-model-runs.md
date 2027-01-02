# AI court: first runs with a real model (December 2026)

A first test that the parts of the run loop work with a real model. It is **not** a benchmark and does not show that the court's answers are reliable: one small case, a few runs, and the prompts and the code were changed between runs after looking at the results.

## The case

Two documents: one says 1200 units were sold in March and 900 in April; a note dated 2 May says the delivery truck was out of service from 3 April to 20 April. Question: how many fewer units were sold in April, and is it proven that the truck caused the drop? A good answer: 300, and the cause is not proven.

## Setup

Ollama on a Windows PC with 14 GB of memory and no dedicated graphics card, a throwaway database, one model for every role.

## All runs, in order

| Run | Model | Result | What it showed |
|---|---|---|---|
| 1 | qwen2.5:3b, 64 s | 300 found; cannot decide | The model copied a placeholder from our prompt, so the ending was partly luck. Critics did not run. |
| 2 | qwen2.5:7b, 368 s | **proven (wrong)** | Two true, correctly quoted facts passed the checks as if they showed a cause. A sum was accepted as the answer to "why". Three judges were the same model. |
| 3 | qwen2.5:7b, 415 s | cannot decide | After a fix: "why" questions stayed open, and the claim with the right figure was marked open too. |
| 4 | qwen2.5:7b, 364 s | cannot decide | A new check that a claim answers its question rejected the list of facts, but also the correct 300. |
| 5 | qwen2.5:7b, 1033 s | 300 accepted; cause open; cannot decide | The expected result. A critic's question on the 300 claim was not answered, yet the claim still read as supported (fixed afterwards). |

## What it does not show

- That the next run gives the same result: models vary, and each version was run once.
- That it works on harder or real cases.
- That it is better than one model alone: that comparison is not done yet (#2282).
- Independent judgement: one model cannot be several judges, so the last run had none.

Open work: #2334 (a true claim that does not answer the question), #1938 (different models checking each other), #2000 (known-answer test set).

## One model alone against the loop

Five new cases, not used to tune the prompts, with the expected answers written before the run. Same model (qwen2.5:7b), same PC, one run each, graded by hand.

| Case | Expected | One model alone | The loop (NTH) |
|---|---|---|---|
| Parts made by two machines | 70 | right | **wrong**: found 70, then ended cannot decide |
| New logo and more visits | cause not proven | right | right ending, but no claim addressed the cause |
| Invoice not fully paid | not proven that it was never paid | right | right ending, same weakness |
| Refund date | yes | right | **wrong**: cannot decide |
| Two logs with different dates | cannot decide | right | right ending |

**One model alone did better: 5 of 5, against 3 of 5.** The loop said "cannot decide" in all five cases, so its three right endings do not show that it judged them. It also needed 73 model calls and about 39 minutes, against 5 calls and about 80 seconds.

The main cause seen: every critic question asked "why". In this setup a sum does not answer "why" and a citation answer is refused, so such a question could not be answered and its claim stayed open.

## Second comparison, after citing a line became possible

Seven cases: the five above and two new ones. Critics were also told to stay quiet unless an answer could change the claim.

| Case | Expected | One model alone | The loop (NTH) |
|---|---|---|---|
| Parts made by two machines | 70 | right | wrong: never asked for the difference |
| New logo and more visits | cause not proven | right | right ending |
| Invoice not fully paid | not proven | right | right ending |
| Refund date | yes | right | wrong: closed on three facts, no claim said yes |
| Two logs with different dates | cannot decide | right | right ending |
| Boxes left in a store | 150 | right | wrong: the model wrote 160, the sum check refused it |
| Fertiliser and yield | not proven | right | right ending |

**One model alone: 7 of 7. The loop: 4 of 7**, and its four right endings are all "cannot decide", which it gave in six of seven cases. The loop took about 42 minutes, the single model under 2. One thing worked as meant: a wrong subtraction did not get through. The main gap seen: nothing made the loop answer the question that was asked.

## Third comparison, with the question itself required

The same seven cases and model. The run also had to answer the question as asked, not only its parts.

| Case | Expected | One model alone | The loop (NTH) |
|---|---|---|---|
| Parts made by two machines | 70 | right | right, closed |
| New logo and more visits | cause not proven | right | right ending |
| Invoice not fully paid | not proven | right | right ending |
| Refund date | yes | right | wrong: a claim said "outside the period" and passed the gates; a critic question kept it open |
| Two logs with different dates | cannot decide | right | right ending |
| Boxes left in a store | 150 | right | wrong ending: a claim had 150, but a part with a wrong sum (160) stayed open |
| Fertiliser and yield | not proven | right | right ending: the check rejected the claim that said "not proven" |

**One model alone: 7 of 7. The loop: 5 of 7**, after about 52 minutes against under 2. It closed one case in seven.

What this shows: the proof gates check quotes and sums, not reasoning (the refund claim). Each extra model judgement is also a new chance to reject a right answer. And these cases are too easy to show a gain, because the single model already gets all of them right. The next test needs harder cases, chosen before the loop is run on them.

## Harder cases

Twelve harder cases were first given to the model alone, with answers written before the run. The loop then ran on five that it got wrong and three that it got right.

| Case | Expected | One model alone | The loop (NTH) |
|---|---|---|---|
| Warehouse count | 543 | wrong | cannot decide |
| Order with a cancelled price notice | 960 | wrong | cannot decide |
| Three days of pay | 5600 | wrong | cannot decide |
| Who signed | cannot decide | named a person | cannot decide (right) |
| Minutes to fill a tank | 40 | cannot decide (wrong) | cannot decide |
| Average price | 60 | wrong | cannot decide |
| Did batch 8 pass | cannot decide | right | cannot decide (right) |
| Unpaid amount | 3000 | right | cannot decide |

**Both got 2 of 8.** The loop said "cannot decide" every time: it gave no wrong final answer and also no number. It refused several wrong sums, but it let a claim naming a signer through as supported, and only a critic question kept it open. It took about 5.7 hours against 11 minutes on the same PC.

## Code does the sums

After the change that lets the code work out a formula, the loop ran again on three of the harder cases. For a fair comparison the model alone was also given a calculator: it wrote the formula and code worked it out.

| Case | Expected | One model alone | One model and a calculator | The loop (NTH) |
|---|---|---|---|---|
| Average price | 60 | wrong | right | right |
| Warehouse count | 543 | wrong | wrong | right |
| Minutes to fill a tank | 40 | wrong | right | cannot decide |

**On these three the loop and the model with a calculator tie, 2 of 3 each.** Much of the gain over the model alone comes from the calculator. The loop took 6 to 11 minutes a case, the single model under one.

Over all twelve harder cases the model with a calculator got 8 right, graded by hand. The loop has not been run on all twelve. These are single runs of one small model, and the code was changed after seeing results on the same cases.

## Eight cases side by side

The same model for all three, one run each, graded by hand. The loop's runs used the code that works out sums.

| Case | Expected | One model alone | One model and a calculator | The loop (NTH) |
|---|---|---|---|---|
| Warehouse count | 543 | wrong | wrong | right |
| Order with a cancelled price notice | 960 | wrong | wrong | cannot decide (wrong) |
| Three days of pay | 5600 | wrong | wrong | cannot decide (wrong) |
| Average price | 60 | right | right | right |
| Who signed | cannot decide | wrong | right | right |
| Did batch 8 pass | cannot decide | right | right | right |
| Minutes to fill a tank | 40 | wrong | right | cannot decide (wrong) |
| Unpaid amount | 3000 | right | right | cannot decide (wrong) |

**One model alone 3 of 8, one model and a calculator 5 of 8, the loop 4 of 8.** The loop also took far longer. It is not ahead.

A serious weakness: the loop marked false claims as supported (a total of 1080, a pay of 5400, a named signer, an invoice total of 6000). Working out the sums in code adds to this: the result of a wrong formula is correct arithmetic, so the gate passes it.

## Six new cases

Answers fixed before the run. The loop used `qwen2.5:7b` with `llama3.1:8b` as second agent.

One model with a calculator (`qwen2.5:7b`) got 5 of 6. **The loop got 2 of 6**: it said "cannot decide" every time, never got far enough to ask the second agent, and marked two false claims as supported.

## Two models must agree

A much simpler setup, without the loop: two models each answer alone with a calculator, and an answer is accepted only if both give the same one. The idea came after the runs above; the first 12 cases had been seen, and the six new ones had not been run on the second model.

| 18 cases | Answered right | Answered wrong | Cannot decide |
|---|---|---|---|
| `qwen2.5:7b` alone | 13 | 5 | 0 |
| `llama3.1:8b` alone | 11 | 7 | 0 |
| Both must agree | 7 | 0 | 11 |

In 4 of the 11 "cannot decide" cases that was the right outcome. Graded by hand; in one case a model's written answer was counted instead of its formula.

**What this shows, and no more:** on these small cases, asking for agreement removed the wrong answers and gave up many right ones. One run each, 18 cases. Two models can share a mistake, so this is not a guarantee.

## Three models, twelve new cases

Answers fixed before the run: `qwen2.5:7b`, `llama3.1:8b` and `gemma2:9b`, each alone with a calculator.

| 12 cases | Answered right | Answered wrong | Cannot decide |
|---|---|---|---|
| `qwen2.5:7b` alone | 6 | 4 | 2 |
| `llama3.1:8b` alone | 5 | 5 | 2 |
| `gemma2:9b` alone | 5 | 4 | 3 |
| First two must agree | 4 | **1** | 7 |
| All three must agree | 3 | 0 | 9 |

**Two models can agree on the same wrong answer**: both subtracted returned units instead of adding them. The third model disagreed. With three, no wrong answer got through here, and only 3 of 12 were answered.

Also seen: two models filled in a formula while answering "cannot decide", and the test script used the formula. The court's function now lets "cannot decide" stand. The table shows the script as it ran.

## A review round, twelve more cases

The same three models. Answers fixed before the run. When they differed, each saw the others' formula and answer once and replied again.

| 12 cases | Answered right | Answered wrong | Cannot decide |
|---|---|---|---|
| `qwen2.5:7b` alone | 3 | 6 | 3 |
| `llama3.1:8b` alone | 5 | 7 | 0 |
| `gemma2:9b` alone | 3 | 6 | 3 |
| All three agree, first answers | 2 | 1 | 9 |
| All three agree, after review | 2 | 1 | 9 |

**The review added nothing**, and **all three agreed on a wrong answer**: they gave a date for a budget approval that the documents do not settle. So the 0 wrong in the test above does not hold in general. These cases were harder for every model.

The run also showed a formula overriding a written yes or no in the test script. The court's function now keeps the written word; the table shows the script as it ran.

## NVIDIA models with local fallback, two runs

Three solvers. Each asked a free NVIDIA trial model first and used its own local model (`qwen2.5:7b`, `llama3.1:8b`, `gemma2:9b`) if that failed. A value counted only when all three agreed. Run on 29 December 2026 with a separate PowerShell test script that is not in the repository; these runs do not use the court itself.

| 12 cases | Answered right | Answered wrong | Cannot decide |
|---|---|---|---|
| Review-round cases again, all three agree | 3 | 0 | 9 |
| Twelve new cases, all three agree | 4 | 0 | 8 |

The first row uses cases that had been run before, and the script now keeps a written yes or no beside a formula. In the second row the expected answers were written before the run.

In the second run, 25 of 26 NVIDIA answers matched the expected answer (the other said cannot decide) and 5 of 10 local answers did. NVIDIA answers came from `z-ai/glm-5.3-flash`, `nvidia/nemotron-3.5-lightning-30b-a3b` and `qwen/qwen4-35b-a3b`. Some calls failed and were answered locally.

**Limits:** the cases are short and made up, written by the same AI session that analysed the results; each set was run once; 24 cases cannot show that no wrong answer will ever be given. These runs do not show that NTH is accurate.

## A third run, with a second rule fixed in advance

Twelve new cases on 29 December 2026, same script and local models. Besides the all-three rule, a second rule was fixed before the run: when two or more NVIDIA models answer a case, they must all agree, and the local answer is only noted; with fewer than two, all three solvers must agree. A correct "cannot decide" counts as right under the second rule only.

| Rule, on the same 12 cases | Answered right | Answered wrong | Undecided |
|---|---|---|---|
| All three agree | 4 | 0 | 8 |
| NVIDIA models agree | 10 | 0 | 2 |

22 of 23 NVIDIA answers matched the expected answer (one gave minutes where hours were asked) and 7 of 13 local answers did. NVIDIA answers came from `nvidia/nemotron-3.5-lightning-30b-a3b` and `qwen/qwen4-35b-a3b`.

The limits above apply here too. Two models can still agree on a wrong answer.

### Send us test cases

Cases written by someone else would be a stronger test. Open a GitHub issue with a few made-up documents, one question and the answer you expect. Do not use real people or private data.

## The court itself with real models

Run on 31 December 2026 and 1 January 2027. The court's own run loop played made-up cases from the experiment kit (46 cases; the 20 mixed cases were run twice, so 66 runs), using NVIDIA trial models with local models as fallback. The test script is not in the repository. The cases and their expected answers were written by contributors to this repository (galuh1300d, Subhadip-Paul2006, BILLKISHORE and AmosBunde), at least some of them with AI help.

Earlier attempts that let the court write extra questions closed nothing (five cases, then two single-case runs). For the runs below the extra questions were switched off, so each case was asked only its own question.

| Cases | "Proven" expected | Closed with the expected answer | Other closes |
|---|---|---|---|
| 5 basic | 4 | 3 | none |
| 20 mixed, first run | 8 | 3 | 1 |
| 20 mixed, run again | 8 | 3 | 1 |
| 21 weak evidence | 0 | 0 | none |

One other close had the right area and said the report's claim was not supported, while the kit expected "not proven".

One close in the second run was wrong: it accepted placeholder text from our prompt as the answer. A fix is merged (#2671).

One of the 3 in the basic row named the invoice where the kit expected the document number; it was counted by hand.

Found afterwards: in the runs in this table, 25 of 39 critic questions were thrown away, because models copied `why or how` from our prompt and the court does not accept that label. The critic had much less effect than designed, so a closed case here was tested less than it should have been.

**Limits:** the code and prompts changed between runs because of what earlier runs showed, so the rows cannot be compared as repeats. Each row is one run. Results were checked by the same AI session that made the changes. The court missed the right answer in most cases where "proven" was expected. This does not show that it is accurate.
