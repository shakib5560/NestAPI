from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import (
    CircularDependencyException,
    NestAPIException,
    ProviderNotFoundException,
)
from nestapi_framework.common.interfaces import (
    ClassProvider,
    FactoryProvider,
    MiddlewareConsumer,
    Provider,
    ValueProvider,
)
from nestapi_framework.decorators.injectable import get_injectable_metadata
from nestapi_framework.decorators.module import (
    ModuleMetadata,
    get_module_metadata,
    is_global_module,
)


@dataclass(eq=False)
class ProviderBinding:
    """Resolved provider binding owned by a specific module."""

    token: Any
    provider: ClassProvider | ValueProvider | FactoryProvider
    scope: Scope
    owner_module: ModuleRef


@dataclass
class ModuleRef:
    """Runtime representation of a loaded NestAPI module."""

    module_cls: type[Any]
    metadata: ModuleMetadata
    instance: Any = None
    own_providers: dict[Any, ProviderBinding] = field(default_factory=dict)
    exports: dict[Any, ProviderBinding] = field(default_factory=dict)
    visible_providers: dict[Any, ProviderBinding] = field(default_factory=dict)
    middleware_consumer: MiddlewareConsumer = field(default_factory=MiddlewareConsumer)

    @property
    def name(self) -> str:
        """Return the human-readable module class name."""
        return self.module_cls.__name__


def _normalize_provider(provider: Provider, owner_module: ModuleRef) -> ProviderBinding:
    if isinstance(provider, ValueProvider):
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=Scope.SINGLETON,
            owner_module=owner_module,
        )
    if isinstance(provider, FactoryProvider):
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=provider.scope,
            owner_module=owner_module,
        )
    if isinstance(provider, ClassProvider):
        injectable_meta = get_injectable_metadata(provider.use_class)
        scope = provider.scope or (injectable_meta.scope if injectable_meta else Scope.SINGLETON)
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=scope,
            owner_module=owner_module,
        )
    if isinstance(provider, type):
        injectable_meta = get_injectable_metadata(provider)
        scope = injectable_meta.scope if injectable_meta else Scope.SINGLETON
        return ProviderBinding(
            token=provider,
            provider=ClassProvider(provide=provider, use_class=provider, scope=scope),
            scope=scope,
            owner_module=owner_module,
        )
    raise NestAPIException(f"Invalid provider definition: {provider!r}")


class ModuleLoader:
    """Resolves the `@Module` dependency graph, detects cycles, and enforces encapsulation."""

    def __init__(self) -> None:
        self._modules: dict[type[Any], ModuleRef] = {}
        self._load_order: list[ModuleRef] = []

    def load(self, root_module: type[Any]) -> list[ModuleRef]:
        """Load the module graph starting from `root_module` in topological order.

        Two-pass strategy:

        **Pass 1** (DFS ``_visit``): Build every ``ModuleRef`` with ``own_providers``,
        ``exports``, and ``visible_providers`` populated from direct imports only —
        exactly as before, so non-global encapsulation is unchanged.

        **Pass 2** (post-DFS): Collect every ``ProviderBinding`` exported by a
        ``@Global()`` module and inject them into every *other* module's
        ``visible_providers``, respecting strict precedence:

        1. Own providers win.
        2. Explicitly imported module exports win.
        3. Global exports fill gaps (tokens not yet present).

        If two ``@Global()`` modules export the same token a ``NestAPIException``
        is raised immediately, so the conflict is never silently resolved.
        """
        self._modules.clear()
        self._load_order.clear()
        self._visit(root_module, visiting=[])

        # --- Pass 2: gather and propagate global exports -----------------------
        global_exports: dict[Any, ProviderBinding] = {}  # token -> binding

        for mod_ref in self._load_order:
            if not is_global_module(mod_ref.module_cls):
                continue
            for token, binding in mod_ref.exports.items():
                if token in global_exports and global_exports[token].owner_module is not mod_ref:
                    existing_owner = global_exports[token].owner_module.name
                    token_name = getattr(token, "__name__", repr(token))
                    raise NestAPIException(
                        f"Global module conflict: token '{token_name}' "
                        f"is exported by both '{existing_owner}' and '{mod_ref.name}'. "
                        "Only one @Global() module may export a given token."
                    )
                global_exports[token] = binding

        # Inject global exports into every module that does not already own or
        # explicitly import the token (global exports are lowest-precedence).
        for mod_ref in self._load_order:
            for token, binding in global_exports.items():
                if token not in mod_ref.visible_providers:
                    mod_ref.visible_providers[token] = binding

        return list(self._load_order)

    def get_module_ref(self, module_cls: type[Any]) -> ModuleRef | None:
        """Return the loaded `ModuleRef` for `module_cls`, if loaded."""
        return self._modules.get(module_cls)

    def _visit(self, module_cls: type[Any], visiting: list[type[Any]]) -> ModuleRef:
        if module_cls in visiting:
            cycle_start = visiting.index(module_cls)
            cycle = [m.__name__ for m in [*visiting[cycle_start:], module_cls]]
            raise CircularDependencyException(cycle, kind="module dependency")

        if module_cls in self._modules:
            return self._modules[module_cls]

        metadata = get_module_metadata(module_cls)
        if metadata is None:
            raise NestAPIException(
                f"Class '{module_cls.__name__}' is not decorated with @Module()."
            )

        visiting.append(module_cls)
        imported_refs: list[ModuleRef] = []
        for imported_cls in metadata.imports:
            imported_refs.append(self._visit(imported_cls, visiting))
        visiting.pop()

        module_ref = ModuleRef(module_cls=module_cls, metadata=metadata)
        module_ref.instance = module_cls()

        # 1. Collect exported providers from imported modules
        for imp_ref in imported_refs:
            for token, binding in imp_ref.exports.items():
                module_ref.visible_providers[token] = binding

        # 2. Register this module's own providers (taking precedence over imports)
        for raw_provider in metadata.providers:
            binding = _normalize_provider(raw_provider, module_ref)
            module_ref.own_providers[binding.token] = binding
            module_ref.visible_providers[binding.token] = binding

        # 3. Resolve exports (own providers, imported providers, or re-exported modules)
        for export_item in metadata.exports:
            if isinstance(export_item, type) and get_module_metadata(export_item) is not None:
                # Re-export all exports of an imported module
                reexported_mod = self._modules.get(export_item)
                if reexported_mod is None or reexported_mod not in imported_refs:
                    raise NestAPIException(
                        f"Module '{module_ref.name}' cannot export module '{export_item.__name__}' "
                        "because it is not in its imports."
                    )
                for token, binding in reexported_mod.exports.items():
                    module_ref.exports[token] = binding
            elif export_item in module_ref.visible_providers:
                module_ref.exports[export_item] = module_ref.visible_providers[export_item]
            else:
                raise ProviderNotFoundException(export_item, module_ref.name)

        # 4. Run optional `configure(consumer)` hook for class-based middlewares
        configure_fn = getattr(module_ref.instance, "configure", None)
        if callable(configure_fn):
            configure_fn(module_ref.middleware_consumer)

        self._modules[module_cls] = module_ref
        self._load_order.append(module_ref)
        return module_ref
