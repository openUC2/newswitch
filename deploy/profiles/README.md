# Running the openUC2 profile service

Run one profile service for the team. Each instrument connects to it through
its own Newswitch backend. Keycloak signs users in. The profile service keeps
each user's original YAML files and display names in a separate SQLite database,
keyed by realm issuer and user ID. Two instruments connected to the same realm
and service can therefore see the same user's online library.

## Configure the Keycloak client

On the existing Newswitch OpenID Connect client, keep the exact registered
callback for each microscope and PKCE S256. Assign the built-in **basic** client
scope as a default scope so that access tokens include the stable user ID
(`sub`). In the client's dedicated scope, add an **Audience** protocol mapper.
Set **Included Custom Audience** to `openuc2-profiles`, enable **Add to access
token**, and leave **Add to ID token** off. The mapper definition is in
[keycloak-audience.json](keycloak-audience.json).

Apply this to the running realm as well as its versioned provisioning config.
Keycloak skips an existing realm when starting with `--import-realm`. Sign in
again to obtain a token with the new claims. A microscope with its own local
login can prompt the linked user to reconnect when the short-lived token expires.

## Start the container

From the Newswitch repository on the server, set the public realm URL and start
the service. Replace the example hostnames with your deployment's DNS names.

```sh
export PROFILE_OIDC_ISSUER=https://auth.example.org/realms/openuc2
docker compose -f compose.profiles.yaml up -d --build --wait
curl -fsS http://127.0.0.1:8195/health
```

Configure the server's HTTPS reverse proxy to forward the profile service
hostname to `127.0.0.1:8195`. The Compose file binds only to loopback.
Keep the Compose project name and the named `profiles` volume across upgrades.
Back up the volume while the service is stopped, or use SQLite's online backup
facility for `/data/profiles.db`. Restoring this database preserves account
ownership when the Keycloak realm URL and user IDs are preserved.

For a development Keycloak running on the Docker host at port 8180, use the
issuer from the browser login and give the container a route to its public keys.

```sh
export PROFILE_OIDC_ISSUER=http://localhost:8180/realms/openuc2
export PROFILE_JWKS_URL=http://host.docker.internal:8180/realms/openuc2/protocol/openid-connect/certs
docker compose -f compose.profiles.yaml up -d --build --wait
```

## Connect a microscope

Configure the [Newswitch Keycloak login](../../README.md#optional-keycloak-sign-in).
Set `NEWSWITCH_PROFILE_SERVICE_URL=https://profiles.example.org` in the
microscope backend environment and restart it. For a backend running directly
on the same development computer as the service, use `http://127.0.0.1:8195`.
A containerized or remote microscope needs a reachable HTTPS URL.

Sign in to a linked account, open the online profile list and upload a YAML.
To test offline use, save the profile on a virtual microscope, stop the profile
service and activate the saved copy from the local list. An operator can manage
personal online files. Saving a copy into the device library and changing the
active hardware configuration both require a local administrator.

The browser regression test uses disposable storage, Keycloak and a virtual
instrument. Run it from `frontend/` with Docker available.

```sh
NEWSWITCH_E2E_KEYCLOAK=1 yarn e2e online-profiles.spec.ts
yarn e2e:report
```
