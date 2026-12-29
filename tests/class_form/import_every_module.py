"""Import every module of ``protean`` and print a JSON report.

The report holds the number of element classes created, the Pydantic deprecation
messages those classes gave, and the names of the modules that did not import.
``test_pydantic_hooks.py`` runs it in a child interpreter.
"""

import importlib
import json
import pkgutil
import warnings


def subclasses(cls):
    for sub in type.__subclasses__(cls):
        yield sub
        yield from subclasses(sub)


def main():
    failed = []
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        protean = importlib.import_module("protean")
        for module in pkgutil.walk_packages(
            protean.__path__, "protean.", onerror=failed.append
        ):
            if module.name.endswith("__main__"):
                continue
            try:
                importlib.import_module(module.name)
            except ImportError:
                failed.append(module.name)
        messages = [str(w.message) for w in record if "Use of the" in str(w.message)]

    model = importlib.import_module("pydantic").BaseModel
    metaclass = importlib.import_module(
        "protean.utils.element_metaclass"
    ).ElementModelMetaclass
    created = {cls for cls in subclasses(model) if isinstance(cls, metaclass)}
    print(json.dumps({"created": len(created), "messages": messages, "failed": failed}))


if __name__ == "__main__":
    main()
