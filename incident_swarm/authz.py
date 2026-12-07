"""Caller identity and approver role (R8.1).

The role is decided here, outside the model. The model never sees or sets an identity.
`AllowlistAuthenticator` trusts the actor id it is given, so it is for local runs and
tests only. A deployed runtime must supply an authenticator that reads verified claims
(see docs/decisions.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

APPROVER_ROLE = "approver"


@dataclass(frozen=True)
class Identity:
    actor_id: str
    roles: frozenset[str] = frozenset()


class Authenticator(Protocol):
    def authenticate(self, actor_id: str, context: Any = None) -> Identity: ...


class AllowlistAuthenticator:
    def __init__(self, approvers: frozenset[str] | set[str]) -> None:
        self._approvers = frozenset(approvers)

    def authenticate(self, actor_id: str, context: Any = None) -> Identity:
        roles = frozenset({APPROVER_ROLE}) if actor_id in self._approvers else frozenset()
        return Identity(actor_id=actor_id, roles=roles)


def is_approver(identity: Identity) -> bool:
    return APPROVER_ROLE in identity.roles
