"""The store: database, owner dashboard, live storefront, gates and tester."""

from __future__ import annotations

import importlib

__version__ = "3.0.0"

_EXPORTS = {
    "AppError": (".errors", "AppError"),
    "ApiClient": (".client", "ApiClient"),
    "Store": (".db", "Store"),
    "VastraServer": (".server", "VastraServer"),
    "build_storefront": (".storefront", "build_storefront"),
    "build_dashboard": (".dashboard", "build_dashboard"),
    "audit_ui": (".ui_audit", "audit_ui"),
    "evaluate_ui_gate": (".ui_audit", "evaluate_ui_gate"),
    "audit_admin": (".admin_audit", "audit_admin"),
    "evaluate_admin_gate": (".admin_audit", "evaluate_admin_gate"),
    "audit_dashboard_files": (".admin_audit", "audit_dashboard_files"),
    "run_live_suite": (".live_tests", "run_live_suite"),
    "build_test_report": (".live_tests", "build_test_report"),
    "build_certificate": (".gates", "build_certificate"),
    "history_entry": (".gates", "history_entry"),
    "evaluate_gate": (".gates", "evaluate_gate"),
}

__all__ = ["__version__", *sorted(_EXPORTS)]


def __getattr__(name: str):
    if name in _EXPORTS:
        module_name, attr = _EXPORTS[name]
        value = getattr(importlib.import_module(module_name, __name__), attr)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
