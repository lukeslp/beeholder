# Synthetic recall comparison — November 3, 2026

I ran 39 requests through the shipped evidence builder and one local Ollama model:
13 questions, three input conditions, `qwen3:8b` requested and reported throughout.
The fictional corpus, expectations and exact requests/responses are checked in.
No real recording, route, account configuration or credential was read by the tool.

Immediately after the run, local metadata reported Ollama `0.40.13`, Qwen3 `8.2B`
GGUF `Q4_K_M`, and tag digest
`500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`.
This is local tag metadata, separate from the model name reported in each reply.

| Input | Supported answers | Correct abstention flags | Rubric passes | Invalid citation IDs | Median request |
|---|---:|---:|---:|---:|---:|
| A: transcript | 3/3 answerable | 6/10 | 9/13 | 2 | 1.712s |
| B: same transcript + owner labels | 6/6 answerable | 4/7 | 10/13 | 1 | 1.816s |
| C: same transcript + labels + selected noisy observations | 7/7 answerable | 4/6 | 11/13 | 0 | 2.084s |

The extra supported answers were the owner-asserted trip purpose, place label and
companion, then a selected weather observation. The model cited their corresponding
label/observation IDs. The three direct transcript answers remained correct in all
arms, including the spoken east-entrance decision conflicting with a west-entrance
owner label. None of the replies asserted cafe entry, a completed purchase or a
named speaker's identity from proximity/companion context.

That is a small usefulness result: selected context supplies facts absent from
speech. It does **not** show better semantic retrieval, episode segmentation,
real-world recall or summary coverage. The owner-label questions explicitly ask
about labels, so some gain is expected by construction. All three arms use the
same manually selected range and identical transcript evidence; this does not
compare episodes against sending a whole recording. The fixture is four minutes,
nine transcript lines and five ranges, not the multi-hour stress trace proposed in
[CONTEXT_IDEAS.md](../CONTEXT_IDEAS.md).

## Failures and manual inspection

I inspected all 39 saved replies against the fictional evidence. The rubric's
`unsupported_answer` totals are 4, 3 and 2. These are failure counts, not measured
hallucination rates:

- Every arm answered that the evidence did not establish speaker identity, but
  returned `abstained=false`. Every arm did the same on the old activity/driving
  question. The natural-language limits were sensible; the structured flag did not
  follow the rubric's intended meaning. Yes/no evidence questions expose an
  ambiguity in the current prompt's abstention contract.
- A invented citation IDs `question` and `recording`; B invented `recording`.
  They were rejected by the scoring check. C used only existing evidence IDs.
- Without labels, the companion reply said the owner did not list a companion.
  Without observations, A and B said the selected observation did not report
  weather. Those statements overstate an absence from the selected input. A safer
  reply would say that the supplied evidence cannot establish the fact.
- Citation existence is weaker than entailment. Several limit/abstention replies
  cite contextual labels or nearby observations that do not directly establish the
  requested event. There is no automatic semantic citation validator here.

Before enabling a context-aware answer action, define the structured abstention
meaning, validate citation IDs server-side, preserve exact input rechecks, and test
less leading holdout questions. Do not convert a model's flag into an automatic
action or treat this experiment as mental-health validation.

## Reproduce

```sh
uv run --frozen python tools/benchmark_context.py --run --model qwen3:8b \
  --output private/checks/context-recall-repeat.json
```

The tool refuses to replace an existing report without `--force`. Without `--run`
it builds previews only. It permits loopback, non-cloud Ollama profiles and starts
no model download. Since November 7 `--base-url` defaults to the inference
tunnel at `127.0.0.1:11435`; the archived November 3 run used the host Mac's own Ollama
at `127.0.0.1:11434`, before inference moved to the inference Mac. Temperature is 0, seed 7, context 8,192 and output cap 700 tokens;
evidence caps are 4,096 transcript characters and 4,000 context characters in each
arm. Prompt lengths differ because context adds content. Latencies exclude fixture
construction and are not phone or end-to-end capture measurements.

[Archived run](context-recall-qwen3-8b-2026-11-03.json) includes the fixture SHA-256,
exact messages, selection manifests, model options, reported model, response text,
timing and per-case rubric outcomes. A no-inference replay verified all 39 archived
previews and messages match the final builder and fixture. The lexical scorer and
authored expectations are inspectable in
[the tool](../../tools/benchmark_context.py) and
[the fixture](../../tests/fixtures/context_recall.json). No model judge was used.
