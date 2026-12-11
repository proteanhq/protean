from protean.utils.globals import current_domain


def enrich(aggregate):
    pass


current_domain.register_aggregate_enricher(enrich)
