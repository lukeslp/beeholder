"""Metric and scheduling checks; no TTS, model, network or owner audio in tests."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("caption_benchmark", Path(__file__).resolve().parents[1] / "tools/benchmark_captions.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_word_error_counts_substitution_deletion_insertion_and_silence():
    assert bench.word_errors("Water the blue garden", "water a blue garden") == {
        "reference_words": 4, "hypothesis_words": 4, "errors": 1,
        "substitutions": 1, "deletions": 0, "insertions": 0, "wer": .25,
        "silence_false_positive_words": 0}
    deleted = bench.word_errors("keep this recording", "keep recording")
    assert (deleted["errors"], deleted["deletions"], deleted["insertions"]) == (1, 1, 0)
    inserted = bench.word_errors("send it once", "send it it once")
    assert (inserted["errors"], inserted["insertions"]) == (1, 1)
    silent = bench.word_errors("", "invented words")
    assert silent["wer"] is None and silent["silence_false_positive_words"] == 2


def test_normalization_preserves_words_without_punctuation_or_case_penalty():
    assert bench.word_errors("I'll bring the BLUE notebook.", "I’ll bring the blue notebook!")["errors"] == 0


def test_fixed_windows_preserve_offsets_and_current_quarter_second_tail_rule():
    pcm = list(range(82))
    windows = list(bench.fixed_windows(pcm, 4, sample_rate=10))
    assert [(a, b) for a, b, _ in windows] == [(0, 4), (4, 8), (8, 8.2)]
    assert [v for _, _, piece in windows for v in piece] == pcm
    assert len(list(bench.fixed_windows(list(range(81)), 4, sample_rate=10))) == 2
    with pytest.raises(ValueError):
        list(bench.fixed_windows(pcm, 4, overlap=4, sample_rate=10))


def test_overlap_is_diagnosed_without_hiding_single_word_repetitions():
    windows = list(bench.fixed_windows(list(range(85)), 4, 1, sample_rate=10))
    assert [(a, b) for a, b, _ in windows] == [(0, 4), (3, 7), (6, 8.5)]
    joined, removed = bench.stitched_words(["keep this recording", "this recording on the phone"])
    assert joined == "keep this recording on the phone" and removed == 2
    assert bench.stitched_words(["I", "I need a note"]) == ("i i need a note", 0)


def test_latency_accounts_for_single_worker_backlog_without_a_realtime_sleep():
    first = bench.scheduled_completion(4, 6, 0)
    second = bench.scheduled_completion(8, 2, first)
    assert first == 10 and second == 12
    assert bench.scheduled_completion(20, .5, second) == 20.5


def test_metric_report_checks_timestamp_bounds_and_returns_no_hypothesis_text():
    from dataclasses import dataclass
    @dataclass
    class Segment:
        start: float
        end: float
        text: str
    class FakeSpeech:
        def transcribe(self, pcm, offset):
            return [Segment(offset, offset + 5, "synthetic words")]
    result = bench.run_windows(FakeSpeech(), [(0, 4, [])], "synthetic words")
    assert result["wer"] == 0 and result["invalid_timestamp_segments"] == 1
    assert result["simulated_first_caption_seconds"] >= 4
    assert "synthetic words" not in str(result)
