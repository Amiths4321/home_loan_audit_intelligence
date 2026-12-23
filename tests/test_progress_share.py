"""Progress shares (pure)."""
from src.ui.progress import percent_text, share


def test_share_is_a_fraction_and_none_when_nothing_to_measure():
    assert share(1, 4) == 0.25
    assert share(0, 0) is None
    assert share(0, 5) == 0.0


def test_share_is_capped_at_complete():
    assert share(7, 5) == 1.0


def test_percent_text():
    assert percent_text(None) == "Not started"
    assert percent_text(0.5) == "50%"
