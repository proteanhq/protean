import enum
import uuid

import pytest

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.core.index import Index
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from protean.ir.builder import IRBuilder
from protean.utils import fqn


def _unbounded_findings(ir: dict) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == "UNBOUNDED_INDEXED_STRING"]


class Note(Aggregate, indexes=[Index("body")]):
    body: bytes


class Stage(enum.Enum):
    DRAFT = "draft"
    SENT = "sent"


class Priority(enum.Enum):
    LOW = 1
    HIGH = 2


class Coupon(Aggregate, indexes=[Index("stage")]):
    stage: Stage


class Product(Aggregate, indexes=[Index("sku", "code")]):
    sku: FieldSpec(str)
    code: FieldSpec(str, max_length=20)


class Signature:
    def __init__(self, raw: bytes) -> None:
        self.raw = raw


def read_signature(value: object) -> Signature:
    return value if isinstance(value, Signature) else Signature(bytes(value))


def write_signature(value: Signature) -> bytes:
    return value.raw


class Voucher(Aggregate, indexes=[Index("signature")]):
    signature: Signature = field(converter=read_signature, serializer=write_signature)


class Article(Aggregate, indexes=[Index("slug", "body")]):
    slug: str | None = field(max_length=120, default=None)
    body: bytes


class Post(
    Aggregate,
    indexes=[
        Index("body", name="ix_post_body"),
        Index("body", "created_at", name="ix_post_body_created"),
    ],
):
    body: bytes
    created_at: str | None = field(max_length=40, default=None)


class NoteWithRepeatedIndexColumn(Aggregate, indexes=[Index("body", "body")]):
    body: bytes


class NoteWithIndexes(Aggregate, indexes=[Index("body", name="ix_note_body")]):
    body: bytes


class NoteWithSuppressChecks(
    Aggregate,
    indexes=[Index("body")],
    suppress_checks=["UNBOUNDED_INDEXED_STRING"],
):
    body: bytes


class ArticleWithSlugIndex(Aggregate, indexes=[Index("slug")]):
    slug: str | None = field(max_length=120, default=None)
    body: str | None = None


class ArticleWithoutIndexes(Aggregate):
    body: str | None = None


class NoteWithRawIndex(Aggregate):
    body: bytes


class NoteWithRawIndexModel(
    DatabaseModel,
    part_of=NoteWithRawIndex,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX gx ON note (body)")],
):
    pass


class Meta(ValueObject):
    note: bytes | None = None


class Location(Aggregate, indexes=[Index("meta__note")]):
    meta: Meta | None = None
    name: str | None = field(max_length=50, default=None)


class BaseNote(Aggregate, abstract=True, indexes=[Index("body")]):
    body: bytes


class ShortNote(BaseNote, indexes=[Index("title")]):
    title: str | None = field(max_length=40, default=None)


class LongNote(BaseNote, indexes=[Index("body")]):
    pass


class ArticleWithSummaryIndex(Aggregate, indexes=[Index("summary")]):
    summary: bytes


class TestUnboundedIndexedString:
    def test_indexed_bytes_field_flagged(self):
        domain = Domain(name="UnboundedBytes", root_path=".")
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
            assert "unbounded `Bytes` field" in finding["message"]
            assert "`(unnamed)`" in finding["message"]
            assert finding["rule"]["rationale"]
            assert finding["rule"]["fix"]
            assert finding["suggestion"] == (
                "Leave body out of the index, or declare a sized column for it "
                "in a custom database model"
            )
        finally:
            domain.close()

    def test_indexed_string_enum_field_flagged(self):
        """The suggestion offers no annotation, because an Enum takes no ``max_length``."""
        domain = Domain(name="UnboundedEnum", root_path=".")
        try:
            domain.register(Coupon)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "stage"
            assert "is an unbounded string (`String`)" in findings[0]["message"]
            assert findings[0]["suggestion"] == (
                "Leave stage out of the index, or declare a sized column for it "
                "in a custom database model"
            )
            assert ": str = field(" not in findings[0]["suggestion"]
        finally:
            domain.close()

    def test_indexed_field_spec_string_gets_a_max_length_suggestion(self):
        """The bounded field beside it shows that a ``max_length`` clears the finding."""
        domain = Domain(name="UnboundedFieldSpec", root_path=".")
        try:
            domain.register(Product)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert [finding["field"] for finding in findings] == ["sku"]
            assert findings[0]["suggestion"] == (
                "Set a max_length on sku, or leave it out of the index"
            )
        finally:
            domain.close()

    def test_indexed_field_with_a_serializer_that_returns_bytes_flagged(self):
        domain = Domain(name="UnboundedSerializer", root_path=".")
        try:
            domain.register(Voucher)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            findings = _unbounded_findings(ir)
            assert len(findings) == 1, findings
            assert findings[0]["field"] == "signature"
            assert "unbounded `Bytes` field" in findings[0]["message"]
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
        ("annotation", "default"),
        [
            (str, field(max_length=120)),
            (int, field()),
            (uuid.UUID, field()),
            (Priority, field()),
        ],
        ids=["bounded-string", "integer", "uuid", "integer-enum"],
    )
    def test_indexed_bounded_field_not_flagged(self, annotation, default):
        domain = Domain(name="BoundedIndexed", root_path=".")
        try:
            aggregate_cls = type(
                "Article",
                (Aggregate,),
                {"__annotations__": {"slug": annotation}, "slug": default},
                indexes=[Index("slug")],
            )
            domain.register(aggregate_cls)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert "slug" in ir["clusters"][fqn(aggregate_cls)]["aggregate"]["fields"]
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
        carries an unbounded ``str`` attribute. The test therefore also covers a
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
        """The indexes of an abstract aggregate count only where a subclass sets them."""
        domain = Domain(name="AbstractBase", root_path=".")
        try:
            domain.register(ShortNote)
            domain.register(LongNote)
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert [f["element"] for f in _unbounded_findings(ir)] == [fqn(LongNote)]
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
