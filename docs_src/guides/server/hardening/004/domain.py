from protean import Domain

domain = Domain(name="Tooling")


# --8<-- [start:close]
def do_the_work() -> None: ...


def run_tool():
    try:
        with domain.domain_context():
            do_the_work()
    finally:
        domain.close()


# --8<-- [end:close]

domain.init()
