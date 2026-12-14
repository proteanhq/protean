def test_orders(test_domain, flag):
    @test_domain.aggregate(abstract=flag)
    class Base:
        pass
