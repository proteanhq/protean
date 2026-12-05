"""A ``[lint].rules`` module that prints when it is imported and when it runs."""

print("LINTIMPORT")


def check_names(ir):
    print("LINTRUN")
    return []
