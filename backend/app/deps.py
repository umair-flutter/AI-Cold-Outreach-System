from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, User, Workspace
from .security import decode_access_token

bearer = HTTPBearer(auto_error=False)


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    email = decode_access_token(creds.credentials)
    user = db.query(User).filter(User.email == email).first() if email else None
    if not user:
        raise HTTPException(401, "Invalid or expired token")
    return user


def current_workspace(
    x_workspace_id: int | None = Header(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Workspace:
    ws = db.get(Workspace, x_workspace_id) if x_workspace_id else db.query(Workspace).order_by(Workspace.id).first()
    if not ws:
        raise HTTPException(404, "Workspace not found - create one first")
    return ws


def audit(db: Session, action: str, workspace_id: int | None = None, actor: str = "system",
          entity: str = "", entity_id: str | int = "", **details) -> None:
    db.add(AuditLog(workspace_id=workspace_id, actor=actor, action=action, entity=entity,
                    entity_id=str(entity_id), details=details))
