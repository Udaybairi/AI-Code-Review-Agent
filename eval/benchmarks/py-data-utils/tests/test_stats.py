from datautils.stats import median, moving_average, top_n


def test_median_odd():
    assert median([3, 1, 2]) == 2


def test_moving_average():
    result = moving_average([1, 2, 3, 4], 2)
    assert result is not None


def test_top_n():
    assert len(top_n({"a": 1, "b": 5, "c": 3}, 2)) == 2
