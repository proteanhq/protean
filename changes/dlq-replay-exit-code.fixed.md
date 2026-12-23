**Breaking.** [CLI] `protean dlq replay` now exits 1 when it prints "Failed to replay message". It exited 0, so a script read the failed replay as a success (#2941).

**Migration:** [`protean dlq replay` exits 1 when the replay fails](https://docs.proteanhq.com/reference/migration/v0-19/#protean-dlq-replay-exits-1-when-the-replay-fails)
