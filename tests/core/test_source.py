import time

from knowledge_proxy.core.source import describe, elapsed_ms, one_line


def test_elapsed_ms_counts_from_a_perf_counter_value():
    assert 1500 <= elapsed_ms(time.perf_counter() - 1.5) < 2500


def test_describe_names_the_type_and_the_message_if_there_is_one():
    assert describe(ValueError("bad url")) == "ValueError: bad url"
    assert describe(TimeoutError()) == "TimeoutError"


def test_one_line_flattens_and_caps_any_value():
    assert one_line("a\n  b\tc") == "a b c"
    assert one_line({"detail": "x"}) == "{'detail': 'x'}"
    capped = one_line("x" * 1000)
    assert len(capped) == 300 and capped.endswith("…")
    assert one_line("abcdef", limit=4) == "abc…"
