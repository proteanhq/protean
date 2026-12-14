from protean.adapters.database.sqlalchemy import MssqlDatabase


class TestMssqlDatabase:
    def test_mssql_provider_database_setting(self):
        assert MssqlDatabase.database_type == "mssql"

    def test_provider_type_is_mssql(self, test_domain):
        provider = test_domain.databases["default"]
        assert isinstance(provider._adapter, MssqlDatabase)
