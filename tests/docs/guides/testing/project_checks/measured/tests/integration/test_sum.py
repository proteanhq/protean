from myapp.orders import total


def test_sum_of_nothing():
    assert total([]) == 0
