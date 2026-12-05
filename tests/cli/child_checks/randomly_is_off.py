def test_randomly_is_off(pytestconfig):
    assert not pytestconfig.pluginmanager.hasplugin("randomly")
