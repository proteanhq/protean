from protean.port.broker import BrokerCapabilities


class TestBrokerCapabilities:
    def test_individual_capabilities(self):
        assert BrokerCapabilities.PUBLISH
        assert BrokerCapabilities.SUBSCRIBE
        assert BrokerCapabilities.CONSUMER_GROUPS
        assert BrokerCapabilities.ACK_NACK
        assert BrokerCapabilities.DELIVERY_GUARANTEES
        assert BrokerCapabilities.MESSAGE_ORDERING
        assert BrokerCapabilities.BLOCKING_READ
        assert BrokerCapabilities.DEAD_LETTER_QUEUE
        assert BrokerCapabilities.STREAM_PARTITIONING
        assert BrokerCapabilities.STREAM_RETENTION

    def test_capability_combination(self):
        basic_capabilities = BrokerCapabilities.PUBLISH | BrokerCapabilities.SUBSCRIBE
        assert BrokerCapabilities.PUBLISH in basic_capabilities
        assert BrokerCapabilities.SUBSCRIBE in basic_capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS not in basic_capabilities

    def test_basic_pubsub_capability_set(self):
        capabilities = BrokerCapabilities.BASIC_PUBSUB
        assert BrokerCapabilities.PUBLISH in capabilities
        assert BrokerCapabilities.SUBSCRIBE in capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS not in capabilities

    def test_simple_queuing_capability_set(self):
        capabilities = BrokerCapabilities.SIMPLE_QUEUING
        assert BrokerCapabilities.PUBLISH in capabilities
        assert BrokerCapabilities.SUBSCRIBE in capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS in capabilities
        assert BrokerCapabilities.ACK_NACK not in capabilities

    def test_reliable_messaging_capability_set(self):
        capabilities = BrokerCapabilities.RELIABLE_MESSAGING
        assert BrokerCapabilities.PUBLISH in capabilities
        assert BrokerCapabilities.SUBSCRIBE in capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS in capabilities
        assert BrokerCapabilities.ACK_NACK in capabilities
        assert BrokerCapabilities.DELIVERY_GUARANTEES in capabilities
        assert BrokerCapabilities.MESSAGE_ORDERING not in capabilities

    def test_ordered_messaging_capability_set(self):
        capabilities = BrokerCapabilities.ORDERED_MESSAGING
        assert BrokerCapabilities.PUBLISH in capabilities
        assert BrokerCapabilities.SUBSCRIBE in capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS in capabilities
        assert BrokerCapabilities.ACK_NACK in capabilities
        assert BrokerCapabilities.DELIVERY_GUARANTEES in capabilities
        assert BrokerCapabilities.MESSAGE_ORDERING in capabilities
        assert BrokerCapabilities.DEAD_LETTER_QUEUE not in capabilities

    def test_enterprise_streaming_capability_set(self):
        capabilities = BrokerCapabilities.ENTERPRISE_STREAMING
        assert BrokerCapabilities.PUBLISH in capabilities
        assert BrokerCapabilities.SUBSCRIBE in capabilities
        assert BrokerCapabilities.CONSUMER_GROUPS in capabilities
        assert BrokerCapabilities.ACK_NACK in capabilities
        assert BrokerCapabilities.DELIVERY_GUARANTEES in capabilities
        assert BrokerCapabilities.MESSAGE_ORDERING in capabilities
        assert BrokerCapabilities.BLOCKING_READ in capabilities
        assert BrokerCapabilities.DEAD_LETTER_QUEUE in capabilities
        assert BrokerCapabilities.STREAM_PARTITIONING in capabilities
        assert BrokerCapabilities.STREAM_RETENTION in capabilities

    def test_capability_hierarchy(self):
        simple = BrokerCapabilities.SIMPLE_QUEUING
        basic_pubsub = BrokerCapabilities.BASIC_PUBSUB
        assert (simple & basic_pubsub) == basic_pubsub

        reliable = BrokerCapabilities.RELIABLE_MESSAGING
        assert (reliable & simple) == simple

        ordered = BrokerCapabilities.ORDERED_MESSAGING
        assert (ordered & reliable) == reliable

        enterprise = BrokerCapabilities.ENTERPRISE_STREAMING
        assert (enterprise & ordered) == ordered

    def test_capability_subtraction(self):
        full_capabilities = BrokerCapabilities.ENTERPRISE_STREAMING
        without_dlq = full_capabilities & ~BrokerCapabilities.DEAD_LETTER_QUEUE

        assert BrokerCapabilities.PUBLISH in without_dlq
        assert BrokerCapabilities.DEAD_LETTER_QUEUE not in without_dlq
        assert BrokerCapabilities.STREAM_RETENTION in without_dlq

    def test_capability_checks_with_flag_operators(self):
        """`in` checks every flag of a set, and `&` finds a shared flag."""
        reliable = BrokerCapabilities.RELIABLE_MESSAGING

        assert BrokerCapabilities.PUBLISH in reliable
        assert BrokerCapabilities.ACK_NACK in reliable
        assert BrokerCapabilities.BLOCKING_READ not in reliable

        basic = BrokerCapabilities.PUBLISH | BrokerCapabilities.SUBSCRIBE
        assert basic in reliable

        advanced = BrokerCapabilities.BLOCKING_READ | BrokerCapabilities.ACK_NACK
        assert (reliable & advanced) == BrokerCapabilities.ACK_NACK

        assert advanced not in reliable

        assert not reliable & (
            BrokerCapabilities.BLOCKING_READ | BrokerCapabilities.STREAM_PARTITIONING
        )

        # The empty set is in every set and shares no flag with any
        assert BrokerCapabilities(0) in reliable
        assert not reliable & BrokerCapabilities(0)

    def test_capability_set_completeness(self):
        basic_pubsub = BrokerCapabilities.BASIC_PUBSUB
        expected = BrokerCapabilities.PUBLISH | BrokerCapabilities.SUBSCRIBE
        assert basic_pubsub == expected

        simple = BrokerCapabilities.SIMPLE_QUEUING
        expected = BrokerCapabilities.BASIC_PUBSUB | BrokerCapabilities.CONSUMER_GROUPS
        assert simple == expected

        reliable = BrokerCapabilities.RELIABLE_MESSAGING
        expected = (
            BrokerCapabilities.SIMPLE_QUEUING
            | BrokerCapabilities.ACK_NACK
            | BrokerCapabilities.DELIVERY_GUARANTEES
        )
        assert reliable == expected
