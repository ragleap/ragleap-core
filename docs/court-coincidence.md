# Uniform coincidence baseline

`core.court.coincidence.uniform_collision` computes an exact repeat probability
under an explicitly stated synthetic model. The draws must be independent and
the categories equally likely. It answers whether **any** category repeats, not
whether a specified category appears or whether a real-world match is genuine.
Caller-supplied source labels are references for replay, not evidence validation.

## API

```text
uniform_collision(draws, categories, *, draws_source, categories_source)
```

Counts must be Python `int` values; booleans, floats, and numeric text are
refused. Sources must be nonblank strings within the length limit.

| Input | Minimum | Maximum |
| --- | ---: | ---: |
| `draws` | 0 | 512 |
| `categories` | 1 | 1000000 |
| Each source length | 1 | 500 |

A refusal is `{"ok": False, "error": code}`: `invalid_counts` for count types
or bounds, and `missing_source` for a blank, oversized, or
non-string source. Supply both keyword arguments; they are required by the
function signature.

## Result and synthetic example

A success returns `ok`, `exact`, `formula`, `assumptions`, `inputs`, and
`sensitivity`. `exact` is a fraction string. `inputs` preserves the counts and
their caller-supplied source labels. The sensitivity key
`draws_plus_one_exact` gives the result with one extra draw and the same
category count; it is not a second call subject to the input limits. With
more draws than categories the repeat probability is `1`.

The reported formula is
`1 - falling_factorial(categories, draws) / categories**draws`.

```pycon
>>> from core.court.coincidence import uniform_collision
>>> result = uniform_collision(2, 4, draws_source="synthetic draws", categories_source="synthetic categories")
>>> result["exact"]
'1/4'
>>> result["sensitivity"]["draws_plus_one_exact"]
'5/8'
```

## Related probability helpers

[`probability.birthday`](court-probability.md#birthday), added in #1974,
calculates the same event when the counts are accepted by both APIs and the
uniform assumptions agree. Its result shape and input limits differ; this
baseline additionally preserves source labels and returns one-step sensitivity.
The broader [`probability.coincidence`](court-probability.md#coincidence)
helper instead uses an event probability and a count of independent chances.
Neither helper validates evidence or supports a conclusion about a real match.
