"""Release gates and certificates for the two the store goals.

Goal 1 (storefront): Verifier-UI owns the Storefront Gate.
Goal 2 (owner console): Verifier-Admin owns the Owner Console Gate.
Each gate starts at v1 and is expanded to v2 only after the Tester's live run
finds gaps. Certificates are issued by the owning Verifier alone, never by a
Coder, and always record the full gate history.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class MustHave:
    id: str
    title: str
    checks: tuple[str, ...]
    severity: str = "major"


@dataclass
class GateResult:
    gate_key: str
    version: int
    name: str
    checks_total: int
    checks_passed: int
    failed_checks: list[str]
    must_haves: list[dict]
    must_haves_total: int
    must_haves_passed: int
    blocked: list[dict]

    @property
    def ok(self) -> bool:
        return not self.failed_checks and not self.blocked

    def as_dict(self) -> dict:
        return {
            "gate": self.name,
            "gate_key": self.gate_key,
            "version": self.version,
            "ok": self.ok,
            "checks_passed": self.checks_passed,
            "checks_total": self.checks_total,
            "failed_checks": self.failed_checks,
            "must_haves_passed": self.must_haves_passed,
            "must_haves_total": self.must_haves_total,
            "blocked": [
                {"id": row["id"], "title": row["title"], "severity": row["severity"], "failed_checks": row["failed_checks"]}
                for row in self.blocked
            ],
            "must_haves": self.must_haves,
        }

    def line(self) -> str:
        blocked_ids = ", ".join(row["id"] for row in self.blocked) or "none"
        verdict = "PASS" if self.ok else "BLOCKED"
        return (
            f"{self.name}: {verdict} — {self.checks_passed}/{self.checks_total} checks, "
            f"{self.must_haves_passed}/{self.must_haves_total} must-haves; blocked: {blocked_ids}"
        )


GATE_NAMES = {
    ("ui", 1): "VASTRA Storefront Gate v1",
    ("ui", 2): "VASTRA Storefront Gate v2",
    ("admin", 1): "VASTRA Owner Console Gate v1",
    ("admin", 2): "VASTRA Owner Console Gate v2",
}

CERT_META = {
    "ui": {
        "certificate": "vastra-ui-release-certificate",
        "release_id": "vastra-ui-1.0",
        "subject": "VASTRA storefront with live stock and retry-safe checkout",
        "signed_off_by": "verifier-ui (storefront gatekeeper)",
        "authority": (
            "Verifier-UI owns the storefront gate: the UI coder cannot self-approve, the storefront "
            "stays blocked until every must-have in the active gate is green, and gate expansions "
            "driven by the Tester's live findings are owned and signed off by Verifier-UI."
        ),
    },
    "admin": {
        "certificate": "vastra-admin-release-certificate",
        "release_id": "vastra-admin-1.0",
        "subject": "VASTRA owner console backend: stock, invoices, sales overview and dashboard",
        "signed_off_by": "verifier-admin (owner console gatekeeper)",
        "authority": (
            "Verifier-Admin owns the owner console gate: the admin coder cannot self-approve, the "
            "backend and dashboard stay blocked until every must-have in the active gate is green, "
            "and gate expansions driven by the Tester's live findings are owned and signed off by Verifier-Admin."
        ),
    },
}


def gate_check_names(must_haves: tuple[MustHave, ...]) -> list[str]:
    names: list[str] = []
    for must_have in must_haves:
        for name in must_have.checks:
            if name not in names:
                names.append(name)
    return names


def evaluate_gate(must_haves: tuple[MustHave, ...], results: dict, *, gate_key: str, version: int) -> GateResult:
    name = GATE_NAMES[(gate_key, version)]
    names = gate_check_names(must_haves)
    missing = [check for check in names if check not in results]
    if missing:
        raise ValueError(f"gate {name} is missing check results: {missing}")
    rows: list[dict] = []
    blocked: list[dict] = []
    for must_have in must_haves:
        failed = [check for check in must_have.checks if not results[check].ok]
        row = {
            "id": must_have.id,
            "title": must_have.title,
            "severity": must_have.severity,
            "checks": list(must_have.checks),
            "ok": not failed,
            "failed_checks": failed,
        }
        rows.append(row)
        if failed:
            blocked.append(row)
    failed_checks = [check for check in names if not results[check].ok]
    return GateResult(
        gate_key=gate_key,
        version=version,
        name=name,
        checks_total=len(names),
        checks_passed=len(names) - len(failed_checks),
        failed_checks=failed_checks,
        must_haves=rows,
        must_haves_total=len(must_haves),
        must_haves_passed=len(must_haves) - len(blocked),
        blocked=blocked,
    )


def history_entry(result: GateResult, release_candidate: str, note: str = "", recorded_at: str | None = None) -> dict:
    return {
        "gate": result.name,
        "gate_key": result.gate_key,
        "version": result.version,
        "release_candidate": release_candidate,
        "verdict": "PASS" if result.ok else "BLOCKED",
        "checks_passed": result.checks_passed,
        "checks_total": result.checks_total,
        "must_haves_passed": result.must_haves_passed,
        "must_haves_total": result.must_haves_total,
        "failed_checks": list(result.failed_checks),
        "blocked_must_haves": [row["id"] for row in result.blocked],
        "note": note,
        "recorded_at": recorded_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def build_certificate(gate_key: str, result: GateResult, history: list[dict], *, release_id: str | None = None,
                      issued_at: str | None = None, extra: dict | None = None) -> dict:
    if not result.ok:
        raise ValueError("cannot issue a release certificate while the gate is red")
    meta = CERT_META[gate_key]
    payload = {
        "certificate": meta["certificate"],
        "release_id": release_id or meta["release_id"],
        "subject": meta["subject"],
        "verdict": "approved",
        "released": True,
        "gate": {
            "name": result.name,
            "gate_key": result.gate_key,
            "version": result.version,
            "checks_passed": result.checks_passed,
            "checks_total": result.checks_total,
            "must_haves_passed": result.must_haves_passed,
            "must_haves_total": result.must_haves_total,
        },
        "checks": {"passed": result.checks_passed, "total": result.checks_total, "failed": result.failed_checks},
        "must_haves": result.must_haves,
        "gate_history": history,
        "signed_off_by": meta["signed_off_by"],
        "issued_at": issued_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "authority": meta["authority"],
    }
    if extra:
        payload.update(extra)
    return payload
