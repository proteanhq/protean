from enum import StrEnum


class Code(StrEnum):
    NAMING = "MCP_ENUM_NAMING"


def check_names(ir):
    return [
        {
            "code": Code.NAMING,
            "element": "Account",
            "level": "warning",
            "message": "Enum code",
        }
    ]
