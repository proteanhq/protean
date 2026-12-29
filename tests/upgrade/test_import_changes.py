"""The imports that a pass of ``protean upgrade`` adds."""

from protean.upgrade_rewrite.imports import ImportChanges


def test_each_added_import_is_listed_by_the_name_it_binds():
    changes = ImportChanges()
    changes.require("shop.limits", "LIMIT")
    changes.require("shop.limits", "SIZE", "MAX_SIZE")
    changes.aliased["sqlalchemy"] = "sa"
    changes.plain.add("os.path")

    assert dict(changes.bindings()) == {
        "LIMIT": "shop.limits.LIMIT",
        "MAX_SIZE": "shop.limits.SIZE",
        "sa": "sqlalchemy",
        "os": "os",
    }
