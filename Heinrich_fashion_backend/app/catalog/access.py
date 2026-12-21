from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True)
class CatalogPrincipal:
    subject: str
    permissions: frozenset[str]
    two_factor_verified: bool = False


def require_permission(principal: CatalogPrincipal, permission: str) -> None:
    """Enforce a permission supplied by a trusted authentication adapter."""
    if "*" not in principal.permissions and permission not in principal.permissions:
        raise HTTPException(status_code=403, detail="Permission denied")
    if permission.startswith("finance.") and not principal.two_factor_verified:
        raise HTTPException(status_code=403, detail="Finance actions require a verified authenticator session")

