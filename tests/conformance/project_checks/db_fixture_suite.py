def test_gets_db(request):
    assert "db" in request.fixturenames
