"""Run ``Domain.check`` on each skill asset and write the codes it finds.

``argv[1]`` is the skills root, ``argv[2]`` a JSON list of asset paths and
``argv[3]`` the report path. For each asset the report records the codes
``Domain.check`` returns at level warning or error, ``IR_BUILD_FAILED`` when
the IR does not build, or the exception that stopped it. The script writes a
file, not a stream, so start-up logging on stderr cannot corrupt the report.
"""

import importlib.util
import json
import pathlib
import sys

from protean.domain import Domain


def check(label, path, name, ir_failures):
    """Return the codes ``Domain.check`` finds in the asset at ``path``.

    Raises:
        RuntimeError: The asset defines no ``Domain``, or more than one.
    """
    # A file-backed module that stays in ``sys.modules`` while it is
    # checked: rules that read an element's source resolve its module
    # with ``find_spec``, which finds nothing once the module is gone.
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    namespace = vars(module)
    domains = {id(v): v for v in namespace.values() if isinstance(v, Domain)}
    # A folder belongs to one domain, so an asset folder holds one.
    if len(domains) != 1:
        raise RuntimeError(f"asset defines {len(domains)} Domains, not one")
    [domain] = domains.values()
    try:
        report = domain.check()
    finally:
        domain.close()
    found = set()
    for entry in report["errors"]:
        if entry["element"] == "to_ir":
            found.add("IR_BUILD_FAILED")
            ir_failures[label] = entry["message"].removeprefix(
                "Could not build the IR: "
            )
        else:
            found.add(entry["code"])
    found.update(
        entry["code"]
        for entry in report["diagnostics"]
        if entry.get("level") in ("warning", "error")
    )
    return sorted(found)


def main(skills_root, assets, report_path):
    codes = {}
    crashes = {}
    ir_failures = {}
    for index, path in enumerate(assets):
        label = path.relative_to(skills_root).as_posix()
        name = f"_dx_check_{index}_"
        try:
            codes[label] = check(label, path, name, ir_failures)
        except Exception as exc:  # report the asset, then keep going
            crashes[label] = f"{type(exc).__name__}: {exc}"
        finally:
            sys.modules.pop(name, None)
    report = {"codes": codes, "crashes": crashes, "ir_failures": ir_failures}
    report_path.write_text(json.dumps(report))


if __name__ == "__main__":
    main(
        pathlib.Path(sys.argv[1]),
        [pathlib.Path(p) for p in json.loads(sys.argv[2])],
        pathlib.Path(sys.argv[3]),
    )
