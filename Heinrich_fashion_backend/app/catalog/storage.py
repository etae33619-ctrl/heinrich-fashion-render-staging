from dataclasses import dataclass
from uuid import uuid4

from fastapi import HTTPException

from app.catalog.access import CatalogPrincipal, require_permission
from app.catalog.models import ProductMedia

@dataclass(frozen=True)
class ScopedObject:
    scope: str
    key: str


def new_upload_object(scope: str, entity_type: str, entity_id: str) -> ScopedObject:
    """Allocate an opaque key under a distinct public or private namespace."""
    if scope not in {"public", "private"}:
        raise ValueError("scope must be public or private")
    if entity_type not in {"product", "variant"}:
        raise ValueError("unsupported catalog entity type")
    safe_id = "".join(c for c in entity_id if c.isalnum() or c in "-_" )
    if not safe_id or safe_id != entity_id:
        raise ValueError("invalid entity id")
    return ScopedObject(scope=scope, key=f"{scope}/catalog/{entity_type}/{safe_id}/{uuid4().hex}")


class MediaStorage:
    """Storage boundary. Production provider/signing behavior is intentionally injected."""

    def public_url(self, key: str) -> str:
        raise NotImplementedError

    def private_url(self, key: str, *, principal_subject: str) -> str:
        raise NotImplementedError


def resolve_media_url(media: ProductMedia, principal: CatalogPrincipal | None, storage: MediaStorage) -> str:
    if media.access_scope == "public":
        return storage.public_url(media.object_key)
    if principal is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    require_permission(principal, "catalog.media.private.read")
    return storage.private_url(media.object_key, principal_subject=principal.subject)

