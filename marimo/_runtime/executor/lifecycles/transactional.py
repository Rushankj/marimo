# Copyright 2026 Marimo. All rights reserved.
from __future__ import annotations

import inspect
from copy import copy, deepcopy
from typing import TYPE_CHECKING, Any

from marimo._runtime.primitives import from_unclonable_module, is_unclonable_type

if TYPE_CHECKING:
    from marimo._ast.cell import CellImpl
    from marimo._runtime.runner.result import RunResult
    from marimo._types.globals import MutableGlobals
    from marimo._types.ids import CellId_t


def _clone_value(value: Any) -> Any:
    # Keep references to modules, functions, classes, and unclonable modules/types as-is
    if (
        inspect.ismodule(value)
        or inspect.isfunction(value)
        or inspect.isclass(value)
        or from_unclonable_module(value)
        or is_unclonable_type(value)
    ):
        return value

    # Try to deepcopy. If that fails, fallback to shallow copy.
    # If shallow copy also fails, fallback to keeping the original reference.
    try:
        return deepcopy(value)
    except Exception:
        try:
            return copy(value)
        except Exception:
            return value


class TransactionLifecycle:
    """Snapshot the variables referenced or defined by a cell before execution

    and restore them if the cell execution raises an exception or is cancelled.
    """

    name = "transactional"

    def __init__(self, global_enabled: bool = False) -> None:
        self.global_enabled = global_enabled
        self._snapshots: dict[CellId_t, dict[str, Any]] = {}
        self._undefined: dict[CellId_t, set[str]] = {}

    def setup(self, cell: CellImpl, glbls: MutableGlobals) -> None:
        cell_val = getattr(cell.config, "transactional", None)
        enabled = cell_val if cell_val is not None else self.global_enabled
        if not enabled:
            return

        snapshot = {}
        undefined = set()
        # Track both refs and defs, as the cell can mutate existing variables (refs)
        # or create/overwrite variables (defs)
        for ref in cell.refs | cell.defs:
            if ref in glbls:
                snapshot[ref] = _clone_value(glbls[ref])
            else:
                undefined.add(ref)
        self._snapshots[cell.cell_id] = snapshot
        self._undefined[cell.cell_id] = undefined

    def teardown(
        self,
        cell: CellImpl,
        glbls: MutableGlobals,
        run_result: RunResult,
    ) -> None:
        snapshot = self._snapshots.pop(cell.cell_id, None)
        undefined = self._undefined.pop(cell.cell_id, None)

        # If an unhandled exception occurred or execution was cancelled, rollback!
        if run_result.exception is not None:
            if snapshot is not None:
                for key, val in snapshot.items():
                    glbls[key] = val
            if undefined is not None:
                for key in undefined:
                    if key in glbls:
                        del glbls[key]
