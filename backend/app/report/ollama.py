"""Direct HTTP transport for a locally installed Ollama model."""
import http.client
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

from .guardrails import model_schema

_MODEL = re.compile(r"[a-z0-9][a-z0-9_.-]*(?::[a-z0-9][a-z0-9_.-]*)?", re.IGNORECASE)
_PRIVATE_IPV4 = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_MAX_RESPONSE = 128 * 1024


class LocalModelError(RuntimeError):
    """An expected local runtime failure suitable for display without diagnostics."""


class LocalModelTimeout(LocalModelError):
    """One call exceeded its time limit; the runtime itself may still be usable."""


class Ollama:
    def __init__(self, url: str, model: str, timeout: float, *, num_ctx: int = 4096, num_predict: int = 768,
                 num_thread: int = 0, keep_alive: str = "2m"):
        try:
            endpoint = urlsplit(url)
            port = endpoint.port
        except ValueError as exc:
            raise LocalModelError("Invalid local Ollama endpoint.") from exc
        if (endpoint.scheme != "http" or endpoint.username is not None or endpoint.password is not None
                or endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment
                or not port or (endpoint.hostname != "127.0.0.1" and (endpoint.hostname, port) != ("ollama", 11434))):
            raise LocalModelError("Ollama requires a loopback endpoint or the isolated Ollama service.")
        if not _MODEL.fullmatch(model) or "cloud" in model.lower():
            raise LocalModelError("Specify an installed local Ollama model name and tag.")
        self.host = endpoint.hostname
        self.port = port
        self.model = model
        self.timeout = timeout
        # Bounded context and output keep memory and CPU time predictable on a 16 GB laptop.
        self.options = {"temperature": 0.2, "seed": 7, "num_ctx": num_ctx, "num_predict": num_predict}
        if num_thread:
            self.options["num_thread"] = num_thread
        self.keep_alive = keep_alive
        self.last_stats: dict = {}

    def _address(self) -> str:
        if self.host == "127.0.0.1":
            return self.host
        addresses = {item[4][0] for item in socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)}
        if len(addresses) != 1:
            raise LocalModelError("The isolated Ollama service does not resolve to a single local address.")
        address = addresses.pop()
        if not any(ipaddress.ip_address(address) in network for network in _PRIVATE_IPV4):
            raise LocalModelError("The Ollama service does not resolve inside a private network.")
        return address

    def __call__(self, system: str, user: str, schema: dict | None = None, timeout: float | None = None) -> str:
        if schema is None:  # the plan writer: ordering only, deterministic
            schema, options = model_schema(), self.options | {"temperature": 0}
        else:
            options = self.options
        request = {
            "model": self.model, "stream": False, "format": schema, "keep_alive": self.keep_alive,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": options,
        }
        self.last_stats = {}
        try:
            # Direct connection, with no proxy, redirect, or model-pull endpoint.
            connection = http.client.HTTPConnection(self._address(), self.port,
                                                    timeout=min(timeout or self.timeout, self.timeout))
            try:
                connection.request("POST", "/api/chat", json.dumps(request).encode(), {"Content-Type": "application/json"})
                response = connection.getresponse()
                if response.status == 404:
                    raise LocalModelError("The configured model is not available in the local Ollama runtime.")
                if response.status != 200:
                    raise LocalModelError("The local Ollama runtime declined the report request.")
                raw = response.read(_MAX_RESPONSE + 1)
            finally:
                connection.close()
        except TimeoutError as exc:
            raise LocalModelTimeout("A local model call exceeded its time limit.") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise LocalModelError("The local Ollama runtime is unavailable or timed out.") from exc
        if len(raw) > _MAX_RESPONSE:
            raise LocalModelError("The local Ollama response exceeded the supported size.")
        try:
            reply = json.loads(raw)
            text = reply["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LocalModelError("The local Ollama runtime returned an invalid response.") from exc
        self.last_stats = {k: reply[k] for k in ("prompt_eval_count", "eval_count", "total_duration",
                                                 "load_duration", "eval_duration") if isinstance(reply.get(k), int)}
        if not isinstance(text, str) or not text.strip():
            raise LocalModelError("The local Ollama runtime returned no report draft.")
        return text
