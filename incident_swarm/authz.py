"""Caller identity and approver role (R8.1).

The role is decided here, outside the model. The model never sees or sets an identity.
`AllowlistAuthenticator` trusts the actor id it is given, so it is for local runs and
tests only. A deployed runtime must supply an authenticator that reads verified claims
(see docs/decisions.md).
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any, Protocol

APPROVER_ROLE = "approver"


@dataclass(frozen=True)
class Identity:
    actor_id: str
    roles: frozenset[str] = frozenset()


class Authenticator(Protocol):
    def authenticate(self, actor_id: str, context: Any = None, *, proof: str | None = None, scope: str = "") -> Identity: ...


class AllowlistAuthenticator:
    def __init__(self, approvers: frozenset[str] | set[str]) -> None:
        self._approvers = frozenset(approvers)

    def authenticate(self, actor_id: str, context: Any = None, *, proof: str | None = None, scope: str = "") -> Identity:
        roles = frozenset({APPROVER_ROLE}) if actor_id in self._approvers else frozenset()
        return Identity(actor_id=actor_id, roles=roles)


def is_approver(identity: Identity) -> bool:
    return APPROVER_ROLE in identity.roles


def sign_approval(key: str, actor_id: str, scope: str) -> str:
    """Token an approver client sends. It binds the actor to one incident and proposal (`scope`)."""
    message = f"approve:{actor_id}:{scope}".encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


class SignedTokenAuthenticator:
    """Approver role only for callers that hold the shared key (R8.1, decision D3).

    The role is granted when `proof` is a valid HMAC over actor id, incident and proposal.
    The payload alone (a claimed actor id) never grants it, and a token cannot be reused
    for another actor or proposal. Fails closed: a missing or malformed proof means no role.
    """

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("approver key must not be empty")
        self._key = key

    def authenticate(self, actor_id: str, context: Any = None, *, proof: str | None = None, scope: str = "") -> Identity:
        if proof and scope and hmac.compare_digest(proof, sign_approval(self._key, actor_id, scope)):
            return Identity(actor_id=actor_id, roles=frozenset({APPROVER_ROLE}))
        return Identity(actor_id=actor_id)
