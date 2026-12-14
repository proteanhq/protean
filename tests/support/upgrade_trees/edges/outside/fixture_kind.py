from outside.mylib import Plain


def test_kind_call(test_domain):
    test_domain.aggregate(Plain)
