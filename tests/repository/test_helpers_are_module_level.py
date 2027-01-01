"""``Repository`` saves an aggregate and its child entities through module-level helper functions.

A user repository method with a helper's name would replace a helper method.
Python raises no error for that.
"""

import inspect

import pytest

from protean import Repository
from protean.core import repository

HELPERS = [
    "_is_new_or_changed",
    "_save_root",
    "_save_children",
    "_save_children_and_raise_fact_event",
    "_has_fact_events",
    "_raise_fact_event",
    "_direct_children",
    "_sync_has_many",
    "_loaded_children",
    "_stored_in_place",
    "_sync_has_one",
    "_delete_replaced_in_another_has_one",
    "_write_kept_from_inside",
    "_replaced_in_another_has_one",
    "_has_one_beside",
    "_sync_has_one_change",
    "_persist_unless_written",
    "_replace_child",
    "_stored_outside_field",
    "_refuse_partial_replacement",
    "_tree_to_save",
    "_removed_keys",
    "_in_replacement",
    "_holds_stored",
    "_row_exists",
    "_partial_replacement_error",
    "_remove_with_descendants",
    "_descendants_of",
    "_is_enclosed_in",
    "_children_in_field",
    "_sync_grandchildren",
    "_clear_caches",
]


@pytest.mark.parametrize("name", HELPERS)
def test_helper_is_a_module_level_function(name):
    helper = getattr(repository, name)

    assert inspect.isfunction(helper)
    assert helper.__qualname__ == name
    assert helper.__module__ == repository.__name__


@pytest.mark.parametrize("name", HELPERS)
def test_helper_is_not_an_attribute_of_base_repository(name):
    assert not hasattr(Repository, name)
