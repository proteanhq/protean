def test_config(adapter_config):
    assert adapter_config == {"provider": "memory", "TTL": 5, "extra": True}
