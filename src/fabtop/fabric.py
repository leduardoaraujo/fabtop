"""Access to Fabric: Microsoft sign-in, the REST API and the SQL endpoints."""

from __future__ import annotations

import base64
import json
import os
import shutil
import struct
import threading
import time
from pathlib import Path

import requests

FABRIC_API = "https://api.fabric.microsoft.com/v1"
RES_FABRIC = "https://api.fabric.microsoft.com"
RES_SQL = "https://database.windows.net"
APP_NAME = "fabtop"  # tags our own SQL sessions so they are hidden from the lists

SQL_COPT_SS_ACCESS_TOKEN = 1256  # ODBC pre-connect attribute for an Entra access token

HOME = Path(os.environ.get("FABTOP_HOME") or Path.home() / ".fabtop")
LOGIN_FILE = HOME / "login.json"  # the default account of `fabtop login`; the tokens live in the OS cache
LOGINS_DIR = HOME / "logins"  # one file per account signed in, for profiles that name an account


class NotSignedIn(Exception):
    """No saved fabtop login and no usable `az login`."""


def _scope(resource: str) -> str:
    return resource + "/.default"


def _token_cache():
    from azure.identity import TokenCachePersistenceOptions

    # Encrypted by the OS (DPAPI, Keychain, libsecret); plain file only on Linux without a keyring.
    return TokenCachePersistenceOptions(name="fabtop", allow_unencrypted_storage=True)


def _account_from_token(token: str) -> str:
    """The signed-in account, read from the token's claims (display only, signature not checked)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return "?"
    return claims.get("upn") or claims.get("preferred_username") or claims.get("unique_name") or "?"


def _account_file(account: str) -> Path:
    return LOGINS_DIR / (account.strip().lower().replace("/", "_").replace("\\", "_") + ".json")


def login(device_code: bool = False, tenant: str | None = None, account: str | None = None,
          default: bool = True) -> str:
    """Sign in to Microsoft in the browser (or with a device code) and remember the account.

    `account` pre-fills the e-mail on the sign-in page. Every account is saved for profiles;
    with `default`, it also becomes the account used when no profile names one.
    """
    from azure.identity import DeviceCodeCredential, InteractiveBrowserCredential

    kwargs = {"cache_persistence_options": _token_cache()}
    if tenant:
        kwargs["tenant_id"] = tenant
    if account and not device_code:
        kwargs["login_hint"] = account
    cls = DeviceCodeCredential if device_code else InteractiveBrowserCredential
    record = cls(**kwargs).authenticate(scopes=[_scope(RES_FABRIC)])
    LOGINS_DIR.mkdir(parents=True, exist_ok=True)
    _account_file(record.username).write_text(record.serialize(), encoding="utf-8")
    if default or not LOGIN_FILE.exists():
        LOGIN_FILE.write_text(record.serialize(), encoding="utf-8")
    return record.username


def accounts() -> list[str]:
    """E-mails of the accounts saved by `fabtop login`."""
    from azure.identity import AuthenticationRecord

    files = sorted(LOGINS_DIR.glob("*.json")) if LOGINS_DIR.exists() else []
    out: list[str] = []
    for f in [LOGIN_FILE, *files]:
        try:
            user = AuthenticationRecord.deserialize(f.read_text(encoding="utf-8")).username
        except (OSError, ValueError, KeyError):
            continue
        if user.lower() not in (u.lower() for u in out):
            out.append(user)
    return out


def logout(account: str | None = None) -> bool:
    """Forget one saved account, or the default one. Returns False if there was nothing to forget."""
    files = [_account_file(account)] if account else [LOGIN_FILE]
    if not account and LOGIN_FILE.exists():
        files.append(_account_file(_record_user(LOGIN_FILE)))
    found = False
    for f in files:
        if f.exists():
            f.unlink()
            found = True
    return found


def _record_user(path: Path) -> str:
    from azure.identity import AuthenticationRecord

    return AuthenticationRecord.deserialize(path.read_text(encoding="utf-8")).username


def saved_credential(account: str | None = None):
    """The credential of a `fabtop login`, or None. It never prompts: an expired login raises instead."""
    from azure.identity import AuthenticationRecord, InteractiveBrowserCredential

    path = _account_file(account) if account else LOGIN_FILE
    is_default = LOGIN_FILE.exists() and _record_user(LOGIN_FILE).lower() == (account or "").strip().lower()
    if account and not path.exists() and is_default:
        path = LOGIN_FILE  # the default account, signed in before per-account files existed
    if not path.exists():
        return None
    record = AuthenticationRecord.deserialize(path.read_text(encoding="utf-8"))
    return InteractiveBrowserCredential(authentication_record=record, cache_persistence_options=_token_cache(),
                                        disable_automatic_authentication=True)


def sign_in(account: str | None = None, tenant: str | None = None) -> Auth:
    """Use a saved `fabtop login` (the given account, or the default one), else an existing `az login`.

    Raises NotSignedIn if none works. An account named by a profile must have its own `fabtop login`.
    """
    from azure.identity import AzureCliCredential

    candidates = [saved_credential(account)]
    if not account and shutil.which("az"):
        candidates.append(AzureCliCredential(process_timeout=30, **({"tenant_id": tenant} if tenant else {})))
    for credential in candidates:
        if credential is None:
            continue
        auth = Auth(credential)
        try:
            auth.token(RES_FABRIC)
        except Exception:  # noqa: BLE001 - expired login, az not logged in: try the next one
            continue
        return auth
    raise NotSignedIn


class Auth:
    """Caches access tokens per resource and refreshes them before expiry."""

    def __init__(self, credential) -> None:
        self.credential = credential
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[str, float]] = {}

    def token(self, resource: str) -> str:
        with self._lock:
            tok, exp = self._cache.get(resource, ("", 0.0))
            if time.time() < exp - 300:
                return tok
            access = self.credential.get_token(_scope(resource))
            self._cache[resource] = (access.token, float(access.expires_on))
            return access.token

    def user(self) -> str:
        return _account_from_token(self.token(RES_FABRIC))


class RateLimited(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"429, retry in {retry_after:.0f}s")
        self.retry_after = retry_after


class Fabric:
    def __init__(self, auth: Auth) -> None:
        self.auth = auth
        self.http = requests.Session()

    def get(self, path: str, all_pages: bool = True) -> list[dict]:
        url = path if path.startswith("http") else FABRIC_API + path
        out: list[dict] = []
        while url:
            r = self.http.get(url, timeout=30,
                              headers={"Authorization": "Bearer " + self.auth.token(RES_FABRIC)})
            if r.status_code == 429:
                raise RateLimited(float(r.headers.get("Retry-After", 60)))
            r.raise_for_status()
            body = r.json()
            out += body.get("value", [])
            url = body.get("continuationUri") if all_pages else None
        return out


def sql_connect(auth: Auth, server: str, db: str):
    """Open a connection to a Fabric SQL endpoint with an Entra token.

    mssql-python ships its own driver, so no ODBC driver has to be installed.
    """
    import mssql_python  # imported lazily so demo mode and tests do not load the driver

    raw = auth.token(RES_SQL).encode("utf-16-le")
    packed = struct.pack(f"<I{len(raw)}s", len(raw), raw)
    return mssql_python.connect(
        f"Server={server},1433;Database={db};Encrypt=yes;TrustServerCertificate=no;APP={APP_NAME}",
        attrs_before={SQL_COPT_SS_ACCESS_TOKEN: packed}, timeout=30,
    )
