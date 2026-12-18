"""A ``bytes`` field reads a string as strict standard base64, its one JSON form."""

import json

import pytest

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.fields import field
from tests.field.bytes_future_blob import FutureBlob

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
    note: str | None = None


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Blob)
    test_domain.register(FutureBlob)
    test_domain.init(traverse=False)


class TestBase64Text:
    def test_bare_annotation_decodes_base64(self):
        assert Blob(data=TEXT).data == RAW

    def test_annotation_with_field_default_decodes_base64(self):
        assert Blob(data=RAW, padded=TEXT).padded == RAW

    def test_postponed_annotation_decodes_base64(self):
        assert FutureBlob(data=TEXT).data == RAW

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

    def test_to_dict_output_rebuilds_the_bytes(self):
        blob = Blob(data=RAW, chunks=[RAW, b""], named={"a": RAW})
        rebuilt = Blob(**json.loads(json.dumps(blob.to_dict())))
        assert (rebuilt.data, rebuilt.chunks, rebuilt.named) == (
            RAW,
            [RAW, b""],
            {"a": RAW},
        )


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


class TestValuesTheReaderLeavesAlone:
    def test_bytes_value_is_unchanged(self):
        # ``TEXT.encode()`` is valid base64 too, so a decoded value would differ.
        assert Blob(data=TEXT.encode()).data == TEXT.encode()

    def test_str_field_keeps_base64_like_text(self):
        assert Blob(data=RAW, note=TEXT).note == TEXT

    def test_none_stays_none_on_an_optional_field(self):
        assert Blob(data=RAW, maybe=None).maybe is None
