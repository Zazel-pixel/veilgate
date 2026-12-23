"""The HTTP proxy: an Anthropic Messages API endpoint that pseudonymizes on the way out
and restores on the way back."""

from __future__ import annotations

import copy
import hmac
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from importlib import resources
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from .adapters import ADAPTERS, anthropic
from .config import Settings, make_detector
from .journal import Journal
from .llm import LlmUnavailable
from .pseudonymize import TOKEN_RE, Mapping, mask_slots
from .session import Session, SessionStore
from .settings import __version__, ensure_token

log = logging.getLogger("veilgate")


def _error(status: int, kind: str, message: str) -> JSONResponse:
    log.warning("refused: %d %s", status, kind)  # never the message: it may quote a label
    return JSONResponse(
        {"type": "error", "error": {"type": kind, "message": message}}, status_code=status
    )


def create_app(
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    token: str | None = None,
):
    """`token` is the session API's secret; by default the user's token file, created if
    missing."""
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.detector = make_detector(settings)
        async with AsyncExitStack() as stack:
            app.state.clients = {
                adapter.NAME: await stack.enter_async_context(
                    httpx.AsyncClient(
                        base_url=getattr(settings, adapter.UPSTREAM_SETTING),
                        timeout=settings.timeout,
                        transport=transport,
                    )
                )
                for adapter in ADAPTERS
            }
            app.state.client = app.state.clients["anthropic"]  # the demo page
            app.state.sessions = SessionStore(
                app.state.detector, ttl=settings.session_ttl, journal=app.state.journal
            )
            yield

    app = FastAPI(title="veilgate", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.token = token or (ensure_token() if settings.sessions else "")
    app.state.journal = Journal() if settings.sessions and settings.journal else None

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        # Browsers attach Origin to cross-site POSTs, including "simple" text/plain ones
        # that skip CORS preflight. Without this check any web page could drive the local
        # proxy, and through the demo spend the server's API key. Checking the Origin host
        # against an allow list (not against Host) also defeats DNS rebinding. API clients
        # such as the SDK send no Origin and are unaffected.
        origin = request.headers.get("origin")
        if origin is not None and not origin_allowed(origin, request):
            return _error(403, "permission_error", "Cross-origin requests are not allowed.")
        # A level the machine cannot run refuses, never falls back to a lower one quietly.
        if settings.level_problem and request.url.path.startswith(("/v1/", "/veil/")):
            return _error(503, "detection_unavailable", settings.level_problem)
        # The session API holds every conversation's real values: only a program that can
        # read the user's token file may call it, not one that guesses a session name.
        if request.url.path.startswith("/veil/"):
            given = request.headers.get("x-veilgate-token", "")
            token = app.state.token
            if not token or not hmac.compare_digest(given.encode(), token.encode()):
                return _error(
                    401,
                    "authentication_error",
                    "Missing or wrong x-veilgate-token (the token file in your veilgate folder).",
                )
        return await call_next(request)

    def origin_allowed(origin: str, request: Request) -> bool:
        # An entry with a scheme ("chrome-extension://<id>") must match exactly. A bare
        # host must match and the port must be veilgate's own: a page served from
        # another local port (a dev server, a notebook) is another site.
        if origin in settings.allowed_origins:
            return True
        parts = urlsplit(origin)
        own_port = request.url.port or (443 if request.url.scheme == "https" else 80)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        return parts.hostname in settings.allowed_origins and port == own_port

    @app.exception_handler(httpx.TimeoutException)
    async def upstream_timeout(request: Request, exc: httpx.TimeoutException) -> JSONResponse:
        return _error(504, "api_error", "Upstream timed out.")

    @app.exception_handler(httpx.HTTPError)
    async def upstream_down(request: Request, exc: httpx.HTTPError) -> JSONResponse:
        return _error(502, "api_error", f"Upstream unreachable ({exc.__class__.__name__}).")

    def upstream_headers(request: Request, adapter: Any) -> dict[str, str]:
        allowed = adapter.FORWARD_REQUEST_HEADERS
        headers = {k: v for k, v in request.headers.items() if k.lower() in allowed}
        headers["content-type"] = "application/json"
        return headers

    def passthrough_headers(resp: httpx.Response, mapping: Mapping, adapter: Any) -> dict:
        prefixes = adapter.FORWARD_RESPONSE_PREFIXES
        out = {k: v for k, v in resp.headers.items() if k.lower().startswith(prefixes)}
        out["x-veilgate-masked"] = json.dumps(mapping.summary(), separators=(",", ":"))
        return out

    def audit(path: str, mapping: Mapping, started: float, status: int) -> None:
        # Counts only. Values and tokens are never logged.
        log.info(
            json.dumps(
                {
                    "path": path,
                    "status": status,
                    "masked": mapping.summary(),
                    "ms": round((time.perf_counter() - started) * 1000),
                }
            )
        )

    async def prepare(
        request: Request, adapter: Any
    ) -> tuple[dict[str, Any], Mapping] | JSONResponse:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _error(400, "invalid_request_error", "Body must be JSON.")
        if not isinstance(body, dict):
            return _error(400, "invalid_request_error", "Body must be a JSON object.")
        if reason := adapter.unsupported(body):
            return _error(
                422,
                "invalid_request_error",
                f"veilgate refused the request ({reason}): it only forwards what it can inspect.",
            )
        if settings.on_binary == "block" and adapter.binary_blocks(body):
            return _error(
                422,
                "invalid_request_error",
                "veilgate cannot inspect images, audio or files and is configured to block "
                "them (VEILGATE_ON_BINARY=block). Send the text content instead.",
            )
        slots = adapter.request_slots(body)
        size = sum(len(h[k]) for h, k in slots)
        if size > settings.max_chars:
            return _error(
                413,
                "request_too_large",
                f"{size} characters of text; veilgate accepts {settings.max_chars} "
                "(VEILGATE_MAX_CHARS).",
            )
        return body, await run_in_threadpool(mask_slots, slots, app.state.detector)

    async def forward(request: Request, adapter: Any) -> Response:
        started = time.perf_counter()
        path, query = request.url.path, dict(request.query_params)
        prepared = await prepare(request, adapter)
        if isinstance(prepared, JSONResponse):
            return prepared
        body, mapping = prepared
        kind = adapter.call_kind(body, path, query)
        if kind is None:
            return _error(404, "not_found_error", f"veilgate does not proxy {path}.")
        if kind == "needs-sse":
            return _error(
                422,
                "invalid_request_error",
                "veilgate rewrites streamed answers only as server-sent events: add ?alt=sse.",
            )
        client: httpx.AsyncClient = app.state.clients[adapter.NAME]
        target = adapter.upstream_target(path, query)
        headers = upstream_headers(request, adapter)

        if kind != "stream":
            resp = await client.post(target, json=body, headers=headers)
            audit(path, mapping, started, resp.status_code)
            if resp.status_code != 200 or kind == "count":
                return Response(
                    resp.content,
                    status_code=resp.status_code,
                    headers=passthrough_headers(resp, mapping, adapter),
                    media_type="application/json",
                )
            try:
                data = resp.json()
            except ValueError:
                return _error(502, "api_error", "Upstream returned a body that is not JSON.")
            if not isinstance(data, dict):
                return _error(502, "api_error", "Upstream returned an unexpected body.")
            return JSONResponse(
                adapter.restore_response(data, mapping, tools=settings.restore_tools),
                headers=passthrough_headers(resp, mapping, adapter),
            )

        upstream = client.build_request("POST", target, json=body, headers=headers)
        resp = await client.send(upstream, stream=True)
        if resp.status_code != 200:
            content = await resp.aread()
            await resp.aclose()
            audit(path, mapping, started, resp.status_code)
            return Response(
                content,
                status_code=resp.status_code,
                headers=passthrough_headers(resp, mapping, adapter),
                media_type="application/json",
            )

        async def events() -> AsyncIterator[bytes]:
            rewriter = adapter.StreamRewriter(mapping, tools=settings.restore_tools)
            try:
                async for chunk in rewriter.rewrite(resp.aiter_lines()):
                    yield chunk
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                # Headers are already sent: report it the way the provider reports errors
                # mid-stream, so clients fail cleanly instead of hanging on a cut stream.
                yield rewriter.error_event("Upstream connection lost.")
            finally:
                await resp.aclose()
                audit(path, mapping, started, 200)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={**passthrough_headers(resp, mapping, adapter), "cache-control": "no-cache"},
        )

    def handler_for(adapter: Any):
        async def handler(request: Request) -> Response:
            return await forward(request, adapter)

        return handler

    for adapter in ADAPTERS:
        for route in adapter.ROUTES:
            app.add_api_route(
                route, handler_for(adapter), methods=["POST"], name=f"{adapter.NAME}:{route}"
            )

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        report = await run_in_threadpool(app.state.detector.health)
        missing = sorted(set(settings.require_entities) - set(settings.entities))
        if settings.level_problem:
            report["status"] = "degraded"
            report["problems"].append(settings.level_problem)
        if missing:
            report["status"] = "degraded"
            report["problems"].append(f"policy requires entity types that are off: {missing}")
        report.update(
            version=__version__,
            level=settings.level,
            entities=list(settings.entities),
            policy=settings.policy_sha256 is not None,
            policy_sha256=settings.policy_sha256,
            fingerprint=settings.fingerprint,
            label_pattern=TOKEN_RE.pattern,
            journal=app.state.journal.state if app.state.journal else "off",
        )
        return JSONResponse(report, status_code=200 if report["status"] == "ok" else 503)

    @app.exception_handler(LlmUnavailable)
    async def detection_down(request: Request, exc: LlmUnavailable) -> JSONResponse:
        return _error(
            503,
            "detection_unavailable",
            "The local model did not answer; veilgate refuses rather than send with weaker "
            "detection (VEILGATE_LLM_ON_FAILURE=block).",
        )

    async def veil_payload(
        request: Request, create: bool
    ) -> tuple[Session | None, list[str], dict[str, Any]] | JSONResponse:
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return _error(415, "invalid_request_error", "Send application/json.")
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        if not isinstance(payload, dict):
            payload = {}
        texts, sid, gen = payload.get("texts"), payload.get("session"), payload.get("generation")
        if (
            not isinstance(sid, str)
            or not 8 <= len(sid) <= 128
            or not isinstance(texts, list)
            or not all(isinstance(t, str) for t in texts)
            or not (gen is None or isinstance(gen, str))
        ):
            return _error(
                400,
                "invalid_request_error",
                'Expected {"session": "<8-128 chars>", "texts": ["...", ...], '
                '"generation"?: "...", "strict"?: true}.',
            )
        # A client that names a generation is continuing a conversation. If that table
        # is gone (expired, evicted, server restarted), starting a fresh one would hand
        # out <PERSON_1> again for someone else: refuse instead.
        session = app.state.sessions.get(sid, create=create and gen is None)
        if gen is not None and (session is None or session.generation != gen):
            return _error(
                409,
                "session_lost",
                "This conversation's label table is gone (expired or server restarted). "
                "Its labels can no longer be restored safely: start a new conversation.",
            )
        return session, texts, payload

    @app.post("/veil/stop")
    async def veil_stop() -> JSONResponse:
        """Exit cleanly, for installers replacing the program. The token middleware
        guards it like every /veil/ route."""
        import signal
        import threading

        threading.Timer(0.3, signal.raise_signal, (signal.SIGINT,)).start()
        return JSONResponse({"stopping": True})

    if settings.sessions:

        @app.post("/veil/mask")
        async def veil_mask(request: Request) -> JSONResponse:
            """Mask texts within a session. Answers the session's generation, to send back
            with every later call, and how many values it holds (never the values)."""
            parsed = await veil_payload(request, create=True)
            if isinstance(parsed, JSONResponse):
                return parsed
            session, texts, payload = parsed
            assert session is not None
            keep = payload.get("keep", [])
            if not (
                isinstance(keep, list)
                and len(keep) <= 20
                and all(isinstance(k, str) and 3 <= len(k) <= 1024 for k in keep)
            ):
                return _error(400, "invalid_request_error", '"keep" must list up to 20 strings.')
            masked = [await run_in_threadpool(session.mask, t, tuple(keep)) for t in texts]
            return JSONResponse(
                {"texts": masked, "generation": session.generation, "masked": session.count()}
            )

        @app.post("/veil/unmask")
        async def veil_unmask(request: Request) -> JSONResponse:
            """Restore labels. With "strict": true, a label this session never issued is
            refused (409) instead of being left in place: a file must not receive a
            literal <PERSON_1>, or someone else's value."""
            parsed = await veil_payload(request, create=False)
            if isinstance(parsed, JSONResponse):
                return parsed
            session, texts, payload = parsed
            strict = payload.get("strict") is True
            if session is None:
                if strict:
                    return _error(409, "session_lost", "Unknown session.")
                return JSONResponse({"texts": texts})
            if strict and (
                unknown := sorted({t for x in texts for t in session.unknown_tokens(x)})
            ):
                return _error(
                    409,
                    "unknown_labels",
                    f"Labels this conversation never issued: {', '.join(unknown[:10])}.",
                )
            return JSONResponse({"texts": [session.unmask(t) for t in texts]})

        @app.delete("/veil/session/{session_id}")
        async def veil_forget(session_id: str) -> JSONResponse:
            return JSONResponse({"dropped": app.state.sessions.drop(session_id)})

    @app.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    async def refuse(path: str) -> JSONResponse:
        # Fail closed: an endpoint veilgate does not understand is never forwarded raw.
        return _error(404, "not_found_error", f"veilgate does not proxy /v1/{path}.")

    if settings.demo:

        @app.get("/", response_class=HTMLResponse)
        async def demo_page() -> str:
            return resources.files("veilgate").joinpath("demo.html").read_text(encoding="utf-8")

        @app.post("/demo/run")
        async def demo_run(request: Request) -> JSONResponse:
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return _error(415, "invalid_request_error", "Send application/json.")
            try:
                payload = await request.json()
            except (json.JSONDecodeError, UnicodeDecodeError):
                payload = None
            if not isinstance(payload, dict) or not isinstance(payload.get("text", ""), str):
                return _error(400, "invalid_request_error", 'Expected {"text": "..."}.')
            text = payload.get("text", "")[:20_000]
            original = {
                # The model is fixed by the operator: the demo spends the server's key.
                "model": settings.demo_model,
                "max_tokens": 600,
                "thinking": {"type": "disabled"},
                "messages": [{"role": "user", "content": text}],
            }
            body = copy.deepcopy(original)
            mapping = await run_in_threadpool(
                mask_slots, anthropic.request_slots(body), app.state.detector
            )
            headers = {"anthropic-version": "2023-06-01", "content-type": "application/json"}
            key = os.environ.get("ANTHROPIC_API_KEY")
            if key:
                headers["x-api-key"] = key
            try:
                resp = await app.state.client.post("/v1/messages", json=body, headers=headers)
            except httpx.HTTPError as exc:
                return _error(502, "api_error", f"Upstream unreachable: {exc.__class__.__name__}")
            if resp.status_code != 200:
                return _error(resp.status_code, "api_error", resp.text[:500])
            data = resp.json()
            raw = "".join(
                b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"
            )
            return JSONResponse(
                {
                    "sent": body["messages"][0]["content"],
                    "masked": mapping.summary(),
                    "reply_raw": raw,
                    "reply": mapping.restore(raw),
                    # Real values the reply used, so the page can highlight them. Local only.
                    "values": [v for t, v in mapping.to_value.items() if t in raw],
                    "model": data.get("model"),
                }
            )

    return app
