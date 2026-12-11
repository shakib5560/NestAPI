from __future__ import annotations

import inspect
import sys
import types
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING, Any, Union, get_args, get_origin, get_type_hints

from nestapi_framework.common.exceptions import ProviderNotFoundException
from nestapi_framework.common.interfaces import Inject, InjectAll
from nestapi_framework.decorators._localns import get_captured_localns

if TYPE_CHECKING:
    from nestapi_framework.core.module_loader import ModuleRef, ProviderBinding

_PRIMITIVE_TYPES: frozenset[type[Any]] = frozenset(
    {
        str,
        int,
        float,
        bool,
        bytes,
        bytearray,
        dict,
        list,
        set,
        frozenset,
        tuple,
    }
)


class ParamKind(IntEnum):
    """Pre-classified parameter injection strategy."""

    BINDING = 1
    MULTI_TOKEN = 2
    LITERAL_NONE = 3
    SKIP_DEFAULT = 4
    MISSING = 5


@dataclass(frozen=True, slots=True)
class CompiledParam:
    """Single compiled `__init__` parameter resolution instruction."""

    name: str
    kind: ParamKind
    binding: ProviderBinding | None = None
    multi_bindings: tuple[ProviderBinding, ...] = ()
    token: Any = None
    missing_error: ProviderNotFoundException | None = None


@dataclass(frozen=True, slots=True)
class CompiledInjectionPlan:
    """Zero-reflection AOT constructor plan for an injectable class or controller."""

    cls: type[Any]
    is_trivial: bool
    params: tuple[CompiledParam, ...]
    is_async: bool
    is_singleton_safe: bool
    missing_error: ProviderNotFoundException | None = None


def unwrap_optional_type(annotation: Any) -> tuple[Any, bool]:
    """Unwrap `T | None` / `Optional[T]` into `(T, True)`; otherwise `(annotation, False)`."""
    origin = get_origin(annotation)
    if origin is Union or isinstance(annotation, types.UnionType):
        args = get_args(annotation)
        non_none = [arg for arg in args if arg is not type(None)]
        has_none = len(non_none) < len(args)
        if has_none and len(non_none) == 1:
            return non_none[0], True
    return annotation, False


def extract_annotated_injection(annotation: Any) -> tuple[Any, Inject | InjectAll | None]:
    """Extract `(base_type, Inject | InjectAll | None)` from `typing.Annotated[...]`."""
    if get_origin(annotation) is not None:
        args = get_args(annotation)
        # typing.Annotated has origin `Annotated` and metadata in args[1:]
        if getattr(annotation, "__metadata__", None) is not None and args:
            base = args[0]
            for meta in annotation.__metadata__:
                if isinstance(meta, (Inject, InjectAll)):
                    return base, meta
            return base, None
    return annotation, None


def _build_localns(cls: type[Any], module_ref: ModuleRef | None) -> dict[str, Any]:
    localns = get_captured_localns(module_ref.module_cls if module_ref else None, cls)
    if module_ref is not None:
        for tok in module_ref.visible_providers:
            if isinstance(tok, type):
                localns.setdefault(tok.__name__, tok)
    return localns


def get_type_hints_with_extras(
    target: Any, *, localns: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Resolve type hints on a callable once at compile time, preserving `Annotated` extras."""
    raw: dict[str, Any] = dict(getattr(target, "__annotations__", {}))
    try:
        globalns = getattr(sys.modules.get(target.__module__), "__dict__", None)
        resolved = get_type_hints(
            target,
            globalns=globalns,
            localns=localns or None,
            include_extras=True,
        )
        # Respect any post-definition runtime updates made directly to __annotations__
        for key, val in raw.items():
            if not isinstance(val, str):
                resolved[key] = val
        return resolved
    except Exception:
        if localns:
            fallback: dict[str, Any] = {}
            for key, val in raw.items():
                if isinstance(val, str) and val in localns:
                    fallback[key] = localns[val]
                else:
                    fallback[key] = val
            return fallback
        return raw


def extract_class_dependency_tokens(
    cls: type[Any], module_ref: ModuleRef | None = None
) -> list[tuple[Any, bool, bool]]:
    """Inspect `cls.__init__` once and return `(token, is_multi, is_optional)` tuples."""
    init_fn = cls.__init__
    if init_fn is object.__init__:
        return []

    sig = inspect.signature(init_fn)
    hints = get_type_hints_with_extras(init_fn, localns=_build_localns(cls, module_ref))
    deps: list[tuple[Any, bool, bool]] = []

    for param_name, param in sig.parameters.items():
        if param_name == "self":
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue

        raw_ann = hints.get(param_name, param.annotation)
        base_ann, inject_marker = extract_annotated_injection(raw_ann)
        unwrapped_type, is_opt_union = unwrap_optional_type(base_ann)
        has_default = param.default is not inspect.Parameter.empty
        is_optional = has_default or is_opt_union

        if isinstance(inject_marker, InjectAll):
            deps.append((inject_marker.token, True, True))
            continue

        if isinstance(inject_marker, Inject):
            deps.append((inject_marker.token, False, is_optional))
            continue

        if (
            unwrapped_type is inspect.Parameter.empty
            or unwrapped_type is Any
            or isinstance(unwrapped_type, str)
            or unwrapped_type in _PRIMITIVE_TYPES
        ):
            continue

        deps.append((unwrapped_type, False, is_optional))

    return deps


def compile_injection_plan(cls: type[Any], module_ref: ModuleRef) -> CompiledInjectionPlan:
    """Compile a zero-reflection `CompiledInjectionPlan` for `cls` in `module_ref`."""
    from nestapi_framework.common.enums import Scope

    init_fn = cls.__init__
    if init_fn is object.__init__:
        return CompiledInjectionPlan(
            cls=cls,
            is_trivial=True,
            params=(),
            is_async=False,
            is_singleton_safe=True,
        )

    sig = inspect.signature(init_fn)
    hints = get_type_hints_with_extras(init_fn, localns=_build_localns(cls, module_ref))
    compiled_params: list[CompiledParam] = []
    first_missing: ProviderNotFoundException | None = None
    is_async = False
    is_singleton_safe = True

    for param_name, param in sig.parameters.items():
        if param_name == "self":
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue

        raw_ann = hints.get(param_name, param.annotation)
        base_ann, inject_marker = extract_annotated_injection(raw_ann)
        unwrapped_type, is_opt_union = unwrap_optional_type(base_ann)
        has_default = param.default is not inspect.Parameter.empty

        if isinstance(inject_marker, InjectAll):
            multi_list = tuple(module_ref.visible_multi_providers.get(inject_marker.token, ()))
            for mb in multi_list:
                if mb.is_async:
                    is_async = True
                if mb.effective_scope != Scope.SINGLETON:
                    is_singleton_safe = False
            compiled_params.append(
                CompiledParam(
                    name=param_name,
                    kind=ParamKind.MULTI_TOKEN,
                    multi_bindings=multi_list,
                    token=inject_marker.token,
                )
            )
            continue

        if isinstance(inject_marker, Inject):
            tok = inject_marker.token
            binding = module_ref.visible_providers.get(tok)
            if binding is not None:
                if binding.is_async:
                    is_async = True
                if binding.effective_scope != Scope.SINGLETON:
                    is_singleton_safe = False
                compiled_params.append(
                    CompiledParam(
                        name=param_name,
                        kind=ParamKind.BINDING,
                        binding=binding,
                        token=tok,
                    )
                )
            elif has_default:
                compiled_params.append(
                    CompiledParam(name=param_name, kind=ParamKind.SKIP_DEFAULT, token=tok)
                )
            elif is_opt_union:
                compiled_params.append(
                    CompiledParam(name=param_name, kind=ParamKind.LITERAL_NONE, token=tok)
                )
            else:
                err = ProviderNotFoundException(tok, module_ref.name, consumer_name=cls.__name__)
                if first_missing is None:
                    first_missing = err
                compiled_params.append(
                    CompiledParam(
                        name=param_name,
                        kind=ParamKind.MISSING,
                        token=tok,
                        missing_error=err,
                    )
                )
            continue

        # Standard type-annotation token resolution
        if (
            unwrapped_type is inspect.Parameter.empty
            or unwrapped_type is Any
            or isinstance(unwrapped_type, str)
            or unwrapped_type in _PRIMITIVE_TYPES
        ):
            if has_default:
                compiled_params.append(CompiledParam(name=param_name, kind=ParamKind.SKIP_DEFAULT))
            elif is_opt_union:
                compiled_params.append(CompiledParam(name=param_name, kind=ParamKind.LITERAL_NONE))
            else:
                err = ProviderNotFoundException(
                    param_name, module_ref.name, consumer_name=cls.__name__
                )
                if first_missing is None:
                    first_missing = err
                compiled_params.append(
                    CompiledParam(
                        name=param_name,
                        kind=ParamKind.MISSING,
                        token=param_name,
                        missing_error=err,
                    )
                )
            continue

        binding = module_ref.visible_providers.get(unwrapped_type)
        if binding is not None:
            if binding.is_async:
                is_async = True
            if binding.effective_scope != Scope.SINGLETON:
                is_singleton_safe = False
            compiled_params.append(
                CompiledParam(
                    name=param_name,
                    kind=ParamKind.BINDING,
                    binding=binding,
                    token=unwrapped_type,
                )
            )
        elif has_default:
            compiled_params.append(
                CompiledParam(
                    name=param_name,
                    kind=ParamKind.SKIP_DEFAULT,
                    token=unwrapped_type,
                )
            )
        elif is_opt_union:
            compiled_params.append(
                CompiledParam(
                    name=param_name,
                    kind=ParamKind.LITERAL_NONE,
                    token=unwrapped_type,
                )
            )
        else:
            err = ProviderNotFoundException(
                unwrapped_type, module_ref.name, consumer_name=cls.__name__
            )
            if first_missing is None:
                first_missing = err
            compiled_params.append(
                CompiledParam(
                    name=param_name,
                    kind=ParamKind.MISSING,
                    token=unwrapped_type,
                    missing_error=err,
                )
            )

    if first_missing is not None:
        is_singleton_safe = False

    return CompiledInjectionPlan(
        cls=cls,
        is_trivial=False,
        params=tuple(compiled_params),
        is_async=is_async,
        is_singleton_safe=is_singleton_safe,
        missing_error=first_missing,
    )
