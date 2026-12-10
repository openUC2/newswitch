"""Private per-account YAML storage. Launch separately from the microscope backend."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt

from newswitch.profile_tokens import profile_claims
from newswitch.profile_upload import RenameProfile, uploaded_yaml
from newswitch.profiles import validate_yaml


def create_service(issuer: str, keys: jwt.PyJWKClient, database: Path) -> FastAPI:
    """Create the account service with an explicit trusted realm and durable database."""
    app = FastAPI(title="openUC2 microscope profiles")
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS profiles (
            issuer TEXT NOT NULL, subject TEXT NOT NULL, id TEXT NOT NULL,
            name TEXT NOT NULL, yaml BLOB NOT NULL, PRIMARY KEY (issuer, subject, id))""")

    def owner(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer())) -> str:
        try:
            key = keys.get_signing_key_from_jwt(auth.credentials)
            return profile_claims(auth.credentials, key, issuer)["sub"]
        except jwt.PyJWKClientConnectionError as exc:
            raise HTTPException(503, "Identity provider unavailable") from exc
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise HTTPException(401, "Invalid profile access token") from exc

    @app.get("/health")
    def health() -> dict:
        """Local liveness endpoint."""
        return {"status": "ok"}

    @app.get("/profiles")
    def list_profiles(subject: str = Depends(owner)) -> list[dict]:
        """List only the caller's profile metadata."""
        with closing(sqlite3.connect(database)) as db:
            rows = db.execute(
                "SELECT id,name FROM profiles WHERE issuer=? AND subject=? ORDER BY name COLLATE NOCASE,id",
                (issuer, subject),
            )
            return [{"id": profile, "name": name} for profile, name in rows]

    @app.post("/profiles", status_code=201)
    def upload(
        subject: str = Depends(owner), file: tuple[str, bytes] = Depends(uploaded_yaml)
    ) -> dict:
        """Store an immutable original after device-schema validation."""
        name, raw = file
        try:
            validate_yaml(raw)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        profile = str(uuid4())
        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                "INSERT INTO profiles VALUES (?,?,?,?,?)", (issuer, subject, profile, name, raw)
            )
        return {"id": profile, "name": name}

    @app.get("/profiles/{profile}")
    def download(profile: UUID, subject: str = Depends(owner)) -> dict:
        """Return the owner's original YAML and current display name together."""
        with closing(sqlite3.connect(database)) as db:
            row = db.execute(
                "SELECT name,yaml FROM profiles WHERE issuer=? AND subject=? AND id=?",
                (issuer, subject, str(profile)),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "Profile not found")
        return {"name": row[0], "yaml": row[1].decode("utf-8")}

    @app.patch("/profiles/{profile}", status_code=204)
    def rename(profile: UUID, body: RenameProfile, subject: str = Depends(owner)) -> None:
        """Rename an owned profile without changing its ID or bytes."""
        with closing(sqlite3.connect(database)) as db, db:
            if not db.execute(
                "UPDATE profiles SET name=? WHERE issuer=? AND subject=? AND id=?",
                (body.name, issuer, subject, str(profile)),
            ).rowcount:
                raise HTTPException(404, "Profile not found")

    @app.delete("/profiles/{profile}", status_code=204)
    def remove(profile: UUID, subject: str = Depends(owner)) -> None:
        """Delete only the account's stored copy."""
        with closing(sqlite3.connect(database)) as db, db:
            if not db.execute(
                "DELETE FROM profiles WHERE issuer=? AND subject=? AND id=?",
                (issuer, subject, str(profile)),
            ).rowcount:
                raise HTTPException(404, "Profile not found")

    return app


def from_env() -> FastAPI:
    """Uvicorn factory. A container may reach the trusted realm via internal DNS."""
    issuer = os.environ["PROFILE_OIDC_ISSUER"].rstrip("/")
    url = os.getenv("PROFILE_JWKS_URL") or f"{issuer}/protocol/openid-connect/certs"
    return create_service(
        issuer,
        jwt.PyJWKClient(url, timeout=5),
        Path(os.getenv("PROFILE_DATABASE", "data/account-profiles.db")),
    )
