"""A ``bytes`` field reads a string as strict standard base64, its one JSON form."""

import json

import pytest
from pydantic import ConfigDict

from protean import Aggregate
from protean._deprecation import RemovedInProtean021Warning
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import field
from tests.field.bytes_future_blob import FutureBlob, LateBlob

RAW = b"\x00\xffhi"
TEXT = "AP9oaQ=="


class Blob(Aggregate):
    data: bytes
    padded: bytes = field(default=b"")
    maybe: bytes | None = None
    chunks: list[bytes] = field(default_factory=list)
    maybe_chunks: list[bytes | None] = field(default_factory=list)
    unique_chunks: set[bytes] = field(default_factory=set)
    named: dict[str, bytes] = field(default_factory=dict)
    maybe_named: dict[str, bytes | None] = field(default_factory=dict)
    bare_maybe_chunks: list[bytes | None] | None = None
    bare_maybe_unique: set[bytes | None] | None = None
    bare_maybe_named: dict[str, bytes | None] | None = None
    note: str | None = None


class FactBlob(Aggregate, fact_events=True):
    data: bytes = b""
    chunks: list[bytes] = field(default_factory=list)


with pytest.warns(RemovedInProtean021Warning):

    class StrictBlob(Aggregate):
        model_config = ConfigDict(strict=True)

        unique_chunks: set[bytes] = field(default_factory=set)
        chunks: list[bytes] = field(default_factory=list)


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Blob)
    test_domain.register(FactBlob)
    test_domain.register(StrictBlob)
    test_domain.register(FutureBlob)
    test_domain.register(LateBlob)
    test_domain.init(traverse=False)


class TestBase64Text:
    def test_bare_annotation_decodes_base64(self):
        assert Blob(data=TEXT).data == RAW

    def test_annotation_with_field_default_decodes_base64(self):
        assert Blob(data=RAW, padded=TEXT).padded == RAW

    def test_postponed_annotation_decodes_base64(self):
        assert FutureBlob(data=TEXT).data == RAW

    def test_a_type_statement_after_the_class_decodes_base64(self):
        blob = LateBlob(shared=TEXT, items=[TEXT])

        assert blob.shared == RAW
        assert blob.items == [RAW]

    def test_a_plain_alias_after_the_class_encodes_the_text_as_utf_8(self):
        assert LateBlob(plain=TEXT).plain == TEXT.encode()

    def test_optional_annotation_decodes_base64(self):
        assert Blob(data=RAW, maybe=TEXT).maybe == RAW

    def test_list_items_decode_base64(self):
        assert Blob(data=RAW, chunks=[TEXT]).chunks == [RAW]

    def test_optional_list_items_decode_base64_and_keep_none(self):
        assert Blob(data=RAW, maybe_chunks=[TEXT, None]).maybe_chunks == [RAW, None]

    def test_set_items_decode_base64(self):
        assert Blob(data=RAW, unique_chunks={TEXT}).unique_chunks == {RAW}

    def test_dict_values_decode_base64(self):
        assert Blob(data=RAW, named={"a": TEXT}).named == {"a": RAW}

    def test_bare_optional_list_items_decode_base64(self):
        blob = Blob(data=RAW, bare_maybe_chunks=[TEXT, None])
        assert blob.bare_maybe_chunks == [RAW, None]

    def test_bare_optional_set_items_decode_base64(self):
        blob = Blob(data=RAW, bare_maybe_unique={TEXT, None})
        assert blob.bare_maybe_unique == {RAW, None}

    def test_bare_optional_dict_values_decode_base64(self):
        blob = Blob(data=RAW, bare_maybe_named={"a": TEXT, "b": None})
        assert blob.bare_maybe_named == {"a": RAW, "b": None}

    def test_bare_optional_containers_rebuild_from_to_dict_output(self):
        blob = Blob(
            data=RAW,
            bare_maybe_chunks=[RAW, None],
            bare_maybe_unique={RAW, None},
            bare_maybe_named={"a": RAW, "b": None},
        )
        rebuilt = Blob(**json.loads(json.dumps(blob.to_dict())))
        assert (
            rebuilt.bare_maybe_chunks,
            rebuilt.bare_maybe_unique,
            rebuilt.bare_maybe_named,
        ) == ([RAW, None], {RAW, None}, {"a": RAW, "b": None})

    def test_to_dict_output_rebuilds_the_bytes(self):
        blob = Blob(data=RAW, chunks=[RAW, b""], named={"a": RAW})
        rebuilt = Blob(**json.loads(json.dumps(blob.to_dict())))
        assert (rebuilt.data, rebuilt.chunks, rebuilt.named) == (
            RAW,
            [RAW, b""],
            {"a": RAW},
        )


class TestProjectedFields:
    def test_fact_event_reads_the_aggregate_base64_back(self, test_domain):
        blob = FactBlob(data=RAW, chunks=[RAW])
        test_domain.repository_for(FactBlob).add(blob)

        (message,) = test_domain.event_store.read(f"test::fact_blob-fact-{blob.id}")
        event = message.to_domain_object()

        assert (event.data, event.chunks) == (RAW, [RAW])

    def test_value_object_from_entity_reads_base64(self):
        copy_cls = _value_object_from_entity(FactBlob)

        copy = copy_cls(data=TEXT, chunks=[TEXT])

        assert (copy.data, copy.chunks) == (RAW, [RAW])


class TestBase64Errors:
    def test_text_that_is_not_base64_raises_keyed_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data="hello")

        assert list(exc.value.messages) == ["data"]
        [message] = exc.value.messages["data"]
        assert message.startswith("Base64 decoding error:")

    def test_illegal_character_gives_the_binascii_reason(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data="AP9o*Q==")

        assert exc.value.messages == {
            "data": ["Base64 decoding error: 'Only base64 data is allowed'"]
        }

    def test_bad_list_item_raises_keyed_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data=RAW, chunks=["AP9o*Q=="])

        assert exc.value.messages == {
            "chunks": ["Base64 decoding error: 'Only base64 data is allowed'"]
        }

    def test_bad_dict_value_raises_keyed_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data=RAW, named={"a": "AP9o*Q=="})

        assert exc.value.messages == {
            "named": ["Base64 decoding error: 'Only base64 data is allowed'"]
        }

    def test_non_ascii_text_gives_a_base64_error(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data="\u0660")

        reason = "string argument should contain only ASCII characters"
        assert exc.value.messages == {"data": [f"Base64 decoding error: '{reason}'"]}

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(" AP9oaQ==", id="leading-space"),
            pytest.param("AP9oaQ==\n", id="trailing-newline"),
            pytest.param("AP9o-_==", id="url-safe-alphabet"),
        ],
    )
    def test_text_outside_strict_standard_base64_raises(self, text):
        with pytest.raises(ValidationError) as exc:
            Blob(data=text)

        # The binascii reason varies by Python version: 3.12 reports a
        # trailing newline as "Excess data after padding".
        [message] = exc.value.messages["data"]
        assert message.startswith("Base64 decoding error: '")

    def test_int_value_raises_keyed_on_the_field(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data=5)

        assert list(exc.value.messages) == ["data"]

    def test_str_given_to_a_bytes_list_raises_as_no_list(self):
        with pytest.raises(ValidationError) as exc:
            Blob(data=RAW, chunks=TEXT)

        [message] = exc.value.messages["chunks"]
        assert not message.startswith("Base64 decoding error:")


class TestValuesTheReaderLeavesAlone:
    def test_bytes_value_is_unchanged(self):
        # ``TEXT.encode()`` is valid base64 too, so a decoded value would differ.
        assert Blob(data=TEXT.encode()).data == TEXT.encode()

    def test_str_field_keeps_base64_like_text(self):
        assert Blob(data=RAW, note=TEXT).note == TEXT

    def test_none_stays_none_on_an_optional_field(self):
        assert Blob(data=RAW, maybe=None).maybe is None

    def test_none_dict_value_stays_none(self):
        blob = Blob(data=RAW, maybe_named={"a": None, "b": TEXT})
        assert blob.maybe_named == {"a": None, "b": RAW}

    def test_a_strict_model_takes_a_set_and_a_set_default(self):
        assert StrictBlob().unique_chunks == set()
        assert StrictBlob(unique_chunks={RAW}).unique_chunks == {RAW}

    def test_a_strict_model_refuses_a_tuple_for_a_list(self):
        with pytest.raises(ValidationError) as exc:
            StrictBlob(chunks=(RAW,))

        assert "Input should be a valid list" in exc.value.messages["chunks"][0]
        assert StrictBlob(chunks=[TEXT]).chunks == [RAW]
