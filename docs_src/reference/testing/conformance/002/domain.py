import importlib.util
from pathlib import Path

# The Color type is the one the custom-fields guide defines. Its folder name
# has a hyphen, so it loads by file path.
_path = (
    Path(__file__).parents[4]
    / "guides/domain-definition/fields/custom-fields/001/domain.py"
)
_spec = importlib.util.spec_from_file_location("custom_fields_example", _path)
if _spec is None or _spec.loader is None:
    raise ImportError(f"No module at {_path}")
_example = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_example)
Color = _example.Color
parse_color = _example.parse_color
color_to_hex = _example.color_to_hex


# --8<-- [start:test]
from protean.fields import field


def test_color_field_conformance():
    run_custom_field_conformance(
        Color,
        field(converter=parse_color, serializer=color_to_hex),
        valid_input="#3366ff",
        expected=Color("#3366FF"),
        invalid_input="not-a-color",
    )


# --8<-- [end:test]


# The test above calls this name at run time, so the import can sit last.
# --8<-- [start:import]
from protean.integrations.pytest.custom_field_conformance import (
    run_custom_field_conformance,
)
# --8<-- [end:import]
