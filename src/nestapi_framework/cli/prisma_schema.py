from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_PRISMA_TO_PY: dict[str, str] = {
    "String": "str",
    "Int": "int",
    "BigInt": "int",
    "Float": "float",
    "Decimal": "float",
    "Boolean": "bool",
    "DateTime": "datetime",
    "Json": "dict[str, Any]",
    "Bytes": "bytes",
}

_CLI_TYPE_TO_PRISMA: dict[str, tuple[str, str]] = {
    "str": ("String", "str"),
    "string": ("String", "str"),
    "int": ("Int", "int"),
    "float": ("Float", "float"),
    "bool": ("Boolean", "bool"),
    "boolean": ("Boolean", "bool"),
    "datetime": ("DateTime", "datetime"),
    "json": ("Json", "dict[str, Any]"),
}

_MODEL_BLOCK_RE = re.compile(r"model\s+([A-Z][A-Za-z0-9_]*)\s*\{([^}]*)\}", re.MULTILINE)
_FIELD_LINE_RE = re.compile(
    r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+([A-Za-z_][A-Za-z0-9_]*)(\?)?(\[\])?(.*)$"
)


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """Normalized model field shared between CLI `--fields` and `prisma/schema.prisma`."""

    name: str
    prisma_type: str
    py_type: str
    optional: bool = False
    is_id: bool = False
    is_unique: bool = False
    has_default: bool = False


@dataclass(frozen=True, slots=True)
class PrismaModelSpec:
    """Parsed `model Name { ... }` definition from `prisma/schema.prisma`."""

    name: str
    fields: tuple[FieldSpec, ...]


def parse_fields_spec(fields_str: str) -> list[FieldSpec]:
    """Parse CLI field definitions like `'title:str price:float published:bool notes:str?'`."""
    specs: list[FieldSpec] = []
    for raw_token in fields_str.replace(",", " ").split():
        token = raw_token.strip()
        if not token or ":" not in token:
            continue
        f_name, raw_type = token.split(":", 1)
        f_name = f_name.strip()
        raw_type = raw_type.strip()
        optional = raw_type.endswith("?")
        clean_type = raw_type.rstrip("?").lower()
        prisma_t, py_t = _CLI_TYPE_TO_PRISMA.get(clean_type, ("String", "str"))
        specs.append(
            FieldSpec(
                name=f_name,
                prisma_type=prisma_t,
                py_type=py_t,
                optional=optional,
            )
        )
    return specs


def parse_prisma_models(schema_text: str) -> list[PrismaModelSpec]:
    """Parse all `model ... { ... }` blocks from a `prisma/schema.prisma` file."""
    models: list[PrismaModelSpec] = []
    for match in _MODEL_BLOCK_RE.finditer(schema_text):
        model_name = match.group(1)
        body = match.group(2)
        parsed_fields: list[FieldSpec] = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("//") or stripped.startswith("@@"):
                continue
            fm = _FIELD_LINE_RE.match(stripped)
            if not fm:
                continue
            f_name, f_type, opt_mark, list_mark, attrs = fm.groups()
            if list_mark or f_type not in _PRISMA_TO_PY:
                # Skip relation navigation fields (`Post[]`, `User`)
                continue
            parsed_fields.append(
                FieldSpec(
                    name=f_name,
                    prisma_type=f_type,
                    py_type=_PRISMA_TO_PY[f_type],
                    optional=bool(opt_mark),
                    is_id="@id" in attrs,
                    is_unique="@unique" in attrs,
                    has_default="@default(" in attrs or "@updatedAt" in attrs,
                )
            )
        models.append(PrismaModelSpec(name=model_name, fields=tuple(parsed_fields)))
    return models


def render_prisma_model_block(model_name: str, fields: list[FieldSpec]) -> str:
    """Render a clean `model <Name> { ... }` block ready to append to `prisma/schema.prisma`."""
    lines = [
        f"model {model_name} {{",
        "  id        Int      @id @default(autoincrement())",
    ]
    if not fields:
        lines.append("  name      String")
        lines.append("  description String?")
    else:
        for f in fields:
            if f.name in {"id", "createdAt", "updatedAt", "created_at", "updated_at"}:
                continue
            opt = "?" if f.optional else ""
            lines.append(f"  {f.name:<10} {f.prisma_type}{opt}")
    lines.extend(
        [
            "  createdAt DateTime @default(now())",
            "  updatedAt DateTime @updatedAt",
            "}",
        ]
    )
    return "\n".join(lines) + "\n"


def append_model_to_schema(
    schema_path: Path,
    model_name: str,
    fields: list[FieldSpec],
) -> bool:
    """Idempotently append `model <model_name>` to `schema_path`. Returns True if modified."""
    if not schema_path.is_file():
        return False
    existing = schema_path.read_text(encoding="utf-8")
    if re.search(rf"\bmodel\s+{re.escape(model_name)}\s*\{{", existing):
        return False
    block = render_prisma_model_block(model_name, fields)
    sep = "\n\n" if existing.strip() else ""
    schema_path.write_text(existing.rstrip() + sep + block, encoding="utf-8")
    return True
