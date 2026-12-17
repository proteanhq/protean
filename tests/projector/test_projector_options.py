import pytest

from protean import Aggregate, Projection, Projector
from protean.exceptions import IncorrectUsageError


class DummyAggregate1(Aggregate):
    pass


class DummyAggregate2(Aggregate):
    pass


class DummyProjection(Projection):
    pass


class DummyProjector(Projector, projector_for=DummyProjection):
    pass


class DummyProjectorWithStreamCategories(
    Projector,
    projector_for=DummyProjection,
    stream_categories=["dummy_stream_1", "dummy_stream_2"],
):
    pass


class DummyProjectorViaAnnotation(
    Projector,
    projector_for=DummyProjection,
    stream_categories=["dummy_stream_1", "dummy_stream_2"],
):
    pass


class DummyProjectorWithOneAggregate(
    Projector, projector_for=DummyProjection, aggregates=[DummyAggregate1]
):
    pass


class DummyProjectorWithTwoAggregates(
    Projector,
    projector_for=DummyProjection,
    aggregates=[DummyAggregate1, DummyAggregate2],
):
    pass


class DummyProjectorWithOneStreamCategory(
    Projector, projector_for=DummyProjection, stream_categories=["dummy_stream_1"]
):
    pass


class DummyProjectorWithExponentialRetry(
    Projector,
    projector_for=DummyProjection,
    stream_categories=["dummy_stream_1"],
    retries=8,
    backoff="exponential",
    retry_exceptions=["protean.exceptions.TransactionError"],
):
    pass


class DummyProjectorWithRetry(
    Projector,
    projector_for=DummyProjection,
    stream_categories=["dummy_stream_1"],
    retries=3,
    backoff="linear",
):
    pass


class DummyProjectorWithStreamCategoriesAndAggregates(
    Projector,
    projector_for=DummyProjection,
    stream_categories=["dummy_stream_1", "dummy_stream_2"],
    aggregates=[DummyAggregate1, DummyAggregate2],
):
    pass


class TestProjectorForOption:
    class DummyProjector(Projector):
        pass

    def test_projector_for_is_mandatory(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(self.DummyProjector)

        assert (
            exc.value.args[0]
            == "Projector `DummyProjector` needs to be associated with a Projection"
        )

    def test_projector_for_specified_as_a_meta_attribute(self, test_domain):
        test_domain.register(DummyProjectorWithStreamCategories)
        assert DummyProjectorWithStreamCategories.meta_.projector_for == DummyProjection

    def test_part_of_defined_via_annotation(
        self,
        test_domain,
    ):
        test_domain.register(DummyProjectorViaAnnotation)

        assert DummyProjectorViaAnnotation.meta_.projector_for == DummyProjection


def test_projector_with_no_aggregates_or_stream_categories_raises_error(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.register(DummyProjector)

    assert (
        exc.value.args[0]
        == "Projector `DummyProjector` needs to be associated with at least one Aggregate or Stream Category"
    )


class TestAggregatesOption:
    def test_aggregate_option_is_empty_list_by_default(self, test_domain):
        test_domain.register(DummyProjectorWithStreamCategories)

        assert DummyProjectorWithStreamCategories.meta_.aggregates == []

    def test_aggregate_as_option(self, test_domain):
        test_domain.register(DummyAggregate1)
        test_domain.register(DummyProjectorWithOneAggregate)
        assert DummyProjectorWithOneAggregate.meta_.aggregates == [DummyAggregate1]

    def test_multiple_aggregates_as_options(self, test_domain):
        test_domain.register(DummyAggregate1)
        test_domain.register(DummyAggregate2)
        test_domain.register(DummyProjectorWithTwoAggregates)
        assert DummyProjectorWithTwoAggregates.meta_.aggregates == [
            DummyAggregate1,
            DummyAggregate2,
        ]


# Projectors take the transient-retry options of event and command handlers.
# The shared wrapper in ``protean.utils.mixins`` reads them.
class TestTransientRetryOptions:
    def test_retry_options_default_to_none(self, test_domain):
        test_domain.register(DummyProjectorWithOneStreamCategory)
        assert DummyProjectorWithOneStreamCategory.meta_.retries is None
        assert DummyProjectorWithOneStreamCategory.meta_.backoff is None
        assert DummyProjectorWithOneStreamCategory.meta_.retry_exceptions is None

    def test_retry_options_are_accepted_and_stored(self, test_domain):
        test_domain.register(DummyProjectorWithExponentialRetry)
        assert DummyProjectorWithExponentialRetry.meta_.retries == 8
        assert DummyProjectorWithExponentialRetry.meta_.backoff == "exponential"
        assert DummyProjectorWithExponentialRetry.meta_.retry_exceptions == [
            "protean.exceptions.TransactionError"
        ]

    def test_retry_options_via_annotation(self, test_domain):
        test_domain.register(DummyProjectorWithRetry)

        assert DummyProjectorWithRetry.meta_.retries == 3
        assert DummyProjectorWithRetry.meta_.backoff == "linear"


class TestStreamCategoriesOption:
    def test_stream_categories_as_option(self, test_domain):
        test_domain.register(DummyProjectorWithStreamCategories)
        assert DummyProjectorWithStreamCategories.meta_.stream_categories == [
            "test::dummy_stream_1",
            "test::dummy_stream_2",
        ]

    def test_stream_categories_derived_from_aggregates(self, test_domain):
        test_domain.register(DummyAggregate1)
        test_domain.register(DummyAggregate2)
        test_domain.register(DummyProjectorWithTwoAggregates)
        assert DummyProjectorWithTwoAggregates.meta_.stream_categories == [
            DummyAggregate1.meta_.stream_category,
            DummyAggregate2.meta_.stream_category,
        ]

    def test_explicit_stream_categories_overrides_aggregates_categories(
        self, test_domain
    ):
        test_domain.register(DummyAggregate1)
        test_domain.register(DummyAggregate2)
        test_domain.register(DummyProjectorWithStreamCategoriesAndAggregates)
        assert (
            DummyProjectorWithStreamCategoriesAndAggregates.meta_.stream_categories
            == [
                "test::dummy_stream_1",
                "test::dummy_stream_2",
            ]
        )
