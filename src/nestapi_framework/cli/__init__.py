from __future__ import annotations

from nestapi_framework.cli.commands import (
    BaseCommand,
    Command,
    CommandMetadata,
    get_command_metadata,
    get_registered_commands,
    run_management_command,
)
from nestapi_framework.cli.prisma_schema import (
    FieldSpec,
    PrismaModelSpec,
    append_model_to_schema,
    parse_fields_spec,
    parse_prisma_models,
)

__all__ = [
    "BaseCommand",
    "Command",
    "CommandMetadata",
    "FieldSpec",
    "PrismaModelSpec",
    "append_model_to_schema",
    "get_command_metadata",
    "get_registered_commands",
    "parse_fields_spec",
    "parse_prisma_models",
    "run_management_command",
]
