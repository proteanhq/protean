**Breaking.** [Server] The `dlq_depth` of a broker subscriber now counts the entries in its dead letter queue on its own broker, where it was always `0`. With priority lanes on, the `dlq_depth` of a stream subscription also counts its backfill dead letter queue. An alert on a depth above 0 can start to fire (#2941).

**Migration:** [DLQ depth counts subscriber and backfill DLQs](https://docs.proteanhq.com/reference/migration/v0-19/#dlq-depth-counts-subscriber-and-backfill-dlqs)
