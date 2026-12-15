"""``examples/reference_app/blog.py`` is outside the package tree, so the tests load it by file path.

``load_example`` in ``tests/docs/support.py`` loads the hyphenated
``getting-started`` path the same way.
"""

import importlib.util
import os
import sys
import types

import pytest

_MODULE_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "examples",
        "reference_app",
        "blog.py",
    )
)


def _load_module() -> types.ModuleType:
    """Load ``blog.py`` as a new module with its own ``Domain`` on each call."""
    spec = importlib.util.spec_from_file_location("reference_app_blog", _MODULE_PATH)
    assert spec is not None and spec.loader is not None, (
        f"Could not build a loadable module spec from {_MODULE_PATH}"
    )
    mod = importlib.util.module_from_spec(spec)
    # ``domain.init()`` finds the file in ``sys.modules`` and does not import it
    # a second time.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _drop_module():
    yield
    # ``init()`` also enters the module as ``reference_app.blog``.
    for name, module in list(sys.modules.items()):
        if getattr(module, "__file__", None) == _MODULE_PATH:
            del sys.modules[name]


@pytest.mark.no_test_domain
class TestReferenceAppQuickstart:
    @pytest.fixture()
    def blog(self):
        mod = _load_module()
        domain = mod.domain
        domain.config["command_processing"] = "sync"
        domain.config["event_processing"] = "sync"
        domain.init()
        domain.setup_database()

        try:
            yield mod
        finally:
            try:
                domain.drop_database()
            finally:
                domain.close()

    def test_command_persists_the_published_aggregate(self, blog):
        domain = blog.domain
        with domain.domain_context():
            post_id = domain.process(
                blog.PublishPost(title="Hello, Protean!", body="My first post.")
            )

            post = domain.repository_for(blog.Post).get(post_id)
            assert post is not None
            assert post.title == "Hello, Protean!"
            assert post.status == "PUBLISHED"

    def test_event_handler_ran(self, blog, capsys):
        domain = blog.domain
        with domain.domain_context():
            domain.process(
                blog.PublishPost(title="Hello, Protean!", body="My first post.")
            )

        out = capsys.readouterr().out
        assert "Event handled: post published (Hello, Protean!)" in out

    def test_projection_query_returns_the_published_post(self, blog):
        domain = blog.domain
        with domain.domain_context():
            post_id = domain.process(
                blog.PublishPost(title="Hello, Protean!", body="My first post.")
            )

            feed = domain.view_for(blog.PublishedPostsFeed).query.all()
            assert feed.total == 1
            row = feed.items[0]
            assert row.post_id == post_id
            assert row.title == "Hello, Protean!"

    def test_init_assigns_the_classes_the_module_holds(self, blog):
        assert (
            blog.domain.registry.aggregates["reference_app_blog.Post"].cls is blog.Post
        )

    def test_init_leaves_one_module_for_the_file(self, blog):
        # The traversal enters the loaded module under its package name too.
        # A traversal that imported ``blog.py`` again would add a second module
        # object for the same file.
        modules = {
            id(module): module
            for module in list(sys.modules.values())
            if getattr(module, "__file__", None) == _MODULE_PATH
        }

        assert list(modules.values()) == [blog]

    def test_import_does_not_initialize_or_run_demo(self, capsys):
        """``domain.init()`` registers the databases.

        An empty registry shows that the import did not call it.
        """
        mod = _load_module()

        captured = capsys.readouterr()
        assert captured.out == ""
        assert len(mod.domain.databases) == 0
