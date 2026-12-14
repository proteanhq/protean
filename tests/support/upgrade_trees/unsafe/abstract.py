def test_orders(test_domain):
    @test_domain.aggregate(abstract=True)
    class Base:
        pass
