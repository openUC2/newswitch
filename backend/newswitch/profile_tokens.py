"""Access tokens accepted by the openUC2 profile service."""

import jwt

AUDIENCE = "openuc2-profiles"


def profile_claims(token: str, key: jwt.PyJWK, issuer: str) -> dict:
    """Verify a Keycloak bearer access token issued specifically for this service."""
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256"],
        issuer=issuer,
        audience=AUDIENCE,
        options={"require": ["iss", "aud", "sub", "exp", "iat", "typ"]},
    )
    if claims["typ"] != "Bearer" or not claims["sub"]:
        raise jwt.InvalidTokenError("Expected a user access token")
    return claims
