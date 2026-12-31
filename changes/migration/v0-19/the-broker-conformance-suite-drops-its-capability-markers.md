---
table: adapter-authors
order: 380
---
**The broker conformance suite drops its capability markers**

The `basic_pubsub`, `simple_queuing`, `reliable_messaging`, `ordered_messaging` and `enterprise_streaming` pytest markers are gone.
The suite lives in `tests/conformance/broker/`, and each test names the `BrokerCapabilities` flag it needs.

---fix---

Remove these markers from a custom broker's own tests, and select tests by capability flag.
