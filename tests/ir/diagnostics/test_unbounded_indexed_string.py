import pytest

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.core.index import Index
from protean.exceptions import IncorrectUsageError
from protean.fields import ValueObject as ValueObjectField
from protean.fields.simple import Identifier, Integer, String, Text
from protean.ir.builder import IRBuilder
from protean.utils import fqn


def _unbounded_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "UNBOUNDED_INDEXED_STRING"]


class Note(Aggregate, indexes=[Index("body")]):
    body = Text()


class Coupon(Aggregate, indexes=[Index("code")]):
    code = String(max_length=None)


class Voucher(Aggregate, indexes=[Index("external_ref")]):
    external_ref = Identifier()


class Blob(Aggregate, indexes=[Index("payload")]):
    payload: bytes


class Article(Aggregate, indexes=[Index("slug", "body")]):
    slug = String(max_length=120)
    body = Text()


class Post(
    Aggregate,
    indexes=[
        Index("body", name="ix_post_body"),
        Index("body", "created_at", name="ix_post_body_created"),
    ],
):
    body = Text()
    created_at = String(max_length=40)


class NoteWithRepeatedIndexColumn(Aggregate, indexes=[Index("body", "body")]):
    body = Text()


class NoteWithIndexes(Aggregate, indexes=[Index("body", name="ix_note_body")]):
    body = Text()


class NoteWithSuppressChecks(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body = Text()


class ArticleWithSlugIndex(Aggregate, indexes=[Index("slug")]):
    slug = String(max_length=120)
    body = Text()


class ArticleWithoutIndexes(Aggregate):
    body = Text()


class NoteWithRawIndex(Aggregate):
    body = Text()


class NoteWithRawIndexModel(
    DatabaseModel,
    part_of=NoteWithRawIndex,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX gx ON note (body)")],
):
    pass


class Meta(ValueObject):
    note = Text()


class Location(Aggregate, indexes=[Index("meta__note")]):
    meta = ValueObjectField(Meta)
    name = String(max_length=50)


class Base(Aggregate, indexes=[Index("body")]):
    """Registered ``abstract`` by the test that reads it."""

    body = Text()


class ArticleWithSummaryIndex(Aggregate, indexes=[Index("summary")]):
    summary = Text()


class TestUnboundedIndexedString:
    def test_indexed_text_field_flagged(self):
        domain = Domain(name="UnboundedText", root_path=".")
        try:
            domain.register(Note)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            finding = findings[0]
            assert finding["field"] == "body"
            assert finding["element"] == fqn(Note)
            assert finding["category"] == "persistence"
            assert finding["level"] == "warning"
            # An index declared without a name shows as `(unnamed)`.
            assert "Note" in finding["message"]
            assert "body" in finding["message"]
            assert "`String`" in finding["message"]
            assert "`(unnamed)`" in finding["message"]
            assert finding["rule"]["rationale"]
            assert finding["rule"]["fix"]
            assert "body" in finding["suggestion"]
        finally:
            domain.close()

    def test_indexed_string_max_length_none_flagged(self):
        """The extractor emits no ``max_length`` key for ``String(max_length=None)``."""
        domain = Domain(name="UnboundedStringNone", root_path=".")
        try:
            domain.register(Coupon)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "code"
            assert "`String`" in findings[0]["message"]
        finally:
            domain.close()

    def test_indexed_non_identity_identifier_flagged(self):
        domain = Domain(name="UnboundedIdentifier", root_path=".")
        try:
            domain.register(Voucher)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "external_ref"
            assert "`String`" in findings[0]["message"]
        finally:
            domain.close()

    def test_indexed_bytes_field_flagged(self):
        domain = Domain(name="UnboundedBytes", root_path=".")
        try:
            domain.register(Blob)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "payload"
            assert "unbounded `Bytes` field" in findings[0]["message"]
            assert findings[0]["suggestion"] == (
                "Leave payload out of the index, or declare a sized column for it "
                "in a custom database model"
            )
        finally:
            domain.close()

    def test_composite_index_flags_only_unbounded_field(self):
        domain = Domain(name="Composite", root_path=".")
        try:
            domain.register(Article)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "body"
        finally:
            domain.close()

    def test_same_field_in_two_indexes_yields_two_findings(self):
        domain = Domain(name="TwoIndexes", root_path=".")
        try:
            domain.register(Post)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 2, findings
            assert all(f["field"] == "body" for f in findings)
            messages = " ".join(f["message"] for f in findings)
            assert "`ix_post_body`" in messages
            assert "`ix_post_body_created`" in messages
        finally:
            domain.close()

    def test_repeated_field_in_one_index_yields_single_finding(self):
        domain = Domain(name="RepeatedField", root_path=".")
        try:
            domain.register(NoteWithRepeatedIndexColumn)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "body"
        finally:
            domain.close()

    def test_named_index_renders_its_name(self):
        domain = Domain(name="Named", root_path=".")
        try:
            domain.register(NoteWithIndexes)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert "`ix_note_body`" in findings[0]["message"]
        finally:
            domain.close()

    def test_suppress_checks_removes_finding(self):
        domain = Domain(name="Suppressed", root_path=".")
        try:
            domain.register(NoteWithSuppressChecks)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    @pytest.mark.parametrize(
        "make_field",
        [
            lambda: String(max_length=120),
            lambda: String(),
            lambda: Integer(),
        ],
        ids=["bounded-string", "default-string", "integer"],
    )
    def test_indexed_bounded_field_not_flagged(self, make_field):
        """A past regression flagged every default ``String()``, which carries ``max_length=255``."""
        domain = Domain(name="BoundedIndexed", root_path=".")
        try:
            aggregate_cls = type(
                "Article",
                (Aggregate,),
                {"slug": make_field()},
                indexes=[Index("slug")],
            )
            domain.register(aggregate_cls)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_non_indexed_text_not_flagged(self):
        domain = Domain(name="NonIndexed", root_path=".")
        try:
            domain.register(ArticleWithSlugIndex)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_aggregate_with_no_indexes_not_flagged(self):
        domain = Domain(name="NoIndexes", root_path=".")
        try:
            domain.register(ArticleWithoutIndexes)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_raw_index_on_a_database_model_skipped(self):
        """The rule reads an aggregate's own indexes, never a database model's raw indexes."""
        domain = Domain(name="RawIndex", root_path=".")
        try:
            domain.register(NoteWithRawIndex)
            domain.register(NoteWithRawIndexModel)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_value_object_attribute_reference_skipped(self):
        """The rule skips an index over a value-object attribute and raises nothing.

        The scalar fields hold no value-object attribute. The value object here
        carries an unbounded ``Text`` attribute. The test therefore also covers a
        documented scope limit: the rule never checks value-object attributes.
        With a bounded attribute, the ``field is None`` skip alone would pass
        this test.
        """
        domain = Domain(name="VOIndex", root_path=".")
        try:
            domain.register(Meta)

            domain.register(Location)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_abstract_aggregate_not_flagged(self):
        """An abstract aggregate emits no table.

        A past regression flagged the indexes of an abstract aggregate. This is
        the only rule that iterates over clusters and has to skip an abstract
        aggregate.
        """
        domain = Domain(name="AbstractBase", root_path=".")
        try:
            domain.register(Base, abstract=True)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _unbounded_findings(ir) == []
        finally:
            domain.close()

    def test_multiple_aggregates_attributed_per_element(self):
        domain = Domain(name="MultiAgg", root_path=".")
        try:
            domain.register(Note)

            domain.register(ArticleWithSummaryIndex)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 2, findings
            by_element = {f["element"]: f["field"] for f in findings}
            assert by_element[fqn(Note)] == "body"
            assert by_element[fqn(ArticleWithSummaryIndex)] == "summary"
        finally:
            domain.close()


class TestAnnotatedStrIndexKey:
    def test_domain_init_raises_before_the_ir_builder_runs(self):
        """An annotated ``str`` index key raises, so the IR builder never sees it."""

        class Label(Aggregate, indexes=[Index("name")]):
            name: str | None = None

        domain = Domain(name="AnnotatedStrIndex", root_path=".")
        try:
            domain.register(Label)

            with pytest.raises(IncorrectUsageError) as exc:
                domain.init(traverse=False)

            assert "names `name`, a `str` with no `max_length`" in str(exc.value)
        finally:
            domain.close()
