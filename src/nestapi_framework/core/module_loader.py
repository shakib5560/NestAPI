from __future__ import annotations

import inspect
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import (
    CircularDependencyException,
    NestAPIException,
    ProviderNotFoundException,
    ScopeViolationException,
)
from nestapi_framework.common.interfaces import (
    ClassProvider,
    DynamicModule,
    ExistingProvider,
    FactoryProvider,
    MiddlewareConsumer,
    Provider,
    ValueProvider,
)
from nestapi_framework.core.compiler import (
    CompiledInjectionPlan,
    compile_injection_plan,
    extract_class_dependency_tokens,
)
from nestapi_framework.decorators.injectable import get_injectable_metadata
from nestapi_framework.decorators.module import (
    Global,
    Module,
    ModuleMetadata,
    get_module_metadata,
    is_global_module,
)


@dataclass(eq=False)
class ProviderBinding:
    """Resolved provider binding owned by a specific module."""

    token: Any
    provider: ClassProvider | ValueProvider | FactoryProvider | ExistingProvider
    scope: Scope
    owner_module: ModuleRef
    multi: bool = False
    slot_id: int = 0
    effective_scope: Scope = Scope.SINGLETON
    is_async: bool = False
    compiled_plan: CompiledInjectionPlan | None = None

    def __post_init__(self) -> None:
        self.effective_scope = self.scope


@dataclass
class ModuleRef:
    """Runtime representation of a loaded NestAPI module."""

    module_cls: type[Any]
    metadata: ModuleMetadata
    instance: Any = None
    own_providers: dict[Any, ProviderBinding] = field(default_factory=dict)
    exports: dict[Any, ProviderBinding] = field(default_factory=dict)
    visible_providers: dict[Any, ProviderBinding] = field(default_factory=dict)
    own_multi_providers: dict[Any, list[ProviderBinding]] = field(default_factory=dict)
    exports_multi: dict[Any, list[ProviderBinding]] = field(default_factory=dict)
    visible_multi_providers: dict[Any, list[ProviderBinding]] = field(default_factory=dict)
    middleware_consumer: MiddlewareConsumer = field(default_factory=MiddlewareConsumer)
    compiled_plans: dict[type[Any], CompiledInjectionPlan] = field(default_factory=dict)

    @property
    def name(self) -> str:
        """Return the human-readable module class name."""
        return self.module_cls.__name__

    def get_or_compile_plan(self, cls: type[Any]) -> CompiledInjectionPlan:
        """Return the cached `CompiledInjectionPlan` for `cls`, compiling once if needed."""
        plan = self.compiled_plans.get(cls)
        if plan is None:
            plan = compile_injection_plan(cls, self)
            self.compiled_plans[cls] = plan
        return plan


def _normalize_provider(
    provider: Provider, owner_module: ModuleRef, slot_id: int
) -> ProviderBinding:
    if isinstance(provider, ValueProvider):
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=Scope.SINGLETON,
            owner_module=owner_module,
            multi=provider.multi,
            slot_id=slot_id,
        )
    if isinstance(provider, FactoryProvider):
        is_async_fn = inspect.iscoroutinefunction(provider.use_factory)
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=provider.scope,
            owner_module=owner_module,
            multi=provider.multi,
            slot_id=slot_id,
            is_async=is_async_fn,
        )
    if isinstance(provider, ExistingProvider):
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=Scope.SINGLETON,
            owner_module=owner_module,
            multi=provider.multi,
            slot_id=slot_id,
        )
    if isinstance(provider, ClassProvider):
        injectable_meta = get_injectable_metadata(provider.use_class)
        scope = provider.scope or (injectable_meta.scope if injectable_meta else Scope.SINGLETON)
        return ProviderBinding(
            token=provider.provide,
            provider=provider,
            scope=scope,
            owner_module=owner_module,
            multi=provider.multi,
            slot_id=slot_id,
        )
    if isinstance(provider, type):
        injectable_meta = get_injectable_metadata(provider)
        scope = injectable_meta.scope if injectable_meta else Scope.SINGLETON
        return ProviderBinding(
            token=provider,
            provider=ClassProvider(provide=provider, use_class=provider, scope=scope),
            scope=scope,
            owner_module=owner_module,
            multi=False,
            slot_id=slot_id,
        )
    raise NestAPIException(f"Invalid provider definition: {provider!r}")


def _append_unique_bindings(
    target: list[ProviderBinding], additions: list[ProviderBinding]
) -> None:
    for item in additions:
        if item not in target:
            target.append(item)


class ModuleLoader:
    """Resolves the `@Module` dependency graph, detects cycles, enforces encapsulation,
    and performs `O(V + E)` reverse-DAG scope coloring & AOT plan compilation.
    """

    def __init__(self, *, strict_scopes: bool = False) -> None:
        self._strict_scopes = strict_scopes
        self._modules: dict[type[Any], ModuleRef] = {}
        self._dynamic_cache: dict[int, type[Any]] = {}
        self._load_order: list[ModuleRef] = []
        self._all_bindings: list[ProviderBinding] = []
        self._next_slot_id: int = 0

    def _materialize_module_cls(self, mod_or_dyn: Any) -> type[Any]:
        if isinstance(mod_or_dyn, DynamicModule):
            dyn_id = id(mod_or_dyn)
            cached = self._dynamic_cache.get(dyn_id)
            if cached is not None:
                return cached
            meta = get_module_metadata(mod_or_dyn)
            assert meta is not None

            @Module(
                imports=meta.imports,
                controllers=meta.controllers,
                providers=meta.providers,
                exports=meta.exports,
                gateways=meta.gateways,
            )
            class _SynthesizedDynamicModule:
                pass

            _SynthesizedDynamicModule.__name__ = f"{mod_or_dyn.module.__name__}Dynamic"
            if is_global_module(mod_or_dyn):
                Global()(_SynthesizedDynamicModule)
            self._dynamic_cache[dyn_id] = _SynthesizedDynamicModule
            return _SynthesizedDynamicModule

        if isinstance(mod_or_dyn, type):
            return mod_or_dyn

        raise NestAPIException(
            f"Invalid module import '{mod_or_dyn!r}'. "
            "Expected a @Module/@App class or DynamicModule."
        )

    def load(self, root_module: Any) -> list[ModuleRef]:
        """Load and AOT-compile the module graph starting from `root_module`."""
        self._modules.clear()
        self._dynamic_cache.clear()
        self._load_order.clear()
        self._all_bindings.clear()
        self._next_slot_id = 0

        root_cls = self._materialize_module_cls(root_module)
        self._visit(root_cls, visiting=[])

        # --- Pass 2: gather and propagate @Global() exports --------------------
        global_exports: dict[Any, ProviderBinding] = {}
        global_multi_exports: dict[Any, list[ProviderBinding]] = {}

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
                        "Only one @Global() module may export a given single-value token."
                    )
                global_exports[token] = binding

            for token, bindings in mod_ref.exports_multi.items():
                bucket = global_multi_exports.setdefault(token, [])
                _append_unique_bindings(bucket, bindings)

        for mod_ref in self._load_order:
            for token, binding in global_exports.items():
                if token not in mod_ref.visible_providers:
                    mod_ref.visible_providers[token] = binding
            for token, bindings in global_multi_exports.items():
                bucket = mod_ref.visible_multi_providers.setdefault(token, [])
                _append_unique_bindings(bucket, bindings)

        # --- Pass 3: O(V + E) Reverse-DAG Scope Coloring & Async Tainting ------
        self._analyze_scopes_and_compile_plans()

        return list(self._load_order)

    def get_module_ref(self, module_cls: Any) -> ModuleRef | None:
        """Return the loaded `ModuleRef` for `module_cls`, if loaded."""
        if isinstance(module_cls, DynamicModule):
            mapped = self._dynamic_cache.get(id(module_cls))
            return self._modules.get(mapped) if mapped is not None else None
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
                f"Class '{module_cls.__name__}' is not decorated with @Module() or @App()."
            )

        visiting.append(module_cls)
        imported_refs: list[ModuleRef] = []
        imported_map: dict[Any, ModuleRef] = {}
        for raw_import in metadata.imports:
            imported_cls = self._materialize_module_cls(raw_import)
            imp_ref = self._visit(imported_cls, visiting)
            imported_refs.append(imp_ref)
            imported_map[raw_import] = imp_ref
            imported_map[imported_cls] = imp_ref
        visiting.pop()

        module_ref = ModuleRef(module_cls=module_cls, metadata=metadata)
        module_ref.instance = module_cls()

        # 1. Collect exported providers from imported modules
        for imp_ref in imported_refs:
            for token, binding in imp_ref.exports.items():
                module_ref.visible_providers[token] = binding
            for token, bindings in imp_ref.exports_multi.items():
                bucket = module_ref.visible_multi_providers.setdefault(token, [])
                _append_unique_bindings(bucket, bindings)

        # 2. Register this module's own providers (taking precedence over imports)
        for raw_provider in metadata.providers:
            slot_id = self._next_slot_id
            self._next_slot_id += 1
            binding = _normalize_provider(raw_provider, module_ref, slot_id)
            self._all_bindings.append(binding)
            if binding.multi:
                own_bucket = module_ref.own_multi_providers.setdefault(binding.token, [])
                own_bucket.append(binding)
                vis_bucket = module_ref.visible_multi_providers.setdefault(binding.token, [])
                vis_bucket.append(binding)
            else:
                module_ref.own_providers[binding.token] = binding
                module_ref.visible_providers[binding.token] = binding

        # Also register any @WebSocketGateway classes declared in metadata.gateways as providers
        for gw_cls in metadata.gateways:
            if gw_cls not in module_ref.own_providers:
                slot_id = self._next_slot_id
                self._next_slot_id += 1
                binding = _normalize_provider(gw_cls, module_ref, slot_id)
                self._all_bindings.append(binding)
                module_ref.own_providers[binding.token] = binding
                module_ref.visible_providers[binding.token] = binding

        # 3. Resolve exports (own, imported, multi-tokens, or re-exported modules)
        for export_item in metadata.exports:
            is_mod_export = isinstance(export_item, DynamicModule) or (
                isinstance(export_item, type) and get_module_metadata(export_item) is not None
            )
            if is_mod_export:
                reexported_mod = imported_map.get(export_item)
                if reexported_mod is None:
                    export_name = getattr(export_item, "__name__", repr(export_item))
                    raise NestAPIException(
                        f"Module '{module_ref.name}' cannot export module '{export_name}' "
                        "because it is not in its imports."
                    )
                for token, binding in reexported_mod.exports.items():
                    module_ref.exports[token] = binding
                for token, bindings in reexported_mod.exports_multi.items():
                    bucket = module_ref.exports_multi.setdefault(token, [])
                    _append_unique_bindings(bucket, bindings)
            else:
                found = False
                if export_item in module_ref.visible_providers:
                    module_ref.exports[export_item] = module_ref.visible_providers[export_item]
                    found = True
                if export_item in module_ref.visible_multi_providers:
                    bucket = module_ref.exports_multi.setdefault(export_item, [])
                    _append_unique_bindings(bucket, module_ref.visible_multi_providers[export_item])
                    found = True
                if not found:
                    raise ProviderNotFoundException(export_item, module_ref.name)

        # 4. Run optional `configure(consumer)` hook for class-based middlewares
        configure_fn = getattr(module_ref.instance, "configure", None)
        if callable(configure_fn):
            configure_fn(module_ref.middleware_consumer)

        self._modules[module_cls] = module_ref
        self._load_order.append(module_ref)
        return module_ref

    def _get_direct_dependencies(self, binding: ProviderBinding) -> list[ProviderBinding]:
        provider = binding.provider
        mod = binding.owner_module
        deps: list[ProviderBinding] = []

        if isinstance(provider, ValueProvider):
            return deps
        if isinstance(provider, ExistingProvider):
            target = mod.visible_providers.get(provider.use_existing)
            if target is not None:
                deps.append(target)
            return deps
        if isinstance(provider, FactoryProvider):
            for tok in provider.inject:
                dep = mod.visible_providers.get(tok)
                if dep is not None:
                    deps.append(dep)
                elif tok in mod.visible_multi_providers:
                    deps.extend(mod.visible_multi_providers[tok])
            return deps
        if isinstance(provider, ClassProvider):
            for tok, is_multi, _ in extract_class_dependency_tokens(provider.use_class, mod):
                if is_multi:
                    deps.extend(mod.visible_multi_providers.get(tok, ()))
                else:
                    dep = mod.visible_providers.get(tok)
                    if dep is not None:
                        deps.append(dep)
        return deps

    def _analyze_scopes_and_compile_plans(self) -> None:
        """Propagate `Scope.REQUEST` and `is_async` upward in `O(V + E)` via reverse BFS,
        then AOT-compile constructor injection plans for all providers and controllers.
        """
        reverse_adj: dict[ProviderBinding, list[ProviderBinding]] = {
            b: [] for b in self._all_bindings
        }

        for binding in self._all_bindings:
            for dep in self._get_direct_dependencies(binding):
                reverse_adj.setdefault(dep, []).append(binding)

        # 1. Reverse BFS for Scope.REQUEST bubbling / strict captive-dependency detection
        req_queue: deque[tuple[ProviderBinding, list[str]]] = deque()
        visited_req: set[ProviderBinding] = set()

        for binding in self._all_bindings:
            if binding.scope == Scope.REQUEST:
                visited_req.add(binding)
                b_name = getattr(binding.token, "__name__", repr(binding.token))
                req_queue.append((binding, [f"{b_name} [REQUEST]"]))

        while req_queue:
            curr, chain = req_queue.popleft()
            for parent in reverse_adj.get(curr, ()):
                if parent in visited_req:
                    continue
                p_name = getattr(parent.token, "__name__", repr(parent.token))
                if parent.scope == Scope.SINGLETON:
                    full_chain = [f"{p_name} [SINGLETON]", *chain]
                    if self._strict_scopes:
                        arrow_path = " -> ".join(full_chain)
                        raise ScopeViolationException(
                            f"Captive dependency detected in module '{parent.owner_module.name}': "
                            f"{arrow_path}. A SINGLETON provider cannot capture a REQUEST-scoped "
                            f"provider. How to fix: mark '{p_name}' with "
                            "@Injectable(scope=Scope.REQUEST) or disable strict_scopes.",
                            chain=full_chain,
                        )
                    parent.effective_scope = Scope.REQUEST
                    visited_req.add(parent)
                    req_queue.append((parent, full_chain))
                elif parent.scope == Scope.TRANSIENT:
                    # Transient inside a request chain also requires request cache downstream
                    visited_req.add(parent)
                    req_queue.append((parent, [f"{p_name} [TRANSIENT]", *chain]))

        # 2. Reverse BFS for `is_async` taint propagation
        async_queue: deque[ProviderBinding] = deque()
        for binding in self._all_bindings:
            if binding.is_async:
                async_queue.append(binding)

        while async_queue:
            curr = async_queue.popleft()
            for parent in reverse_adj.get(curr, ()):
                if not parent.is_async:
                    parent.is_async = True
                    async_queue.append(parent)

        # 3. Pre-compile AOT injection plans for all ClassProviders and Controllers
        for binding in self._all_bindings:
            if isinstance(binding.provider, ClassProvider):
                plan = compile_injection_plan(binding.provider.use_class, binding.owner_module)
                binding.compiled_plan = plan
                binding.owner_module.compiled_plans[binding.provider.use_class] = plan

        for mod_ref in self._load_order:
            for ctrl_cls in mod_ref.metadata.controllers:
                mod_ref.get_or_compile_plan(ctrl_cls)
