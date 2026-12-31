import os

os.environ.setdefault("PROTEAN_ENV", "memory")

pytest_plugins = ["protean.integrations.pytest.plugin"]
