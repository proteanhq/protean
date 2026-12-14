def test_sample(test_domain):
    @test_domain.aggregate
    class Sample:
        pass
