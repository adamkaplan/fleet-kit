"""Pure tier and owner rules per decision kind, reusing the fsm4 rule. No I/O."""
from __future__ import annotations

from fleetkit.fsm4.model import OWNER_HUMAN, TIER_COS, TIER_HUMAN, owner_of_kind

from .model import Kind, Owner


def owner_for(kind) -> Owner:
    """Who owns a new decision of this kind."""
    return Owner(owner_of_kind(Kind(kind)))


def tier_of(kind) -> int:
    """The tier that must answer a decision of this kind (the owner's number)."""
    return TIER_HUMAN if owner_for(kind) == OWNER_HUMAN else TIER_COS


def requires_human(kind) -> bool:
    return tier_of(kind) == TIER_HUMAN
