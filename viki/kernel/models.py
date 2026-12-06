"""Typed objects crossing the VIKI policy boundary."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BeforeValidator

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DataClass(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    PRIVATE = "private"
    SECRET = "secret"
    CREDENTIAL = "credential"


class UserMode(StrEnum):
    OBSERVE = "observe"
    EDIT_WORKSPACE = "edit_workspace"
    COMMUNICATE = "communicate"


class CapabilityName(StrEnum):
    BROWSER_OPEN_URL = "browser.open_url"
    BROWSER_SEARCH = "browser.search"
    APPLICATION_LAUNCH = "application.launch"
    SYSTEM_GET_STATUS = "system.get_status"
    SYSTEM_GET_STORAGE = "system.get_storage"
    FILESYSTEM_LIST_WORKSPACE = "filesystem.list_workspace"
    FILESYSTEM_READ_FILE = "filesystem.read_file"
    FILESYSTEM_SEARCH = "filesystem.search"
    FILESYSTEM_OPEN_FILE = "filesystem.open_file"
    FILESYSTEM_STAT = "filesystem.stat"
    FILESYSTEM_WRITE_FILE = "filesystem.write_file"
    DEVELOPER_GIT_STATUS = "developer.git_status"
    DEVELOPER_RUN_TESTS = "developer.run_tests"


class PolicyDecision(StrEnum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    STRONG_CONFIRM = "strong_confirm"
    BLOCK = "block"
    DENY = "deny"


class GetStatusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ListWorkspaceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = ""


class ReadFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    max_bytes: int = Field(default=65_536, ge=1, le=10_485_760)


class SearchWorkspaceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(min_length=1, max_length=128)
    path: str = ""


class StatPathArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1, max_length=1024)


class OpenFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1, max_length=1024)


class OpenUrlArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlsplit(value.strip())
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("URL must be an http(s) URL without credentials")
        try:
            parsed.port  # noqa: B018 - property access validates malformed ports
        except ValueError as exc:
            raise ValueError("URL contains an invalid port") from exc
        return value.strip()


class BrowserSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(min_length=1, max_length=512)

def _norm_app(v):
    if not isinstance(v, str):
        return v
    v = v.strip().lower().removesuffix(".exe")
    for a, b in (("google ", ""), ("visual studio code", "vscode"), ("vs code", "vscode")):
        v = v.replace(a, b)
    return v.strip()


class ApplicationLaunchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    app_id: Annotated[Literal["chrome", "vscode", "notepad", "vlc"], BeforeValidator(_norm_app)]


class WriteFileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    content: str
    overwrite: bool = True


class RunTestsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    suite: str = Field(default="unit", pattern=r"^(unit|integration|contract|missions)$")
    path: str | None = None
    timeout_s: int = Field(default=300, ge=1, le=1800)


@dataclass(frozen=True, slots=True)
class Identity:
    identity_id: str
    kind: str = "agent"


@dataclass(frozen=True, slots=True)
class Workspace:
    workspace_id: str
    root: str


@dataclass(frozen=True, slots=True)
class TaskContext:
    identity: Identity
    workspace: Workspace | None
    input_data_class: DataClass
    mode: UserMode


def canonical_json(value: Any) -> str:
    """Serialize JSON deterministically for authorization binding."""

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def digest_invocation(
    *,
    capability: str,
    identity_id: str,
    workspace_id: str | None,
    args: BaseModel,
) -> str:
    payload = {
        "args": args.model_dump(mode="json"),
        "capability": capability,
        "identity_id": identity_id,
        "workspace_id": workspace_id,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ObjectBinding:
    """Concrete filesystem object facts bound into an authorization token."""

    kind: str
    st_dev: int
    st_ino: int
    size: int
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class Invocation:
    capability: CapabilityName
    identity_id: str
    workspace_id: str | None
    args: BaseModel
    input_data_class: DataClass
    object_binding: ObjectBinding | None = None

    @property
    def args_digest(self) -> str:
        return digest_invocation(
            capability=self.capability.value,
            identity_id=self.identity_id,
            workspace_id=self.workspace_id,
            args=self.args,
        )


@dataclass(frozen=True, slots=True)
class InvocationToken:
    payload_b64: str
    signature_b64: str

    @classmethod
    def issue(
        cls,
        *,
        secret: bytes,
        invocation: Invocation,
        policy_revision: str,
        entitlement_revision: str,
        expires_at: float,
        confirmation_id: str | None,
    ) -> "InvocationToken":
        payload = {
            "args_digest": invocation.args_digest,
            "capability": invocation.capability.value,
            "confirmation_id": confirmation_id,
            "expires_at": expires_at,
            "identity_id": invocation.identity_id,
            "input_data_class": invocation.input_data_class.value,
            "policy_revision": policy_revision,
            "entitlement_revision": entitlement_revision,
            "workspace_id": invocation.workspace_id,
            "object_binding": (
                {
                    "kind": invocation.object_binding.kind,
                    "st_dev": invocation.object_binding.st_dev,
                    "st_ino": invocation.object_binding.st_ino,
                    "size": invocation.object_binding.size,
                    "sha256": invocation.object_binding.sha256,
                }
                if invocation.object_binding is not None
                else None
            ),
        }
        raw = canonical_json(payload).encode("utf-8")
        encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        signature = hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).digest()
        signature_b64 = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
        return cls(payload_b64=encoded, signature_b64=signature_b64)

    def verify(
        self,
        *,
        secret: bytes,
        invocation: Invocation,
        policy_revision: str,
        entitlement_revision: str,
        confirmation_id: str | None,
        now: float | None = None,
    ) -> None:
        expected = hmac.new(
            secret,
            self.payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual = base64.urlsafe_b64decode(self.signature_b64 + "===")
        if not hmac.compare_digest(expected, actual):
            raise PermissionError("invalid invocation token signature")

        raw = base64.urlsafe_b64decode(self.payload_b64 + "===")
        payload = json.loads(raw.decode("utf-8"))
        current_time = time.time() if now is None else now

        if current_time >= float(payload["expires_at"]):
            raise PermissionError("invocation token expired")
        if payload["policy_revision"] != policy_revision:
            raise PermissionError("invocation token policy revision is stale")
        if payload.get("entitlement_revision") != entitlement_revision:
            raise PermissionError("invocation token entitlement revision is stale")
        if payload["confirmation_id"] != confirmation_id:
            raise PermissionError("confirmation binding mismatch")
        if payload["capability"] != invocation.capability.value:
            raise PermissionError("capability binding mismatch")
        if payload["identity_id"] != invocation.identity_id:
            raise PermissionError("identity binding mismatch")
        if payload["workspace_id"] != invocation.workspace_id:
            raise PermissionError("workspace binding mismatch")
        if payload["input_data_class"] != invocation.input_data_class.value:
            raise PermissionError("data-class binding mismatch")
        expected_binding = (
            {
                "kind": invocation.object_binding.kind,
                "st_dev": invocation.object_binding.st_dev,
                "st_ino": invocation.object_binding.st_ino,
                "size": invocation.object_binding.size,
                "sha256": invocation.object_binding.sha256,
            }
            if invocation.object_binding is not None
            else None
        )
        if payload.get("object_binding") != expected_binding:
            raise PermissionError("object binding mismatch")
        if payload["args_digest"] != invocation.args_digest:
            raise PermissionError("canonical argument binding mismatch")

