from protean.core import aggregate


def describe(value):
    match value:
        case aggregate.BaseAggregate():
            return "aggregate"
    return "other"
