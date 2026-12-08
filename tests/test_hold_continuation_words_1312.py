def test_hold_continuation_has_lowercase_words():
    from samsara import hold_continuation

    assert hold_continuation._LOWERCASE_WORDS
