from thalamus.core.privacy import HIDDEN, detail, log_queries, set_log_queries


def test_detail_hides_text_by_default():
    assert not log_queries()
    assert detail("q") == HIDDEN


def test_detail_passes_text_when_on():
    set_log_queries(True)
    assert log_queries()
    assert detail(ValueError("x")) == "x"
