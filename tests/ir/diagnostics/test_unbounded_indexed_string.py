import pytest

from protean import Domain
from protean.core.database_model import BaseDatabaseModel
from protean.core.index import Index
from protean.core.value_object import BaseValueObject
from protean.fields import ValueObject
from protean.fields.simple import Integer, String, Text
from protean.ir.builder import IRBuilder
from protean.utils import fqn


def _unbounded_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "UNBOUNDED_INDEXED_STRING"]


class TestUnboundedIndexedString:
    def test_indexed_text_field_flagged(self):
        domain = Domain(name="UnboundedText", root_path=".")

        @domain.aggregate(indexes=[Index("body")])
        class Note:
            body = Text()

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
        assert "`Text`" in finding["message"]
        assert "`(unnamed)`" in finding["message"]
        assert finding["rule"]["rationale"]
        assert finding["rule"]["fix"]
        assert "body" in finding["suggestion"]

    def test_indexed_string_max_length_none_flagged(self):
        """The extractor emits no ``max_length`` key for ``String(max_length=None)``."""
        domain = Domain(name="UnboundedStringNone", root_path=".")

        @domain.aggregate(indexes=[Index("code")])
        class Coupon:
            code = String(max_length=None)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "code"
        assert "`String`" in findings[0]["message"]

    def test_composite_index_flags_only_unbounded_field(self):
        domain = Domain(name="Composite", root_path=".")

        @domain.aggregate(indexes=[Index("slug", "body")])
        class Article:
            slug = String(max_length=120)
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "body"

    def test_same_field_in_two_indexes_yields_two_findings(self):
        domain = Domain(name="TwoIndexes", root_path=".")

        @domain.aggregate(
            indexes=[
                Index("body", name="ix_post_body"),
                Index("body", "created_at", name="ix_post_body_created"),
            ]
        )
        class Post:
            body = Text()
            created_at = String(max_length=40)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 2, findings
        assert all(f["field"] == "body" for f in findings)
        messages = " ".join(f["message"] for f in findings)
        assert "`ix_post_body`" in messages
        assert "`ix_post_body_created`" in messages

    def test_repeated_field_in_one_index_yields_single_finding(self):
        domain = Domain(name="RepeatedField", root_path=".")

        @domain.aggregate(indexes=[Index("body", "body")])
        class Note:
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 1, findings
        assert findings[0]["field"] == "body"

    def test_named_index_renders_its_name(self):
        domain = Domain(name="Named", root_path=".")

        @domain.aggregate(indexes=[Index("body", name="ix_note_body")])
        class Note:
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 1, findings
        assert "`ix_note_body`" in findings[0]["message"]

    def test_suppress_checks_removes_finding(self):
        domain = Domain(name="Suppressed", root_path=".")

        @domain.aggregate(
            indexes=[Index("body")],
            suppress_checks=["UNBOUNDED_INDEXED_STRING"],
        )
        class Note:
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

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
        aggregate_cls = type("Article", (), {"slug": make_field()})
        domain.aggregate(indexes=[Index("slug")])(aggregate_cls)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_non_indexed_text_not_flagged(self):
        domain = Domain(name="NonIndexed", root_path=".")

        @domain.aggregate(indexes=[Index("slug")])
        class Article:
            slug = String(max_length=120)
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_aggregate_with_no_indexes_not_flagged(self):
        domain = Domain(name="NoIndexes", root_path=".")

        @domain.aggregate
        class Article:
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_raw_index_on_a_database_model_skipped(self):
        """The rule reads an aggregate's own indexes, never a database model's raw indexes."""
        domain = Domain(name="RawIndex", root_path=".")

        @domain.aggregate
        class Note:
            body = Text()

        @domain.database_model(
            part_of=Note,
            indexes=[Index.from_sql("postgresql", "CREATE INDEX gx ON note (body)")],
        )
        class NoteModel(BaseDatabaseModel):
            pass

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_value_object_attribute_reference_skipped(self):
        """The rule skips an index over a value-object attribute and raises nothing.

        The scalar fields hold no value-object attribute. The value object here
        carries an unbounded ``Text`` attribute. The test therefore also covers a
        documented scope limit: the rule never checks value-object attributes.
        With a bounded attribute, the ``field is None`` skip alone would pass
        this test.
        """
        domain = Domain(name="VOIndex", root_path=".")

        @domain.value_object
        class Meta(BaseValueObject):
            note = Text()

        @domain.aggregate(indexes=[Index("meta_note")])
        class Location:
            meta = ValueObject(Meta)
            name = String(max_length=50)

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_abstract_aggregate_not_flagged(self):
        """An abstract aggregate emits no table.

        A past regression flagged the indexes of an abstract aggregate. This is
        the only rule that iterates over clusters and has to skip an abstract
        aggregate.
        """
        domain = Domain(name="AbstractBase", root_path=".")

        @domain.aggregate(abstract=True, indexes=[Index("body")])
        class Base:
            body = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _unbounded_findings(ir) == []

    def test_multiple_aggregates_attributed_per_element(self):
        domain = Domain(name="MultiAgg", root_path=".")

        @domain.aggregate(indexes=[Index("body")])
        class Note:
            body = Text()

        @domain.aggregate(indexes=[Index("summary")])
        class Article:
            summary = Text()

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        findings = _unbounded_findings(ir)
        assert len(findings) == 2, findings
        by_element = {f["element"]: f["field"] for f in findings}
        assert by_element[fqn(Note)] == "body"
        assert by_element[fqn(Article)] == "summary"
