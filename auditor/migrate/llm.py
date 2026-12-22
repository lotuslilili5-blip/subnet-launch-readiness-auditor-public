"""The model endpoint ``migrate ai`` talks to: one prompt in, one text out.

Two request shapes, standard library only (``urllib``):

- ``anthropic``: the Messages API, ``POST {base}/v1/messages`` with ``x-api-key``
  and ``anthropic-version`` headers;
- ``openai``: an OpenAI-compatible chat endpoint, ``POST {base}/chat/completions``
  with ``Authorization: Bearer``. OpenAI and the many servers that copy its API
  (vLLM, Ollama, hosted inference services) speak it.

The key is read from an environment variable only, sent only to the endpoint's
own host, and never printed: redirects are not followed (they would carry the
request elsewhere), plain http is allowed only for a loopback host (a local
model server, reached without any proxy), and error text has the key masked.
Overload and server errors are retried twice; other errors are not.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from auditor.model import AuditError

APIS = ("anthropic", "openai")
ANTHROPIC_VERSION = "2026-10-21"
DEFAULT_BASE = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1"}
DEFAULT_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
ANTHROPIC_MAX_TOKENS = 16000
_PATH = {"anthropic": "/v1/messages", "openai": "/chat/completions"}
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_KEY_TEXT = re.compile(r"[\x21-\x7e]+")  # printable ASCII, no spaces: what a header can carry
_RETRY = frozenset({429, 500, 502, 503, 504, 529})
_ATTEMPTS = 3  # the first try and two retries
_STOPPED = {
    "end_turn": "end", "stop_sequence": "end", "stop": "end",
    "max_tokens": "length", "length": "length",
    "refusal": "refusal", "content_filter": "refusal",
}
_sleep = time.sleep  # tests replace it


class ProviderError(Exception):
    """The endpoint could not be reached, refused the request, or answered nonsense."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Endpoint:
    api: str
    url: str
    host: str
    model: str
    key: str | None = field(repr=False)
    timeout: float
    max_tokens: int | None
    loopback: bool


@dataclass(frozen=True)
class Reply:
    text: str
    stopped: str  # "end", "length", "refusal", or the provider's own value
    status: int
    request_sha256: str
    response_sha256: str
    sent_bytes: int
    received_bytes: int
    seconds: float
    attempts: int


def endpoint_from(
    api: str,
    model: str,
    *,
    base_url: str | None,
    key_env: str | None,
    environ: Mapping[str, str],
    timeout: float = 600.0,
    max_tokens: int | None = None,
) -> Endpoint:
    """Check the endpoint settings and read the key; nothing is sent."""
    if api not in APIS:
        raise AuditError(f"--api must be one of {', '.join(APIS)}")
    if not model or not model.strip():
        raise AuditError("--model is required: name the model to use (there is no default)")
    env = key_env if key_env is not None else DEFAULT_KEY_ENV[api]
    if not _ENV_NAME.fullmatch(env):
        raise AuditError("--api-key-env must be an environment variable name (letters, digits, _)")
    if timeout <= 0:
        raise AuditError("--timeout must be a positive number of seconds")
    if max_tokens is not None and max_tokens < 1:
        raise AuditError("--max-tokens must be a positive number")
    base = (base_url if base_url is not None else DEFAULT_BASE[api]).strip()
    try:
        parts = urlsplit(base)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        raise AuditError("--base-url is not a valid URL") from None
    if parts.scheme not in ("https", "http") or not hostname:
        raise AuditError("--base-url must be an https URL (http only for a server on this machine)")
    if parts.username or parts.password:
        raise AuditError("--base-url must not hold credentials; the key is read from the environment")
    if parts.query or parts.fragment or "?" in base or "#" in base:
        raise AuditError("--base-url must not have a query or fragment")
    loopback = _is_loopback(hostname)
    if parts.scheme == "http" and not loopback:
        raise AuditError("--base-url must use https unless the server is on this machine (localhost)")
    host = hostname if port is None else f"{hostname}:{port}"
    key = None
    if key_env is not None or not loopback:  # a server on this machine gets a key only when --api-key-env names one
        key = (environ.get(env) or "").strip() or None
    if key is not None and not _KEY_TEXT.fullmatch(key):
        raise AuditError(f"the environment variable {env} holds a space, line break or other character an API key "
                         "cannot have; set it to the key alone")
    if key is None and not loopback:
        raise AuditError(
            f"set the environment variable {env} to the API key for {hostname}: the key is read only from "
            "the environment, never from an argument"
        )
    if api == "anthropic" and max_tokens is None:
        max_tokens = ANTHROPIC_MAX_TOKENS
    url = base.rstrip("/") + _PATH[api]
    return Endpoint(api, url, host, model.strip(), key, float(timeout), max_tokens, loopback)


def complete(endpoint: Endpoint, system: str, prompt: str) -> Reply:
    """Send one system text and one user prompt; the model's text and why it stopped."""
    data = json.dumps(_body(endpoint, system, prompt)).encode("utf-8")
    headers = {"content-type": "application/json", "user-agent": "subnet-launch-readiness-auditor"}
    if endpoint.api == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if endpoint.key:
            headers["x-api-key"] = endpoint.key
    elif endpoint.key:
        headers["authorization"] = f"Bearer {endpoint.key}"
    proxies = urllib.request.ProxyHandler({}) if endpoint.loopback else urllib.request.ProxyHandler()
    opener = urllib.request.build_opener(_NoRedirect(), proxies)
    started = time.monotonic()
    for attempt in range(1, _ATTEMPTS + 1):
        request = urllib.request.Request(endpoint.url, data=data, headers=headers, method="POST")
        try:
            with opener.open(request, timeout=endpoint.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, _read(error)
            if 300 <= status < 400:
                raise ProviderError(
                    f"{endpoint.host} answered with a redirect (HTTP {status}); redirects are not followed, so "
                    "nothing was sent anywhere else: check --base-url",
                    status,
                ) from None
            if status in _RETRY and attempt < _ATTEMPTS:
                _sleep(_wait(error.headers.get("retry-after"), attempt))
                continue
            raise ProviderError(_describe(status, raw, endpoint.key), status) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            if attempt < _ATTEMPTS:
                _sleep(_wait(None, attempt))
                continue
            reason = getattr(error, "reason", None) or error.__class__.__name__
            raise ProviderError(_mask(f"cannot reach {endpoint.host}: {reason}", endpoint.key)) from None
        text, stopped = _parse(endpoint.api, raw, status)
        return Reply(
            text=text,
            stopped=stopped,
            status=status,
            request_sha256=hashlib.sha256(data).hexdigest(),
            response_sha256=hashlib.sha256(raw).hexdigest(),
            sent_bytes=len(data),
            received_bytes=len(raw),
            seconds=round(time.monotonic() - started, 3),
            attempts=attempt,
        )
    raise AssertionError("unreachable")  # the loop returns or raises


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003 - urllib's signature
        return None  # urllib then raises HTTPError with the 3xx status


def _body(endpoint: Endpoint, system: str, prompt: str) -> dict[str, object]:
    if endpoint.api == "anthropic":
        return {
            "model": endpoint.model,
            "max_tokens": endpoint.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }
    body: dict[str, object] = {
        "model": endpoint.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    if endpoint.max_tokens is not None:
        body["max_tokens"] = endpoint.max_tokens
    return body


def _parse(api: str, raw: bytes, status: int) -> tuple[str, str]:
    """The text and the normalized stop reason, or ProviderError for an answer of the wrong shape."""
    wrong = ProviderError(f"the endpoint's answer is not {'a Messages API' if api == 'anthropic' else 'a chat'} reply",
                          status)
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise wrong from None
    if not isinstance(body, dict):
        raise wrong
    if api == "anthropic":
        content = body.get("content")
        if not isinstance(content, list):
            raise wrong
        text = "".join(
            block["text"] for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
        reason = body.get("stop_reason")
    else:
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise wrong
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise wrong
        content = message.get("content")
        if isinstance(content, list):  # some servers answer with content parts
            content = "".join(part["text"] for part in content
                              if isinstance(part, dict) and isinstance(part.get("text"), str))
        if content is not None and not isinstance(content, str):
            raise wrong
        text = content or ""
        reason = choices[0].get("finish_reason")
    reason = reason if isinstance(reason, str) else "unknown"
    return text, _STOPPED.get(reason, reason)


def _read(error: urllib.error.HTTPError) -> bytes:
    try:
        return error.read()
    except (OSError, http.client.HTTPException):
        return b""


def _wait(retry_after: str | None, attempt: int) -> float:
    try:
        seconds = float(retry_after) if retry_after is not None else None
    except ValueError:
        seconds = None
    if seconds is not None and 0 <= seconds <= 60:
        return seconds
    return float(2**attempt)


def _describe(status: int, raw: bytes, key: str | None) -> str:
    """``HTTP <status> <error type>: <message>`` from the error body, key masked, one line."""
    text = raw.decode("utf-8", errors="replace")
    kind, message = "", text
    try:
        body = json.loads(text)
    except ValueError:
        body = None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            kind = str(error.get("type") or error.get("code") or "")
            message = str(error.get("message") or "")
        elif isinstance(error, str):
            message = error
    message = _mask(" ".join(message.split()), key)[:200]  # masked before it is cut, so no part of the key shows
    head = _mask(f"HTTP {status}" + (f" {kind}" if kind else ""), key)
    return f"{head}: {message}" if message else head


def _mask(text: str, key: str | None) -> str:
    return text.replace(key, "***") if key else text


def _is_loopback(hostname: str) -> bool:
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False
