"""Private account storage, instrument authorization and independent saved copies."""

from pathlib import Path
import time

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest

from newswitch.auth import UserStoreAuthenticator
from newswitch.profile_service import create_service
from newswitch.profile_tokens import AUDIENCE
from newswitch.profiles import ProfileStore
from newswitch.routes.http import online_profiles
from newswitch.routes.http.oidc import OIDCConfig
from newswitch.users import Role, UserStore

ISSUER = "https://sso.example.test/realms/openuc2"
YAML = b"# original\nnewswitch_version: v1.0.2\ndevices: {}\n"


class Keys:
    """Supply the public test key without network access."""

    def __init__(self) -> None:
        """Generate a fresh signer for the isolated service."""
        self.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key = jwt.PyJWK(
            jwt.algorithms.RSAAlgorithm.to_jwk(self.signer.public_key(), as_dict=True)
        )

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        """Use the same trusted signing key for both test accounts."""
        return self.key

    def headers(self, sub: str = "alice", **overrides: object) -> dict:
        """Build a signed account access token."""
        now = int(time.time())
        payload = {
            "iss": ISSUER,
            "sub": sub,
            "aud": AUDIENCE,
            "typ": "Bearer",
            "iat": now,
            "exp": now + 60,
            **overrides,
        }
        return {"Authorization": "Bearer " + jwt.encode(payload, self.signer, algorithm="RS256")}


def test_private_profile_lifecycle(tmp_path: Path) -> None:
    """Even a known file ID grants a second signed-in account no access."""
    keys = Keys()
    db = tmp_path / "profiles.db"
    with TestClient(create_service(ISSUER, keys, db)) as service:
        alice, bob = keys.headers(), keys.headers("bob")
        upload = service.post("/profiles?filename=bench.yaml", content=YAML, headers=alice)
        assert upload.status_code == 201
        path = "/profiles/" + upload.json()["id"]
        assert service.get("/profiles", headers=bob).json() == []
        assert service.get(path, headers=bob).status_code == 404
        assert service.patch(path, json={"name": "oops"}, headers=bob).status_code == 404
        assert service.delete(path, headers=bob).status_code == 404
        assert service.patch(path, json={"name": "New bench"}, headers=alice).status_code == 204
        assert (
            service.post("/profiles?filename=bad.yaml", content=b"bad", headers=alice).status_code
            == 422
        )
    with TestClient(create_service(ISSUER, keys, db)) as restarted:
        assert restarted.get(path, headers=alice).json() == {
            "name": "New bench",
            "yaml": YAML.decode(),
        }
        assert restarted.delete(path, headers=alice).status_code == 204


@pytest.mark.parametrize(
    "override",
    [
        {"aud": "newswitch"},
        {"iss": "https://other.invalid"},
        {"exp": 0},
        {"typ": "ID"},
        {"sub": ""},
    ],
)
def test_service_rejects_wrong_grant(tmp_path: Path, override: dict) -> None:
    """An ID token, incorrect issuer or audience, missing subject or expiry yields no files."""
    keys = Keys()
    with TestClient(create_service(ISSUER, keys, tmp_path / "profiles.db")) as service:
        assert service.get("/profiles", headers=keys.headers(**override)).status_code == 401


def test_grant_follows_local_identity_and_session(tmp_path: Path) -> None:
    """A local session cannot attach another user's grant or use one after unlinking."""
    users = UserStore(tmp_path / "auth.db")
    users.create_user("local", "password", Role.OPERATOR)
    users.link_oidc_identity("local", ISSUER, "alice")
    session = users.create_session("local")
    expires = int(time.time()) + 60
    assert not users.save_profile_grant(session, ISSUER, "bob", "wrong", expires)
    assert users.save_profile_grant(session, ISSUER, "alice", "short-lived", expires)
    assert users.profile_grant(session, ISSUER) == ("alice", "short-lived")
    assert users.profile_grant(users.create_session("local"), ISSUER) is None
    users.unlink_oidc_identity("local", ISSUER)
    assert users.profile_grant(session, ISSUER) is None


def test_repeated_download_retains_local_copy(tmp_path: Path) -> None:
    """Repeated download and local rename preserve one independently managed profile."""
    store = ProfileStore(tmp_path)
    local = store.import_online("https://profiles.example", "remote-id", "Original", YAML)
    store.rename(local, "My local name")
    assert local == store.import_online(
        "https://profiles.example", "remote-id", "Renamed online", YAML
    )
    assert store.snapshot()["profiles"] == [{"id": local, "name": "My local name"}]
    store.remove(local)
    assert (
        store.import_online("https://profiles.example", "remote-id", "Imported again", YAML)
        != local
    )


def test_linked_operator_keeps_device_permissions(tmp_path: Path) -> None:
    """A valid personal grant permits cloud access while the device enforces its own role."""
    app = FastAPI()
    users = UserStore(tmp_path / "auth.db")
    app.state.authenticator = UserStoreAuthenticator(users)
    app.state.oidc_config = OIDCConfig(ISSUER, "newswitch", "https://scope.example.test/callback")
    app.state.profile_service_url = "https://profiles.example.test"
    app.include_router(online_profiles.router)
    users.create_user("operator", "password", Role.OPERATOR)
    users.link_oidc_identity("operator", ISSUER, "alice")
    session = users.create_session("operator")
    headers = {"Authorization": f"Bearer {session}"}
    path = "/online-profiles/24820227-c902-4ec5-89a6-27afd6246fec/download"
    with TestClient(app) as instrument:
        assert instrument.post(path).status_code == 401
        assert users.save_profile_grant(session, ISSUER, "alice", "personal", int(time.time()) + 60)
        assert instrument.get("/online-profiles/status", headers=headers).json()["authorized"]
        assert instrument.post(path, headers=headers).status_code == 403
        assert users.save_profile_grant(session, ISSUER, "alice", "expired", int(time.time()) - 1)
        assert not instrument.get("/online-profiles/status", headers=headers).json()["authorized"]
        assert instrument.get("/online-profiles", headers=headers).status_code == 412
        assert users.resolve_session(session).username == "operator"
