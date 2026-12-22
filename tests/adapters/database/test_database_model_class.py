"""Each database provider names its model class, and the registry refuses one that does not."""

from collections.abc import Iterator

import pytest

from protean.adapters.database.elasticsearch import ElasticsearchModel, ESDatabase
from protean.adapters.database.memory import MemoryDatabase, MemoryModel
from protean.adapters.database.sqlalchemy import (
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqlalchemyModel,
    SqliteDatabase,
)
from protean.core.database_model import BaseDatabaseModel
from protean.exceptions import ConfigurationError
from protean.infra.database import _adapter_model_class, _adapter_model_classes
from protean.infra.registry import databases


class DatabaseWithoutModelClass(MemoryDatabase):
    database_type = "nomodel"
    database_model_class = None  # type: ignore[assignment]


@pytest.mark.parametrize(
    ("provider_cls", "model_cls"),
    [
        (MemoryDatabase, MemoryModel),
        (ESDatabase, ElasticsearchModel),
        (PostgresqlDatabase, SqlalchemyModel),
        (SqliteDatabase, SqlalchemyModel),
        (MssqlDatabase, SqlalchemyModel),
        (MysqlDatabase, SqlalchemyModel),
    ],
)
def test_each_built_in_provider_names_its_model_class(provider_cls, model_cls):
    assert provider_cls.database_model_class is model_cls


@pytest.fixture
def provider_without_model_class() -> Iterator[None]:
    databases._discover_plugins()
    databases.register("nomodel", f"{__name__}.DatabaseWithoutModelClass")
    yield
    del databases._paths["nomodel"]


@pytest.mark.usefixtures("provider_without_model_class")
class TestAProviderWithoutAModelClass:
    def test_fails_to_load(self):
        with pytest.raises(ConfigurationError) as exc:
            databases.get("nomodel")
        assert str(exc.value) == (
            "Database provider 'nomodel' (DatabaseWithoutModelClass) "
            "does not set database_model_class to a BaseDatabaseModel subclass."
        )

    def test_the_walk_of_every_adapter_skips_it(self):
        model_classes = _adapter_model_classes()
        assert {MemoryModel, SqlalchemyModel, ElasticsearchModel} <= set(model_classes)
        assert all(issubclass(cls, BaseDatabaseModel) for cls in model_classes)

    def test_its_database_type_names_the_load_error(self):
        with pytest.raises(ConfigurationError) as exc:
            _adapter_model_class("nomodel")
        assert "does not set database_model_class" in str(exc.value)


def test_a_database_type_with_no_adapter_is_refused():
    with pytest.raises(ConfigurationError) as exc:
        _adapter_model_class("nosuchdb")
    assert str(exc.value) == (
        "No registered database adapter provides database_type `nosuchdb`."
    )
