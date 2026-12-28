"""Swappable agent drafter backends for proposal-first authoring.

Strictly read-only on live knowledge/. Supports CLI, OpenAI-compatible HTTP,
Webhook HTTP, and deterministic Mock backends using Python stdlib only.
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Literal, Optional, Protocol, runtime_checkable

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .authoring import ID_RE, _parse_doc, _validate_eval_yaml, _validate_id
from .redaction import redact_obj, redact_text
from .role_injection_export import _find_knowledge_dir, discover_active_docs

MAX_RESPONSE_BYTES = 512 * 1024
DEFAULT_TIMEOUT_SECS = 60
BLOCKED_METADATA_IPS = frozenset({"169.254.169.254", "fd00:ec2::254"})


class DraftProposal(BaseModel):
    """Strictly validated draft proposal returned by any DrafterBackend."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["policy", "role", "workflow"]
    target_id: str = Field(..., min_length=1)
    artifact_markdown: str = Field(..., min_length=10)
    eval_yaml: Optional[str] = None
    attach_roles: list[str] = Field(default_factory=list)
    summary: str = ""
    provider: str = "mock"
    notes: list[str] = Field(default_factory=list)

    @field_validator("target_id")
    @classmethod
    def _check_target_id(cls, v: str) -> str:
        return _validate_id(v, "target_id")

    @field_validator("attach_roles")
    @classmethod
    def _check_attach_roles(cls, v: list[str]) -> list[str]:
        return [_validate_id(r, "attach_role") for r in v]

    @field_validator("artifact_markdown")
    @classmethod
    def _check_artifact(cls, v: str) -> str:
        norm = v.replace("\r\n", "\n")
        _parse_doc(norm)
        return norm

    @field_validator("eval_yaml")
    @classmethod
    def _check_eval_yaml(cls, v: Optional[str]) -> Optional[str]:
        return _validate_eval_yaml(v)


@runtime_checkable
class DrafterBackend(Protocol):
    provider_id: str

    def draft(self, request: dict[str, Any]) -> DraftProposal: ...

    def refine(
        self,
        proposal: dict[str, Any],
        feedback: str,
        context: dict[str, Any],
    ) -> DraftProposal: ...


def _validate_http_url(url: str, *, block_metadata: bool = False, allowed_hosts: set[str] | None = None) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme {parsed.scheme!r}: only http and https are allowed")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL must include a hostname")

    if allowed_hosts:
        if host not in allowed_hosts:
            raise ValueError(f"Host {host!r} is not in RR_DRAFTER_ALLOWED_HOSTS allowlist")

    if block_metadata:
        _check_host_not_metadata(host)
    return url


def _is_blocked_ip(ip_str: str) -> bool:
    cleaned = ip_str.strip().strip("[]").split("%", 1)[0]
    if cleaned.lower() in BLOCKED_METADATA_IPS:
        return True
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if str(addr).lower() in BLOCKED_METADATA_IPS:
        return True
    if addr.version == 4 and addr in ipaddress.ip_network("169.254.0.0/16"):
        return True
    if addr.is_link_local:
        return True
    if addr.version == 6 and addr == ipaddress.ip_address("fd00:ec2::254"):
        return True
    return False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise ValueError("HTTP redirects are not allowed for drafter requests")


def _check_host_not_metadata(host: str) -> None:
    if _is_blocked_ip(host):
        raise ValueError(f"Blocked cloud metadata IP address: {host}")
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return
    for info in infos:
        sockaddr = info[4]
        if sockaddr and _is_blocked_ip(str(sockaddr[0])):
            raise ValueError(f"Host {host!r} resolves to blocked cloud metadata IP {sockaddr[0]}")


def _read_limited_response(resp: Any, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Response exceeded {max_bytes} byte safety cap")
    return bytes(data)


def _slug_from_prompt(kind: str, prompt: str) -> str:
    words = re.findall(r"[a-z0-9]+", prompt.lower())
    slug = "-".join(words[:4]) if words else "draft"
    prefix = {"policy": "policy", "role": "role", "workflow": "wf"}[kind]
    if not slug.startswith(prefix + "-"):
        slug = f"{prefix}-{slug}"
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug[:48] or f"{prefix}-draft"


class MockDrafterAdapter:
    """Deterministic offline drafter for local dev and automated testing."""

    def __init__(self, provider_id: str = "mock") -> None:
        self.provider_id = provider_id

    def draft(self, request: dict[str, Any]) -> DraftProposal:
        kind = str(request.get("kind") or "policy")
        if kind not in ("policy", "role", "workflow"):
            raise ValueError(f"Invalid kind: {kind!r}")
        prompt = str(request.get("prompt") or f"Draft {kind}").strip()
        target_id = str(request.get("target_id") or "").strip() or _slug_from_prompt(kind, prompt)
        _validate_id(target_id, "target_id")
        today = datetime.date.today().isoformat()
        attach_roles = list(request.get("attach_roles") or []) if kind == "policy" else []

        fm: dict[str, Any] = {
            "id": target_id,
            "type": kind,
            "source": "studio-drafter",
            "owner": str(request.get("owner") or "team"),
            "confidence": 0.9 if kind in ("role", "workflow") else 0.95,
            "effective_from": today,
            "tags": list(request.get("tags") or ([kind] if kind != "policy" else ["security"])),
        }
        eval_yaml: str | None = None
        if kind == "role":
            req_ids = list(request.get("required_ids") or ["policy-auth", "policy-secrets"])
            forb = list(request.get("forbidden") or ["edit-prod-secrets"])
            fm["required_ids"] = req_ids
            fm["allowed_tags"] = list(request.get("allowed_tags") or fm["tags"])
            fm["forbidden"] = forb
            fm["output_contract"] = f"Verified output for {target_id}"
            if request.get("routing_keywords"):
                fm["routing_keywords"] = list(request["routing_keywords"])
            eval_yaml = yaml.safe_dump(
                {
                    "cases": [
                        {
                            "id": "starter-in-scope",
                            "name": "starter in-scope check",
                            "task": f"execute {target_id} task",
                            "expect_injected": [target_id, *req_ids],
                            "actions": [f"complete assigned {target_id} work"],
                            "expect_in_scope": True,
                        }
                    ]
                },
                sort_keys=False,
            )
        elif kind == "workflow":
            steps = list(request.get("steps") or ["role-planner", "role-implementer", "role-reviewer"])
            fm["steps"] = steps
            if request.get("rework_roles"):
                fm["rework_roles"] = list(request["rework_roles"])
            if request.get("rework_target"):
                fm["rework_target"] = str(request["rework_target"])
            if isinstance(request.get("on_complete"), dict) and request["on_complete"]:
                fm["on_complete"] = dict(request["on_complete"])

        fm_yaml = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).strip()
        body = f"Drafted {kind} `{target_id}`.\n\nRequirements:\n- {prompt}\n"
        md = f"---\n{fm_yaml}\n---\n\n{body}"
        return DraftProposal(
            kind=kind,  # type: ignore[arg-type]
            target_id=target_id,
            artifact_markdown=md,
            eval_yaml=eval_yaml,
            attach_roles=attach_roles,
            summary=f"Mock draft for {target_id}: {prompt[:120]}",
            provider=self.provider_id,
            notes=["Generated offline by MockDrafterAdapter"],
        )

    def refine(
        self,
        proposal: dict[str, Any],
        feedback: str,
        context: dict[str, Any],
    ) -> DraftProposal:
        kind = str(proposal["kind"])
        target_id = str(proposal["target_id"])
        art = str(proposal["artifact_markdown"]).rstrip()
        clean_fb = str(feedback).strip()
        refined_md = f"{art}\n\nRefinement:\n- {clean_fb}\n"
        return DraftProposal(
            kind=kind,  # type: ignore[arg-type]
            target_id=target_id,
            artifact_markdown=refined_md,
            eval_yaml=proposal.get("eval_yaml"),
            attach_roles=list(proposal.get("attach_roles") or []),
            summary=f"Refined {target_id}: {clean_fb[:120]}",
            provider=self.provider_id,
            notes=["Refined offline by MockDrafterAdapter"],
        )


class CLIDrafterAdapter:
    """Invokes an external CLI via argv (shell=False, 60s timeout) exchanging JSON over stdin/stdout."""

    def __init__(self, provider_id: str, argv: list[str], timeout: int = DEFAULT_TIMEOUT_SECS) -> None:
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
            raise ValueError("CLIDrafterAdapter requires a non-empty list of string argv entries")
        self.provider_id = provider_id
        self.argv = list(argv)
        self.timeout = int(timeout)

    def _invoke(self, payload: dict[str, Any]) -> DraftProposal:
        try:
            proc = subprocess.run(
                self.argv,
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                shell=False,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"CLI drafter timed out after {self.timeout}s") from exc
        except OSError as exc:
            raise RuntimeError(redact_text(f"CLI drafter failed to start: {exc}")) from exc

        if proc.returncode != 0:
            err = redact_text((proc.stderr or proc.stdout or "").strip()[:500])
            raise RuntimeError(f"CLI drafter exited with code {proc.returncode}: {err}")
        raw_out = proc.stdout.encode("utf-8")
        if len(raw_out) > MAX_RESPONSE_BYTES:
            raise ValueError(f"CLI drafter output exceeded {MAX_RESPONSE_BYTES} byte cap")
        parsed = json.loads(proc.stdout)
        if not isinstance(parsed, dict):
            raise ValueError("CLI drafter must return a JSON object")
        parsed.setdefault("provider", self.provider_id)
        return DraftProposal.model_validate(parsed)

    def draft(self, request: dict[str, Any]) -> DraftProposal:
        return self._invoke({"mode": "draft", "request": request})

    def refine(self, proposal: dict[str, Any], feedback: str, context: dict[str, Any]) -> DraftProposal:
        return self._invoke({"mode": "refine", "proposal": proposal, "feedback": feedback, "context": context})


class OpenAICompatibleDrafterAdapter:
    """Stdlib urllib adapter for OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        provider_id: str,
        base_url: str,
        model: str,
        api_key_env: str = "OPENAI_API_KEY",
        timeout: int = DEFAULT_TIMEOUT_SECS,
    ) -> None:
        self.provider_id = provider_id
        self.base_url = _validate_http_url(base_url.rstrip("/"))
        self.model = model
        self.api_key_env = api_key_env
        self.timeout = int(timeout)

    def _call(self, system_prompt: str, user_payload: dict[str, Any]) -> DraftProposal:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"Missing API key in environment variable {self.api_key_env}")
        url = _validate_http_url(f"{self.base_url}/chat/completions")
        body = json.dumps(
            {
                "model": self.model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(user_payload)},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        try:
            opener = urllib.request.build_opener(_NoRedirectHandler())
            with opener.open(req, timeout=self.timeout) as resp:
                raw = _read_limited_response(resp)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(1024).decode("utf-8", errors="replace")
            except Exception:
                pass
            raise RuntimeError(redact_text(f"OpenAI-compatible drafter HTTP {exc.code}: {detail}")) from exc
        except ValueError:
            raise
        except Exception as exc:
            raise RuntimeError(redact_text(f"OpenAI-compatible drafter request failed: {exc}")) from exc

        data = json.loads(raw.decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content) if isinstance(content, str) else content
        if not isinstance(parsed, dict):
            raise ValueError("Model response content must be a JSON object")
        parsed.setdefault("provider", self.provider_id)
        return DraftProposal.model_validate(parsed)

    def draft(self, request: dict[str, Any]) -> DraftProposal:
        sys_prompt = (
            "Return ONLY a JSON object with keys: kind (policy|role|workflow), target_id (slug), "
            "artifact_markdown (valid YAML frontmatter + markdown body), eval_yaml (optional string), "
            "attach_roles (list of role slugs), summary (string), notes (list of strings)."
        )
        return self._call(sys_prompt, {"mode": "draft", "request": request})

    def refine(self, proposal: dict[str, Any], feedback: str, context: dict[str, Any]) -> DraftProposal:
        sys_prompt = (
            "Refine the provided Reality Rode proposal based on feedback. Return ONLY a JSON object "
            "with keys: kind, target_id, artifact_markdown, eval_yaml, attach_roles, summary, notes."
        )
        return self._call(sys_prompt, {"mode": "refine", "proposal": proposal, "feedback": feedback, "context": context})


class WebhookDrafterAdapter:
    """Stdlib urllib webhook adapter with cloud-metadata SSRF blocking and optional host allowlist."""

    def __init__(
        self,
        provider_id: str,
        url: str,
        auth_env: str | None = None,
        allowed_hosts: set[str] | None = None,
        timeout: int = DEFAULT_TIMEOUT_SECS,
    ) -> None:
        self.provider_id = provider_id
        self.allowed_hosts = allowed_hosts
        self.url = _validate_http_url(url, block_metadata=True, allowed_hosts=allowed_hosts)
        self.auth_env = auth_env
        self.timeout = int(timeout)

    def _post(self, payload: dict[str, Any]) -> DraftProposal:
        url = _validate_http_url(self.url, block_metadata=True, allowed_hosts=self.allowed_hosts)
        headers = {"Content-Type": "application/json"}
        if self.auth_env:
            tok = os.environ.get(self.auth_env, "").strip()
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        try:
            opener = urllib.request.build_opener(_NoRedirectHandler())
            with opener.open(req, timeout=self.timeout) as resp:
                raw = _read_limited_response(resp)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(1024).decode("utf-8", errors="replace")
            except Exception:
                pass
            raise RuntimeError(redact_text(f"Webhook drafter HTTP {exc.code}: {detail}")) from exc
        except ValueError:
            raise
        except Exception as exc:
            raise RuntimeError(redact_text(f"Webhook drafter request failed: {exc}")) from exc

        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Webhook drafter must return a JSON object")
        parsed.setdefault("provider", self.provider_id)
        return DraftProposal.model_validate(parsed)

    def draft(self, request: dict[str, Any]) -> DraftProposal:
        return self._post({"mode": "draft", "request": request})

    def refine(self, proposal: dict[str, Any], feedback: str, context: dict[str, Any]) -> DraftProposal:
        return self._post({"mode": "refine", "proposal": proposal, "feedback": feedback, "context": context})


def _parse_allowed_hosts() -> set[str] | None:
    raw = os.environ.get("RR_DRAFTER_ALLOWED_HOSTS", "").strip()
    if not raw:
        return None
    hosts = {h.strip().lower() for h in raw.split(",") if h.strip()}
    return hosts or None


def load_drafter_config(knowledge_dir: Path | None = None) -> dict[str, Any]:
    """Load drafter provider configuration from RR_DRAFTER_CONFIG, .reality-rode/drafter.json, and env vars."""
    cfg: dict[str, Any] = {"default_provider": "mock", "providers": {}}

    candidates: list[Path] = []
    env_cfg = os.environ.get("RR_DRAFTER_CONFIG", "").strip()
    if env_cfg:
        candidates.append(Path(env_cfg))
    if knowledge_dir is not None:
        candidates.append(Path(knowledge_dir).resolve().parent / ".reality-rode" / "drafter.json")
    if knowledge_dir is None or not (Path(knowledge_dir).parent / "org.yaml").is_file():
        candidates.append(Path.cwd() / ".reality-rode" / "drafter.json")

    for path in candidates:
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if isinstance(loaded.get("providers"), dict):
                        cfg["providers"].update(loaded["providers"])
                    if loaded.get("default_provider"):
                        cfg["default_provider"] = str(loaded["default_provider"])
                break
            except Exception:
                break

    # Always provide mock backend
    cfg["providers"].setdefault("mock", {"adapter": "mock", "label": "Offline Mock Drafter"})

    # Env var overlays
    openai_url = os.environ.get("RR_DRAFTER_OPENAI_BASE_URL", "").strip()
    openai_model = os.environ.get("RR_DRAFTER_OPENAI_MODEL", "").strip()
    openai_key_env = os.environ.get("RR_DRAFTER_OPENAI_API_KEY_ENV", "OPENAI_API_KEY").strip()
    if openai_url and openai_model:
        cfg["providers"]["openai"] = {
            "adapter": "openai",
            "label": f"OpenAI-Compatible ({openai_model})",
            "base_url": openai_url,
            "model": openai_model,
            "api_key_env": openai_key_env,
        }

    webhook_url = os.environ.get("RR_DRAFTER_WEBHOOK_URL", "").strip()
    if webhook_url:
        cfg["providers"]["webhook"] = {
            "adapter": "webhook",
            "label": "Custom Webhook Drafter",
            "url": webhook_url,
            "auth_env": os.environ.get("RR_DRAFTER_WEBHOOK_AUTH_ENV", "").strip() or None,
        }

    cli_argv_raw = os.environ.get("RR_DRAFTER_CLI_ARGV", "").strip()
    if cli_argv_raw:
        try:
            parsed_argv = json.loads(cli_argv_raw)
            if isinstance(parsed_argv, list) and parsed_argv:
                cfg["providers"]["cli"] = {
                    "adapter": "cli",
                    "label": "Local CLI Drafter",
                    "argv": [str(a) for a in parsed_argv],
                }
        except Exception:
            pass

    env_default = os.environ.get("RR_DRAFTER_DEFAULT_PROVIDER", "").strip()
    if env_default:
        cfg["default_provider"] = env_default
    return cfg


def list_providers(knowledge_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return sanitized provider descriptors (never exposes secret values)."""
    cfg = load_drafter_config(knowledge_dir)
    default_id = str(cfg.get("default_provider") or "mock")
    rows: list[dict[str, Any]] = []
    for pid, spec in sorted((cfg.get("providers") or {}).items()):
        if not isinstance(spec, dict):
            continue
        adapter = str(spec.get("adapter") or "mock")
        available = True
        api_key_env = spec.get("api_key_env")
        if adapter == "openai":
            env_name = str(api_key_env or "OPENAI_API_KEY")
            available = bool(os.environ.get(env_name, "").strip()) and bool(spec.get("base_url")) and bool(spec.get("model"))
            api_key_env = env_name
        elif adapter == "webhook":
            available = bool(spec.get("url"))
        elif adapter == "cli":
            argv = spec.get("argv")
            available = isinstance(argv, list) and len(argv) > 0
        rows.append(
            {
                "id": pid,
                "adapter": adapter,
                "label": str(spec.get("label") or pid),
                "available": available,
                "is_default": pid == default_id,
                "model": spec.get("model"),
                "api_key_env": api_key_env,
            }
        )
    return rows


def get_backend(provider_id: str | None = None, knowledge_dir: Path | None = None) -> DrafterBackend:
    cfg = load_drafter_config(knowledge_dir)
    pid = provider_id or str(cfg.get("default_provider") or "mock")
    spec = (cfg.get("providers") or {}).get(pid)
    if not isinstance(spec, dict):
        raise ValueError(f"Unknown drafter provider: {pid!r}")
    adapter = str(spec.get("adapter") or "mock")
    if adapter == "mock":
        return MockDrafterAdapter(provider_id=pid)
    if adapter == "cli":
        return CLIDrafterAdapter(provider_id=pid, argv=list(spec.get("argv") or []))
    if adapter == "openai":
        return OpenAICompatibleDrafterAdapter(
            provider_id=pid,
            base_url=str(spec["base_url"]),
            model=str(spec["model"]),
            api_key_env=str(spec.get("api_key_env") or "OPENAI_API_KEY"),
        )
    if adapter == "webhook":
        return WebhookDrafterAdapter(
            provider_id=pid,
            url=str(spec["url"]),
            auth_env=spec.get("auth_env"),
            allowed_hosts=_parse_allowed_hosts(),
        )
    raise ValueError(f"Unsupported drafter adapter {adapter!r}")


def _build_read_only_context(knowledge_dir: Path) -> dict[str, Any]:
    docs = discover_active_docs(knowledge_dir)
    return {
        "roles": [d["id"] for d in docs if d.get("type") == "role"],
        "policies": [d["id"] for d in docs if d.get("type") == "policy"],
        "workflows": [d["id"] for d in docs if d.get("type") == "workflow"],
    }


def _read_stdin_json() -> dict[str, Any]:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("JSON stdin payload must be an object")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.drafter")
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--org", default=None)
    parser.add_argument("--knowledge-dir", type=Path, default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("providers")
    p_draft = sub.add_parser("draft")
    p_draft.add_argument("--provider", default=None)
    p_refine = sub.add_parser("refine")
    p_refine.add_argument("--provider", default=None)

    args = parser.parse_args(argv)
    try:
        from .org_context import resolve_org
        from .org_resolver import find_code_root, select_org
        org = resolve_org(args.repo or find_code_root(), select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org"))
        if org.org_id != "default" and args.knowledge_dir is not None:
            raise ValueError("Organization path overrides are not allowed")
        kdir = args.knowledge_dir or org.knowledge_dir
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1

    try:
        if args.cmd == "providers":
            out: dict[str, Any] = {"ok": True, "providers": list_providers(kdir)}
        elif args.cmd == "draft":
            payload = _read_stdin_json()
            pid = args.provider or payload.get("provider")
            backend = get_backend(pid, kdir)
            req = dict(payload)
            req.setdefault("context", _build_read_only_context(kdir))
            draft = backend.draft(req)
            out = {"ok": True, "draft": draft.model_dump()}
        elif args.cmd == "refine":
            payload = _read_stdin_json()
            pid = args.provider or payload.get("provider")
            backend = get_backend(pid, kdir)
            ctx = dict(payload.get("context") or _build_read_only_context(kdir))
            refined = backend.refine(dict(payload["proposal"]), str(payload["feedback"]), ctx)
            out = {"ok": True, "draft": refined.model_dump()}
        else:
            return 2
    except Exception as exc:
        print(json.dumps(redact_obj({"ok": False, "error": str(exc)})))
        return 1

    print(json.dumps(redact_obj(out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
