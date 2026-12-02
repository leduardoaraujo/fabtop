"""Access to Fabric: az CLI tokens, the REST API and the SQL endpoints."""

from __future__ import annotations

import json
import struct
import subprocess
import threading
import time

import requests

FABRIC_API = "https://api.fabric.microsoft.com/v1"
RES_FABRIC = "https://api.fabric.microsoft.com"
RES_SQL = "https://database.windows.net"
APP_NAME = "fabtop"  # tags our own SQL sessions so they are hidden from the lists

SQL_COPT_SS_ACCESS_TOKEN = 1256  # ODBC pre-connect attribute for an Entra access token


class Auth:
    """Caches az CLI access tokens per resource and refreshes them before expiry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[str, float]] = {}

    def token(self, resource: str) -> str:
        with self._lock:
            tok, exp = self._cache.get(resource, ("", 0.0))
            if time.time() < exp - 300:
                return tok
            out = subprocess.run(
                f"az account get-access-token --resource {resource} -o json",
                shell=True, capture_output=True, text=True,
            )
            if out.returncode != 0:
                raise RuntimeError("az get-access-token failed: " + out.stderr.strip()[:200])
            data = json.loads(out.stdout)
            exp = float(data.get("expires_on") or time.time() + 1800)
            self._cache[resource] = (data["accessToken"], exp)
            return data["accessToken"]

    def user(self) -> str:
        out = subprocess.run("az account show --query user.name -o tsv",
                             shell=True, capture_output=True, text=True)
        return out.stdout.strip() or "?"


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
    """Open a pyodbc connection to a Fabric SQL endpoint with an Entra token."""
    import pyodbc  # imported lazily so demo mode and tests run without an ODBC driver

    raw = auth.token(RES_SQL).encode("utf-16-le")
    packed = struct.pack(f"<I{len(raw)}s", len(raw), raw)
    return pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={server},1433;Database={db};"
        f"Encrypt=yes;TrustServerCertificate=no;APP={APP_NAME}",
        attrs_before={SQL_COPT_SS_ACCESS_TOKEN: packed}, timeout=30,
    )
