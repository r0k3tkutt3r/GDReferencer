from app.keyword_matcher import KeywordMatcher


def test_simple_match():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("id1", "hello")])
    assert m.match("hello there") == [("id1", "hello")]


def test_case_insensitive():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("id1", "Hello")])
    assert m.match("WELL HELLO THERE") == [("id1", "Hello")]


def test_word_boundary_required():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("id1", "alarm")])
    assert m.match("the alarming noise") == []
    assert m.match("an alarm went off") == [("id1", "alarm")]


def test_punctuation_does_not_block_match():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("id1", "hello")])
    assert m.match("Well, hello!") == [("id1", "hello")]


def test_multi_word_keyword():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("id1", "hey computer")])
    assert m.match("OK so hey computer please") == [("id1", "hey computer")]
    assert m.match("hey there computer") == []


def test_debounce_blocks_rapid_refire():
    times = iter([0.0, 0.5, 1.9, 2.1])
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: next(times))
    m.set_keywords([("id1", "hi")])

    assert m.match("hi") == [("id1", "hi")]      # t=0.0 fires
    assert m.match("hi") == []                    # t=0.5 blocked
    assert m.match("hi") == []                    # t=1.9 blocked
    assert m.match("hi") == [("id1", "hi")]      # t=2.1 fires again


def test_debounce_is_per_keyword():
    times = iter([0.0, 0.0, 0.5])
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: next(times))
    m.set_keywords([("a", "hello"), ("b", "world")])

    assert m.match("hello") == [("a", "hello")]
    assert m.match("world") == [("b", "world")]
    assert m.match("hello world") == []  # both still in cooldown


def test_multiple_keywords_in_one_transcript():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([("a", "hello"), ("b", "world")])
    matches = m.match("hello world")
    assert ("a", "hello") in matches
    assert ("b", "world") in matches
    assert len(matches) == 2


def test_set_keywords_resets_when_changed():
    times = iter([0.0, 0.5, 0.6])
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: next(times))
    m.set_keywords([("a", "hi")])
    m.match("hi")  # fires at 0.0
    m.set_keywords([("b", "hi")])  # different id — fresh
    assert m.match("hi") == [("b", "hi")]


def test_empty_keywords_returns_no_matches():
    m = KeywordMatcher(debounce_seconds=2.0, now_fn=lambda: 0.0)
    m.set_keywords([])
    assert m.match("anything goes here") == []
