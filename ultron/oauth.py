"""A small OAuth 2.1 sign-in so the Claude app can connect to Ultron.

The Claude app asks for a sign-in when it adds a custom connector. Kyler signs in
once by typing his Ultron key (ULTRON_TOKEN) on Ultron's own sign-in page. The
Claude app then gets an access token and never sees the key itself.

Supports: protected-resource and authorization-server metadata, dynamic client
registration, authorization code with PKCE (S256), and refresh tokens.
Tokens and app registrations are signed with the Ultron key, so they keep
working across restarts and redeploys. Changing ULTRON_TOKEN signs everyone out.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from html import escape
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .store import Store

CODE_TTL = 300
ACCESS_TTL = 30 * 24 * 3600
REFRESH_TTL = 365 * 24 * 3600


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class OAuth:
    def __init__(self, store: Store, owner_key: str, public_base_url: str = "") -> None:
        self.store, self.owner_key, self.public_base_url = store, owner_key, public_base_url

    # storage helpers -------------------------------------------------------
    def _put(self, kind: str, key: str, data: dict) -> None:
        self.store.set(f"oauth:{kind}:{_hash(key)}", json.dumps(data))

    def _take(self, kind: str, key: str, consume: bool = False) -> dict | None:
        name = f"oauth:{kind}:{_hash(key)}"
        raw = self.store.get(name)
        if not raw:
            return None
        data = json.loads(raw)
        if consume or data.get("exp", 0) < time.time():
            self.store.set(name, "")
        if data.get("exp", 0) < time.time():
            return None
        return data

    # signed values: survive restarts and redeploys even if the database is reset.
    # Changing ULTRON_TOKEN invalidates all of them.
    def sign(self, kind: str, data: dict) -> str:
        body = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=").decode()
        mac = hmac.new(f"{kind}:{self.owner_key}".encode(), body.encode(), hashlib.sha256).digest()
        return body + "." + base64.urlsafe_b64encode(mac).rstrip(b"=").decode()

    def verify(self, kind: str, value: str) -> dict | None:
        body, _, sig = (value or "").partition(".")
        if not body or not sig:
            return None
        mac = hmac.new(f"{kind}:{self.owner_key}".encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(base64.urlsafe_b64encode(mac).rstrip(b"=").decode(), sig):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except Exception:
            return None
        if data.get("exp", 0) < time.time():
            return None
        return data

    def base(self, request: Request) -> str:
        base = self.public_base_url or str(request.base_url)
        if "://" not in base:
            base = "https://" + base
        return base.rstrip("/")

    # tokens ----------------------------------------------------------------
    def issue_tokens(self, client_id: str) -> dict:
        now = time.time()
        access = self.sign("access", {"c": client_id[:64], "exp": now + ACCESS_TTL, "n": secrets.token_hex(4)})
        refresh = self.sign("refresh", {"c": client_id, "exp": now + REFRESH_TTL, "n": secrets.token_hex(8)})
        return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_TTL,
                "refresh_token": refresh}

    def valid_access_token(self, token: str) -> bool:
        return self.verify("access", token) is not None

    def challenge_header(self, request: Request) -> str:
        return f'Bearer resource_metadata="{self.base(request)}/.well-known/oauth-protected-resource"'


def build_router(oauth: OAuth) -> APIRouter:
    r = APIRouter()

    def resource_metadata(request: Request) -> dict:
        base = oauth.base(request)
        return {"resource": f"{base}/mcp", "authorization_servers": [base],
                "bearer_methods_supported": ["header"]}

    @r.get("/.well-known/oauth-protected-resource")
    @r.get("/.well-known/oauth-protected-resource/mcp")
    @r.get("/.well-known/oauth-protected-resource/mcp/")
    def protected_resource(request: Request) -> dict:
        return resource_metadata(request)

    @r.get("/.well-known/oauth-authorization-server")
    @r.get("/.well-known/oauth-authorization-server/mcp")
    @r.get("/.well-known/openid-configuration")
    def auth_server(request: Request) -> dict:
        base = oauth.base(request)
        return {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "scopes_supported": ["ultron"],
        }

    @r.post("/register")
    async def register(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        uris = [u for u in body.get("redirect_uris", []) if isinstance(u, str)]
        if not uris or not all(urlparse(u).scheme in {"https", "http"} for u in uris):
            return JSONResponse({"error": "invalid_redirect_uri"}, status_code=400)
        client_id = oauth.sign("client", {"r": uris, "exp": time.time() + 10 * 365 * 24 * 3600})
        oauth.store.audit("oauth", "client_registered", str(body.get("client_name", ""))[:100])
        return JSONResponse({
            "client_id": client_id, "redirect_uris": uris, "client_id_issued_at": int(time.time()),
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }, status_code=201)

    def _check_client(client_id: str, redirect_uri: str) -> dict:
        client = oauth.verify("client", client_id)
        if not client or redirect_uri not in client["r"]:
            raise HTTPException(status_code=400, detail="Unknown app or redirect address")
        return client

    def _page(params: dict, error: str = "") -> HTMLResponse:
        hidden = "".join(f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in params.items())
        err = f'<p class="err">{escape(error)}</p>' if error else ""
        return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in to Ultron</title>
<style>body{{font-family:system-ui,sans-serif;background:#111;color:#eee;display:grid;place-items:center;min-height:100vh;margin:0}}
form{{background:#1c1c1c;padding:28px;border-radius:12px;width:min(360px,90vw)}}h1{{font-size:20px;margin:0 0 8px}}
p{{color:#aaa;font-size:14px}}input[type=password]{{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;border:1px solid #444;background:#000;color:#eee;font-size:15px}}
button{{margin-top:14px;width:100%;padding:10px;border:0;border-radius:8px;background:#b11;color:#fff;font-size:15px}}.err{{color:#f77}}</style></head>
<body><form method="post" action="/authorize"><h1>Ultron</h1><p>Paste your Ultron key to let the Claude app connect.</p>{err}
{hidden}<input type="password" name="owner_key" autofocus autocomplete="current-password" placeholder="Ultron key">
<button type="submit">Connect</button></form></body></html>""", status_code=401 if error else 200)

    @r.get("/authorize")
    def authorize_page(request: Request) -> HTMLResponse:
        q = request.query_params
        if q.get("response_type") != "code" or q.get("code_challenge_method", "S256") != "S256" or not q.get("code_challenge"):
            raise HTTPException(status_code=400, detail="Unsupported sign-in request")
        _check_client(q.get("client_id", ""), q.get("redirect_uri", ""))
        keep = ("client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method", "scope", "resource")
        return _page({k: q[k] for k in keep if k in q})

    @r.post("/authorize")
    def authorize_submit(
        owner_key: str = Form(""), client_id: str = Form(...), redirect_uri: str = Form(...),
        code_challenge: str = Form(...), code_challenge_method: str = Form("S256"),
        state: str = Form(""), scope: str = Form(""), resource: str = Form(""),
    ):
        _check_client(client_id, redirect_uri)
        params = {k: v for k, v in dict(client_id=client_id, redirect_uri=redirect_uri, code_challenge=code_challenge,
                                        code_challenge_method=code_challenge_method, state=state, scope=scope,
                                        resource=resource).items() if v}
        if not hmac.compare_digest(owner_key.strip(), oauth.owner_key):
            oauth.store.audit("oauth", "sign_in_failed", client_id)
            time.sleep(1)
            return _page(params, "That key isn't right. Try again.")
        code = secrets.token_urlsafe(32)
        oauth._put("code", code, {"client_id": client_id, "redirect_uri": redirect_uri,
                                  "challenge": code_challenge, "exp": time.time() + CODE_TTL})
        oauth.store.audit("oauth", "signed_in", client_id)
        query = {"code": code, **({"state": state} if state else {})}
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(f"{redirect_uri}{sep}{urlencode(query)}", status_code=302)

    @r.post("/token")
    async def token(request: Request) -> JSONResponse:
        form = dict(await request.form())
        grant = form.get("grant_type")
        client_id = str(form.get("client_id", ""))
        if not client_id and (auth := request.headers.get("authorization", "")).lower().startswith("basic "):
            try:
                client_id = base64.b64decode(auth[6:]).decode().split(":", 1)[0]
            except Exception:
                client_id = ""
        headers = {"Cache-Control": "no-store"}
        if grant == "authorization_code":
            data = oauth._take("code", str(form.get("code", "")), consume=True)
            verifier = str(form.get("code_verifier", ""))
            expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if (not data or data["client_id"] != client_id or data["redirect_uri"] != form.get("redirect_uri")
                    or not verifier or not hmac.compare_digest(expected, data["challenge"])):
                return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
            return JSONResponse(oauth.issue_tokens(client_id), headers=headers)
        if grant == "refresh_token":
            data = oauth.verify("refresh", str(form.get("refresh_token", "")))
            if not data or (client_id and data["c"] != client_id):
                return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
            return JSONResponse(oauth.issue_tokens(data["c"]), headers=headers)
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400, headers=headers)

    return r


class RequireBearer:
    """Guards the /mcp endpoint: a valid OAuth access token is required."""

    def __init__(self, app, oauth: OAuth) -> None:
        self.app, self.oauth = app, oauth

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        auth = headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if self.oauth.valid_access_token(token):
            return await self.app(scope, receive, send)
        request = Request(scope)
        response = JSONResponse({"error": "invalid_token"}, status_code=401,
                                headers={"WWW-Authenticate": self.oauth.challenge_header(request)})
        await response(scope, receive, send)
