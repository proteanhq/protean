# --8<-- [start:full]
import uuid

from bookshelf import domain
from bookshelf.commands import AddBook

from protean.infra import CausationNode
from protean.utils.globals import current_domain


def add_traced_book() -> str:
    trace_id = str(uuid.uuid4())
    domain.process(
        AddBook(title="Dune", author="Frank Herbert", price_amount=15.99),
        correlation_id=trace_id,
    )
    return trace_id


def print_trace(correlation_id: str) -> CausationNode | None:
    # The tree starts at the first command that carried the correlation ID
    store = current_domain.event_store
    tree = store.build_causation_tree(correlation_id)

    def show(node: CausationNode, depth: int = 0) -> None:
        print(f"{'  ' * depth}{node.message_type} ({node.kind})")
        for child in node.children:
            show(child, depth + 1)

    if tree is not None:
        show(tree)
    return tree


if __name__ == "__main__":
    domain.init()
    with domain.domain_context():
        trace_id = add_traced_book()
        print(f"Correlation ID: {trace_id}")
        print_trace(trace_id)
# --8<-- [end:full]
