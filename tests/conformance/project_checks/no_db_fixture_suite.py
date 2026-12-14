def test_gets_no_db(request):
    assert "db" not in request.fixturenames
