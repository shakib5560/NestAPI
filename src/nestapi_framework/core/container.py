from __future__ import annotations

import asyncio
import inspect
from typing import Any, TypeVar, cast, overload

from nestapi_framework.common.enums import Scope
from nestapi_framework.common.exceptions import (
    CircularDependencyException,
    NestAPIException,
    ProviderNotFoundException,
    ScopeViolationException,
)
from nestapi_framework.common.interfaces import (
    ClassProvider,
    ExistingProvider,
    FactoryProvider,
    ValueProvider,
)
from nestapi_framework.concurrency.context import RequestContext
from nestapi_framework.core.compiler import CompiledInjectionPlan, ParamKind
from nestapi_framework.core.module_loader import ModuleRef, ProviderBinding

T = TypeVar("T")


def _resolve_active_request_cache(
    explicit_cache: dict[Any, Any] | None,
) -> dict[Any, Any] | None:
    if explicit_cache is not None:
        return explicit_cache
    return RequestContext.get_request_cache()


class DIContainer:
    """AOT-compiled, type-hint-driven Inversion of Control (IoC) Dependency Injection Container."""

    def __init__(self) -> None:
        self._singletons: dict[ProviderBinding, Any] = {}
        self._singleton_components: dict[tuple[type[Any], int], Any] = {}

    @overload
    def resolve(
        self,
        token: type[T],
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> T: ...

    @overload
    def resolve(
        self,
        token: Any,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> Any: ...

    def resolve(
        self,
        token: Any,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> Any:
        """Synchronously resolve a provider token within `module_ref`."""
        binding = module_ref.visible_providers.get(token)
        if binding is None:
            raise ProviderNotFoundException(token, module_ref.name)
        active_cache = _resolve_active_request_cache(request_cache)
        return self._resolve_binding_sync(
            binding,
            request_cache=active_cache,
            resolving_stack=resolving_stack,
        )

    async def aresolve(
        self,
        token: Any,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> Any:
        """Asynchronously resolve a provider token (supporting `async def` `FactoryProvider`s)."""
        binding = module_ref.visible_providers.get(token)
        if binding is None:
            raise ProviderNotFoundException(token, module_ref.name)
        active_cache = _resolve_active_request_cache(request_cache)
        if not binding.is_async:
            return self._resolve_binding_sync(
                binding,
                request_cache=active_cache,
                resolving_stack=resolving_stack,
            )
        return await self._resolve_binding_async(
            binding,
            request_cache=active_cache,
            resolving_stack=resolving_stack,
        )

    def resolve_all(
        self,
        token: Any,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
    ) -> list[Any]:
        """Resolve all `multi=True` bindings registered under `token`."""
        bindings = module_ref.visible_multi_providers.get(token, [])
        active_cache = _resolve_active_request_cache(request_cache)
        return [self._resolve_binding_sync(b, request_cache=active_cache) for b in bindings]

    async def aresolve_all(
        self,
        token: Any,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
    ) -> list[Any]:
        """Asynchronously resolve all `multi=True` bindings registered under `token`."""
        bindings = module_ref.visible_multi_providers.get(token, [])
        active_cache = _resolve_active_request_cache(request_cache)
        results: list[Any] = []
        for b in bindings:
            if b.is_async:
                results.append(await self._resolve_binding_async(b, request_cache=active_cache))
            else:
                results.append(self._resolve_binding_sync(b, request_cache=active_cache))
        return results

    def get_or_create_singleton_component(
        self,
        cls: type[T],
        module_ref: ModuleRef,
    ) -> T:
        """Return a cached singleton Controller/Guard/Interceptor/Pipe/Filter instance in `O(1)`."""
        key = (cls, id(module_ref))
        cached = self._singleton_components.get(key)
        if cached is not None:
            return cast(T, cached)
        instance = self.instantiate_class(cls, module_ref)
        self._singleton_components[key] = instance
        return instance

    async def aget_or_create_singleton_component(
        self,
        cls: type[T],
        module_ref: ModuleRef,
    ) -> T:
        """Async variant of `get_or_create_singleton_component` for async factory dependencies."""
        key = (cls, id(module_ref))
        cached = self._singleton_components.get(key)
        if cached is not None:
            return cast(T, cached)
        instance = await self.ainstantiate_class(cls, module_ref)
        self._singleton_components[key] = instance
        return instance

    def instantiate_class(
        self,
        cls: type[T],
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> T:
        """Instantiate an arbitrary class via its AOT `CompiledInjectionPlan`."""
        if cls in resolving_stack:
            cycle_start = resolving_stack.index(cls)
            cycle = [getattr(t, "__name__", repr(t)) for t in [*resolving_stack[cycle_start:], cls]]
            raise CircularDependencyException(cycle, kind="provider dependency")

        active_cache = _resolve_active_request_cache(request_cache)
        plan = module_ref.get_or_compile_plan(cls)
        next_stack = (*resolving_stack, cls)
        return cast(
            T,
            self._execute_plan_sync(
                plan,
                request_cache=active_cache,
                resolving_stack=next_stack,
            ),
        )

    async def ainstantiate_class(
        self,
        cls: type[T],
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> T:
        """Asynchronously instantiate a class when one or more dependencies use async factories."""
        if cls in resolving_stack:
            cycle_start = resolving_stack.index(cls)
            cycle = [getattr(t, "__name__", repr(t)) for t in [*resolving_stack[cycle_start:], cls]]
            raise CircularDependencyException(cycle, kind="provider dependency")

        active_cache = _resolve_active_request_cache(request_cache)
        plan = module_ref.get_or_compile_plan(cls)
        next_stack = (*resolving_stack, cls)
        if not plan.is_async:
            return cast(
                T,
                self._execute_plan_sync(
                    plan,
                    request_cache=active_cache,
                    resolving_stack=next_stack,
                ),
            )
        return cast(
            T,
            await self._execute_plan_async(
                plan,
                request_cache=active_cache,
                resolving_stack=next_stack,
            ),
        )

    async def prewarm_singletons(self, modules: list[ModuleRef]) -> list[Any]:
        """Resolve all `effective_scope == SINGLETON` bindings across `modules` at startup,
        awaiting async `FactoryProvider`s safely and returning lifecycle-eligible instances.
        """
        lifecycle_instances: list[Any] = []
        seen_ids: set[int] = set()

        for mod_ref in modules:
            if mod_ref.instance is not None and id(mod_ref.instance) not in seen_ids:
                seen_ids.add(id(mod_ref.instance))
                lifecycle_instances.append(mod_ref.instance)

            all_own: list[ProviderBinding] = list(mod_ref.own_providers.values())
            for multi_list in mod_ref.own_multi_providers.values():
                all_own.extend(multi_list)

            # Resolve async singletons concurrently if independent, else in order
            pending_async: list[ProviderBinding] = []
            for binding in all_own:
                if binding.effective_scope != Scope.SINGLETON:
                    continue
                if binding.is_async:
                    pending_async.append(binding)
                else:
                    inst = self._resolve_binding_sync(binding, request_cache=None)
                    if id(inst) not in seen_ids:
                        seen_ids.add(id(inst))
                        lifecycle_instances.append(inst)

            if pending_async:
                resolved_async = await asyncio.gather(
                    *(self._resolve_binding_async(b, request_cache=None) for b in pending_async)
                )
                for inst in resolved_async:
                    if id(inst) not in seen_ids:
                        seen_ids.add(id(inst))
                        lifecycle_instances.append(inst)

            # Pre-instantiate singleton-safe controllers at startup for O(1) zero-alloc requests
            for ctrl_cls in mod_ref.metadata.controllers:
                plan = mod_ref.get_or_compile_plan(ctrl_cls)
                if plan.is_singleton_safe and plan.missing_error is None:
                    if plan.is_async:
                        ctrl_inst = await self.aget_or_create_singleton_component(ctrl_cls, mod_ref)
                    else:
                        ctrl_inst = self.get_or_create_singleton_component(ctrl_cls, mod_ref)
                    if id(ctrl_inst) not in seen_ids:
                        seen_ids.add(id(ctrl_inst))
                        lifecycle_instances.append(ctrl_inst)

        return lifecycle_instances

    def _resolve_binding_sync(
        self,
        binding: ProviderBinding,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> Any:
        eff_scope = binding.effective_scope
        if eff_scope == Scope.SINGLETON and binding in self._singletons:
            return self._singletons[binding]

        if eff_scope == Scope.REQUEST:
            if request_cache is None:
                tok_name = getattr(binding.token, "__name__", repr(binding.token))
                raise ScopeViolationException(
                    f"Cannot resolve REQUEST-scoped provider '{tok_name}' outside an active "
                    "RequestContext. How to fix: wrap background/CLI execution in "
                    "`RequestContext.init()` or resolve inside an HTTP/WebSocket request."
                )
            if binding in request_cache:
                return request_cache[binding]

        if binding.token in resolving_stack:
            cycle_start = resolving_stack.index(binding.token)
            cycle = [
                getattr(t, "__name__", repr(t))
                for t in [*resolving_stack[cycle_start:], binding.token]
            ]
            raise CircularDependencyException(cycle, kind="provider dependency")

        next_stack = (*resolving_stack, binding.token)
        provider = binding.provider

        if isinstance(provider, ValueProvider):
            instance = provider.use_value
        elif isinstance(provider, ExistingProvider):
            target = binding.owner_module.visible_providers.get(provider.use_existing)
            if target is None:
                raise ProviderNotFoundException(provider.use_existing, binding.owner_module.name)
            instance = self._resolve_binding_sync(
                target,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
        elif isinstance(provider, FactoryProvider):
            deps = self._resolve_factory_deps_sync(
                provider,
                binding.owner_module,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
            instance = provider.use_factory(*deps)
            if inspect.isawaitable(instance):
                raise NestAPIException(
                    f"Async FactoryProvider for '{binding.token}' has not been awaited yet. "
                    "Use `await container.aresolve(...)` or initialize inside FastAPI lifespan."
                )
        elif isinstance(provider, ClassProvider):
            plan = binding.compiled_plan or binding.owner_module.get_or_compile_plan(
                provider.use_class
            )
            instance = self._execute_plan_sync(
                plan,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
        else:
            raise ProviderNotFoundException(binding.token, binding.owner_module.name)

        if eff_scope == Scope.SINGLETON:
            self._singletons[binding] = instance
        elif eff_scope == Scope.REQUEST and request_cache is not None:
            request_cache[binding] = instance

        return instance

    async def _resolve_binding_async(
        self,
        binding: ProviderBinding,
        *,
        request_cache: dict[Any, Any] | None = None,
        resolving_stack: tuple[Any, ...] = (),
    ) -> Any:
        eff_scope = binding.effective_scope
        if eff_scope == Scope.SINGLETON and binding in self._singletons:
            return self._singletons[binding]

        if eff_scope == Scope.REQUEST:
            if request_cache is None:
                tok_name = getattr(binding.token, "__name__", repr(binding.token))
                raise ScopeViolationException(
                    f"Cannot resolve REQUEST-scoped provider '{tok_name}' outside an active "
                    "RequestContext."
                )
            if binding in request_cache:
                return request_cache[binding]

        if binding.token in resolving_stack:
            cycle_start = resolving_stack.index(binding.token)
            cycle = [
                getattr(t, "__name__", repr(t))
                for t in [*resolving_stack[cycle_start:], binding.token]
            ]
            raise CircularDependencyException(cycle, kind="provider dependency")

        next_stack = (*resolving_stack, binding.token)
        provider = binding.provider

        if isinstance(provider, ValueProvider):
            instance = provider.use_value
        elif isinstance(provider, ExistingProvider):
            target = binding.owner_module.visible_providers.get(provider.use_existing)
            if target is None:
                raise ProviderNotFoundException(provider.use_existing, binding.owner_module.name)
            instance = await self._resolve_binding_async(
                target,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
        elif isinstance(provider, FactoryProvider):
            deps = await self._resolve_factory_deps_async(
                provider,
                binding.owner_module,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
            raw = provider.use_factory(*deps)
            instance = await raw if inspect.isawaitable(raw) else raw
        elif isinstance(provider, ClassProvider):
            plan = binding.compiled_plan or binding.owner_module.get_or_compile_plan(
                provider.use_class
            )
            instance = await self._execute_plan_async(
                plan,
                request_cache=request_cache,
                resolving_stack=next_stack,
            )
        else:
            raise ProviderNotFoundException(binding.token, binding.owner_module.name)

        if eff_scope == Scope.SINGLETON:
            self._singletons[binding] = instance
        elif eff_scope == Scope.REQUEST and request_cache is not None:
            request_cache[binding] = instance

        return instance

    def _resolve_factory_deps_sync(
        self,
        provider: FactoryProvider,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None,
        resolving_stack: tuple[Any, ...],
    ) -> list[Any]:
        deps: list[Any] = []
        for dep_token in provider.inject:
            if isinstance(dep_token, object) and dep_token in module_ref.visible_providers:
                deps.append(
                    self._resolve_binding_sync(
                        module_ref.visible_providers[dep_token],
                        request_cache=request_cache,
                        resolving_stack=resolving_stack,
                    )
                )
            elif dep_token in module_ref.visible_multi_providers:
                deps.append(
                    [
                        self._resolve_binding_sync(
                            mb,
                            request_cache=request_cache,
                            resolving_stack=resolving_stack,
                        )
                        for mb in module_ref.visible_multi_providers[dep_token]
                    ]
                )
            else:
                raise ProviderNotFoundException(dep_token, module_ref.name)
        return deps

    async def _resolve_factory_deps_async(
        self,
        provider: FactoryProvider,
        module_ref: ModuleRef,
        *,
        request_cache: dict[Any, Any] | None,
        resolving_stack: tuple[Any, ...],
    ) -> list[Any]:
        deps: list[Any] = []
        for dep_token in provider.inject:
            if dep_token in module_ref.visible_providers:
                b = module_ref.visible_providers[dep_token]
                if b.is_async:
                    deps.append(
                        await self._resolve_binding_async(
                            b,
                            request_cache=request_cache,
                            resolving_stack=resolving_stack,
                        )
                    )
                else:
                    deps.append(
                        self._resolve_binding_sync(
                            b,
                            request_cache=request_cache,
                            resolving_stack=resolving_stack,
                        )
                    )
            elif dep_token in module_ref.visible_multi_providers:
                items = []
                for mb in module_ref.visible_multi_providers[dep_token]:
                    if mb.is_async:
                        items.append(
                            await self._resolve_binding_async(
                                mb,
                                request_cache=request_cache,
                                resolving_stack=resolving_stack,
                            )
                        )
                    else:
                        items.append(
                            self._resolve_binding_sync(
                                mb,
                                request_cache=request_cache,
                                resolving_stack=resolving_stack,
                            )
                        )
                deps.append(items)
            else:
                raise ProviderNotFoundException(dep_token, module_ref.name)
        return deps

    def _execute_plan_sync(
        self,
        plan: CompiledInjectionPlan,
        *,
        request_cache: dict[Any, Any] | None,
        resolving_stack: tuple[Any, ...],
    ) -> Any:
        if plan.is_trivial:
            return plan.cls()

        kwargs: dict[str, Any] = {}
        for p in plan.params:
            if p.kind == ParamKind.BINDING:
                assert p.binding is not None
                kwargs[p.name] = self._resolve_binding_sync(
                    p.binding,
                    request_cache=request_cache,
                    resolving_stack=resolving_stack,
                )
            elif p.kind == ParamKind.MULTI_TOKEN:
                kwargs[p.name] = [
                    self._resolve_binding_sync(
                        mb,
                        request_cache=request_cache,
                        resolving_stack=resolving_stack,
                    )
                    for mb in p.multi_bindings
                ]
            elif p.kind == ParamKind.LITERAL_NONE:
                kwargs[p.name] = None
            elif p.kind == ParamKind.SKIP_DEFAULT:
                continue
            elif p.kind == ParamKind.MISSING:
                assert p.missing_error is not None
                raise p.missing_error

        return plan.cls(**kwargs)

    async def _execute_plan_async(
        self,
        plan: CompiledInjectionPlan,
        *,
        request_cache: dict[Any, Any] | None,
        resolving_stack: tuple[Any, ...],
    ) -> Any:
        if plan.is_trivial:
            return plan.cls()

        kwargs: dict[str, Any] = {}
        for p in plan.params:
            if p.kind == ParamKind.BINDING:
                assert p.binding is not None
                if p.binding.is_async:
                    kwargs[p.name] = await self._resolve_binding_async(
                        p.binding,
                        request_cache=request_cache,
                        resolving_stack=resolving_stack,
                    )
                else:
                    kwargs[p.name] = self._resolve_binding_sync(
                        p.binding,
                        request_cache=request_cache,
                        resolving_stack=resolving_stack,
                    )
            elif p.kind == ParamKind.MULTI_TOKEN:
                items: list[Any] = []
                for mb in p.multi_bindings:
                    if mb.is_async:
                        items.append(
                            await self._resolve_binding_async(
                                mb,
                                request_cache=request_cache,
                                resolving_stack=resolving_stack,
                            )
                        )
                    else:
                        items.append(
                            self._resolve_binding_sync(
                                mb,
                                request_cache=request_cache,
                                resolving_stack=resolving_stack,
                            )
                        )
                kwargs[p.name] = items
            elif p.kind == ParamKind.LITERAL_NONE:
                kwargs[p.name] = None
            elif p.kind == ParamKind.SKIP_DEFAULT:
                continue
            elif p.kind == ParamKind.MISSING:
                assert p.missing_error is not None
                raise p.missing_error

        return plan.cls(**kwargs)
