# Domain

The central registry object. Create one per bounded context to register all
domain elements, load configuration, and initialize and shut down
infrastructure adapters.

See [Compose a Domain](../../guides/compose-a-domain/index.md) for a practical guide.

::: protean.domain.Domain
    options:
      show_root_heading: false
      members:
        - __init__
        - init
        - domain_context
        - has_outbox
        - camel_case_name
        - normalized_name
        - register
        - close
        - process
        - repository_for
        - register_event_enricher
        - event_enricher
        - register_command_enricher
        - command_enricher
        - register_aggregate_enricher
        - aggregate_enricher
      filters: []
