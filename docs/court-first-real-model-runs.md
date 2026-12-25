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
