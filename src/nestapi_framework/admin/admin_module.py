from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from fastapi import Body, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import BadRequestException, NotFoundException
from nestapi_framework.common.interfaces import CanActivate, ValueProvider
from nestapi_framework.database.prisma.service import PrismaService, get_latest_prisma_service
from nestapi_framework.decorators.controller import Controller
from nestapi_framework.decorators.injectable import Injectable
from nestapi_framework.decorators.lifecycle import UseGuards
from nestapi_framework.decorators.module import Global, Module
from nestapi_framework.decorators.routes import Delete, Get, Patch, Post

T = TypeVar("T", bound=type[Any])

ADMIN_RESOURCE_METADATA_KEY = "__nestapi_admin_resource__"


@dataclass(frozen=True, slots=True)
class AdminFieldInfo:
    name: str
    field_type: str
    required: bool = True
    readonly: bool = False


@dataclass(frozen=True, slots=True)
class AdminResourceConfig:
    """Declarative metadata for a model managed in `AdminModule`."""

    model: str
    label: str
    schema: type[BaseModel] | None = None
    search_fields: tuple[str, ...] = ()
    readonly_fields: tuple[str, ...] = ("id", "created_at", "updated_at")
    id_field: str = "id"
    actions: tuple[str, ...] = ()
    fields: tuple[AdminFieldInfo, ...] = field(default_factory=tuple)

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "label": self.label,
            "idField": self.id_field,
            "searchFields": list(self.search_fields),
            "readonlyFields": list(self.readonly_fields),
            "actions": list(self.actions),
            "fields": [
                {
                    "name": f.name,
                    "type": f.field_type,
                    "required": f.required,
                    "readonly": f.readonly,
                }
                for f in self.fields
            ],
        }


def _introspect_schema_fields(
    schema: type[BaseModel] | None,
    readonly_fields: Sequence[str],
) -> tuple[AdminFieldInfo, ...]:
    if schema is None:
        return ()
    ro_set = set(readonly_fields)
    result: list[AdminFieldInfo] = []
    for f_name, f_info in schema.model_fields.items():
        ann = f_info.annotation
        type_name = getattr(ann, "__name__", str(ann)) if ann is not None else "any"
        result.append(
            AdminFieldInfo(
                name=f_name,
                field_type=type_name,
                required=f_info.is_required(),
                readonly=f_name in ro_set,
            )
        )
    return tuple(result)


class ModelAdmin:
    """Optional OOP base class for `@AdminResource`-decorated admin views."""

    model: str = ""
    label: str = ""
    schema: type[BaseModel] | None = None
    search_fields: tuple[str, ...] = ()
    readonly_fields: tuple[str, ...] = ("id", "created_at", "updated_at")
    id_field: str = "id"
    actions: tuple[str, ...] = ()


def AdminResource(
    *,
    model: str,
    schema: type[BaseModel] | None = None,
    label: str | None = None,
    search_fields: Sequence[str] = (),
    readonly_fields: Sequence[str] = ("id", "created_at", "updated_at"),
    id_field: str = "id",
    actions: Sequence[str] = (),
) -> Any:
    """Register a Prisma model with `AdminModule`'s auto-generated Admin Studio."""

    def decorator(cls: T) -> T:
        ro = tuple(readonly_fields)
        cfg = AdminResourceConfig(
            model=model,
            label=label or model.replace("_", " ").title() + "s",
            schema=schema,
            search_fields=tuple(search_fields),
            readonly_fields=ro,
            id_field=id_field,
            actions=tuple(actions),
            fields=_introspect_schema_fields(schema, ro),
        )
        setattr(cls, ADMIN_RESOURCE_METADATA_KEY, cfg)
        return cls

    return decorator


def get_admin_resource_config(item: Any) -> AdminResourceConfig | None:
    if isinstance(item, AdminResourceConfig):
        return item
    cfg: AdminResourceConfig | None = getattr(item, ADMIN_RESOURCE_METADATA_KEY, None)
    return cfg


@Injectable(scope=Scope.SINGLETON)
class AdminRegistry:
    """Holds all registered `AdminResourceConfig` definitions for the Admin Studio."""

    def __init__(self, resources: Sequence[Any] = ()) -> None:
        self._resources: dict[str, AdminResourceConfig] = {}
        for item in resources:
            self.register(item)

    def register(self, item: Any) -> None:
        cfg = get_admin_resource_config(item)
        if cfg is None:
            raise BadRequestException(
                f"Object '{item!r}' is not an AdminResourceConfig or @AdminResource class."
            )
        self._resources[cfg.model] = cfg

    def get(self, model: str) -> AdminResourceConfig:
        cfg = self._resources.get(model)
        if cfg is None:
            raise NotFoundException(f"Admin resource '{model}' is not registered")
        return cfg

    def all(self) -> list[AdminResourceConfig]:
        return list(self._resources.values())


def _coerce_id(raw_id: str) -> int | str:
    return int(raw_id) if raw_id.isdigit() else raw_id


def _render_admin_html(title: str, api_base: str) -> str:
    safe_title = html.escape(title)
    safe_base = html.escape(api_base)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_title}</title>
  <style>
    :root {{ --bg:#0f172a; --card:#1e293b; --text:#f8fafc; --muted:#94a3b8; --accent:#38bdf8; }}
    body {{ margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg);
            color:var(--text); display:flex; min-height:100vh; }}
    aside {{ width:240px; background:var(--card); padding:1.25rem;
             border-right:1px solid #334155; }}
    main {{ flex:1; padding:1.5rem 2rem; overflow:auto; }}
    h1 {{ font-size:1.1rem; margin:0 0 1rem; color:var(--accent); }}
    .nav-btn {{ display:block; width:100%; text-align:left; background:none; border:none;
                color:var(--text); padding:0.55rem 0.75rem; border-radius:6px; cursor:pointer; }}
    .nav-btn:hover, .nav-btn.active {{ background:#334155; }}
    table {{ width:100%; border-collapse:collapse; margin-top:1rem; background:var(--card);
             border-radius:8px; overflow:hidden; }}
    th, td {{ padding:0.65rem 0.9rem; border-bottom:1px solid #334155; text-align:left; }}
    th {{ color:var(--muted); font-size:0.8rem; text-transform:uppercase; }}
    .toolbar {{ display:flex; gap:0.75rem; align-items:center; }}
    input {{ background:#0f172a; border:1px solid #334155; color:var(--text);
             padding:0.45rem 0.7rem; border-radius:6px; }}
    button.primary {{ background:var(--accent); color:#0f172a; border:none; padding:0.45rem 0.9rem;
                      border-radius:6px; font-weight:600; cursor:pointer; }}
  </style>
</head>
<body>
  <aside>
    <h1>{safe_title}</h1>
    <div id="nav"></div>
  </aside>
  <main>
    <div class="toolbar">
      <h2 id="model-title" style="margin:0;flex:1">Select a model</h2>
      <input id="search" placeholder="Search..." />
      <button class="primary" onclick="loadRecords()">Refresh</button>
    </div>
    <div id="table-wrap"></div>
  </main>
  <script>
    const API = "{safe_base}";
    let models = [], current = null;
    async function init() {{
      const res = await fetch(API + "/models");
      models = (await res.json()).models || [];
      const nav = document.getElementById("nav");
      nav.innerHTML = models.map(m =>
        `<button class="nav-btn" onclick="selectModel('${{m.model}}')">${{m.label}}</button>`
      ).join("");
      if (models.length) selectModel(models[0].model);
    }}
    function selectModel(m) {{
      current = models.find(x => x.model === m);
      document.getElementById("model-title").textContent = current.label;
      loadRecords();
    }}
    async function loadRecords() {{
      if (!current) return;
      const q = encodeURIComponent(document.getElementById("search").value || "");
      const res = await fetch(`${{API}}/${{current.model}}?search=${{q}}`);
      const data = await res.json();
      const rows = data.items || [];
      if (!rows.length) {{
        document.getElementById("table-wrap").innerHTML = "<p>No records found.</p>";
        return;
      }}
      const cols = Object.keys(rows[0]);
      const head = cols.map(c => `<th>${{c}}</th>`).join("");
      const body = rows
        .map(r => `<tr>${{cols.map(c => `<td>${{r[c] ?? ""}}</td>`).join("")}}</tr>`)
        .join("");
      document.getElementById("table-wrap").innerHTML =
        `<table><thead><tr>${{head}}</tr></thead><tbody>${{body}}</tbody></table>`;
    }}
    init();
  </script>
</body>
</html>"""


class AdminModule:
    """Dynamic module mounting a Django-inspired auto-generated Admin Studio + REST API."""

    @classmethod
    def for_root(
        cls,
        prefix: str = "/admin",
        *,
        resources: Sequence[Any] = (),
        auth_guard: type[CanActivate] | CanActivate | None = None,
        title: str = "NestAPI Admin Studio",
        is_global: bool = True,
    ) -> type[Any]:
        norm_prefix = "/" + prefix.strip("/") if prefix.strip("/") else "/admin"
        registry = AdminRegistry(resources=resources)

        @Controller(norm_prefix, tags=["Admin"])
        class AdminController:
            def __init__(
                self,
                reg: AdminRegistry,
                prisma: PrismaService | None = None,
            ) -> None:
                self._reg = reg
                self._prisma = prisma

            def _get_delegate(self, model: str) -> Any:
                svc = self._prisma or get_latest_prisma_service()
                if svc is None:
                    raise BadRequestException(
                        "AdminModule requires PrismaModule.for_root() to be registered."
                    )
                return getattr(svc.active_client, model)

            @Get("/")
            async def studio_ui(self) -> HTMLResponse:
                return HTMLResponse(_render_admin_html(title, f"{norm_prefix}/api"))

            @Get("/api/models")
            async def list_models(self) -> dict[str, Any]:
                return {"models": [r.to_metadata_dict() for r in self._reg.all()]}

            @Get("/api/{model}")
            async def list_records(
                self,
                model: str,
                search: str | None = Query(default=None),
                skip: int = Query(default=0, ge=0),
                limit: int = Query(default=50, ge=1, le=200),
            ) -> dict[str, Any]:
                cfg = self._reg.get(model)
                delegate = self._get_delegate(cfg.model)
                where: dict[str, Any] | None = None
                if search and cfg.search_fields:
                    where = {
                        "OR": [
                            {f: {"contains": search, "mode": "insensitive"}}
                            for f in cfg.search_fields
                        ]
                    }
                kwargs: dict[str, Any] = {"skip": skip, "take": limit}
                if where is not None:
                    kwargs["where"] = where
                items = await delegate.find_many(**kwargs)
                total = await delegate.count(where=where) if where else await delegate.count()
                serialized = [
                    i.model_dump(mode="json") if isinstance(i, BaseModel) else i for i in items
                ]
                return {"model": cfg.model, "items": serialized, "total": total}

            @Get("/api/{model}/{item_id}")
            async def get_record(self, model: str, item_id: str) -> Any:
                cfg = self._reg.get(model)
                delegate = self._get_delegate(cfg.model)
                rec = await delegate.find_unique(where={cfg.id_field: _coerce_id(item_id)})
                if rec is None:
                    raise NotFoundException(f"{cfg.model} '{item_id}' not found")
                return rec.model_dump(mode="json") if isinstance(rec, BaseModel) else rec

            @Post("/api/{model}", status_code=201)
            async def create_record(self, model: str, payload: dict[str, Any] = Body(...)) -> Any:
                cfg = self._reg.get(model)
                delegate = self._get_delegate(cfg.model)
                clean = {k: v for k, v in payload.items() if k not in cfg.readonly_fields}
                if cfg.schema is not None:
                    # Validate only provided writable fields if schema has readonly required cols
                    for ro_f in cfg.readonly_fields:
                        clean.pop(ro_f, None)
                rec = await delegate.create(data=clean)
                return rec.model_dump(mode="json") if isinstance(rec, BaseModel) else rec

            @Patch("/api/{model}/{item_id}")
            async def update_record(
                self, model: str, item_id: str, payload: dict[str, Any] = Body(...)
            ) -> Any:
                cfg = self._reg.get(model)
                delegate = self._get_delegate(cfg.model)
                clean = {k: v for k, v in payload.items() if k not in cfg.readonly_fields}
                try:
                    rec = await delegate.update(
                        where={cfg.id_field: _coerce_id(item_id)},
                        data=clean,
                    )
                except KeyError as exc:
                    raise NotFoundException(f"{cfg.model} '{item_id}' not found") from exc
                return rec.model_dump(mode="json") if isinstance(rec, BaseModel) else rec

            @Delete("/api/{model}/{item_id}")
            async def delete_record(self, model: str, item_id: str) -> dict[str, Any]:
                cfg = self._reg.get(model)
                delegate = self._get_delegate(cfg.model)
                try:
                    await delegate.delete(where={cfg.id_field: _coerce_id(item_id)})
                except KeyError as exc:
                    raise NotFoundException(f"{cfg.model} '{item_id}' not found") from exc
                return {"deleted": True, "model": cfg.model, "id": _coerce_id(item_id)}

        if auth_guard is not None:
            UseGuards(auth_guard)(AdminController)

        @Module(
            controllers=[AdminController],
            providers=[ValueProvider(provide=AdminRegistry, use_value=registry)],
            exports=[AdminRegistry],
        )
        class _AdminDynamicModule:
            pass

        _AdminDynamicModule.__name__ = "AdminDynamicModule"
        if is_global:
            Global()(_AdminDynamicModule)
        return _AdminDynamicModule
