from __future__ import annotations

import pytest

from viki.kernel.immutable import deep_freeze
from viki.kernel.models import (
    CapabilityName,
    DataClass,
    Identity,
    Invocation,
    ReadFileArgs,
    TaskContext,
    UserMode,
    Workspace,
    WriteFileArgs,
)
from viki.kernel.policy import PolicyEngine, PolicySnapshot
from viki.kernel.registry import build_default_registry


def context(mode: UserMode = UserMode.OBSERVE) -> TaskContext:
    return TaskContext(
        identity=Identity("viki-agent"),
        workspace=Workspace("ws-1", r"C:\workspace"),
        input_data_class=DataClass.PRIVATE,
        mode=mode,
    )


def test_projection_is_task_scoped() -> None:
    engine = PolicyEngine(build_default_registry())

    observe = {item.name for item in engine.project(context())}
    edit = {item.name for item in engine.project(context(UserMode.EDIT_WORKSPACE))}

    assert CapabilityName.SYSTEM_GET_STATUS in observe
    assert CapabilityName.FILESYSTEM_READ_FILE in observe
    assert CapabilityName.FILESYSTEM_WRITE_FILE not in observe
    assert CapabilityName.DEVELOPER_RUN_TESTS not in observe
    assert CapabilityName.FILESYSTEM_WRITE_FILE in edit
    assert CapabilityName.DEVELOPER_RUN_TESTS in edit


def test_write_requires_confirmation() -> None:
    engine = PolicyEngine(build_default_registry())
    inv = Invocation(
        capability=CapabilityName.FILESYSTEM_WRITE_FILE,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args=WriteFileArgs(path="a.txt", content="hello"),
        input_data_class=DataClass.PRIVATE,
    )

    decision, token = engine.authorize(ctx=context(UserMode.EDIT_WORKSPACE), invocation=inv)
    assert decision.value == "confirm"
    assert token is None

    decision, token = engine.authorize(
        ctx=context(UserMode.EDIT_WORKSPACE),
        invocation=inv,
        confirmation_id="confirm-1",
    )
    assert decision.value == "confirm"
    assert token is not None


def test_descriptor_carries_explicit_family_and_policy_metadata() -> None:
    registry = build_default_registry()
    descriptor = registry.get(CapabilityName.FILESYSTEM_SEARCH)
    assert descriptor.family == "filesystem"
    assert descriptor.policy_category == "read_only"
    assert descriptor.executor == "filesystem.search"
    assert descriptor.default_decision.value == "allow"


def test_argument_mutation_cannot_reuse_token() -> None:
    engine = PolicyEngine(build_default_registry())
    original = ReadFileArgs(path="a.txt")
    inv = Invocation(
        capability=CapabilityName.FILESYSTEM_READ_FILE,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args=original,
        input_data_class=DataClass.PRIVATE,
    )
    decision, token = engine.authorize(ctx=context(), invocation=inv)
    assert decision.value == "allow"
    assert token is not None

    mutated = Invocation(
        capability=inv.capability,
        identity_id=inv.identity_id,
        workspace_id=inv.workspace_id,
        args=ReadFileArgs(path="b.txt"),
        input_data_class=inv.input_data_class,
    )
    with pytest.raises(PermissionError, match="canonical argument"):
        engine.verify_token(ctx=context(), invocation=mutated, token=token)


def test_identity_binding_cannot_be_swapped() -> None:
    engine = PolicyEngine(build_default_registry())
    inv = Invocation(
        capability=CapabilityName.FILESYSTEM_READ_FILE,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args=ReadFileArgs(path="a.txt"),
        input_data_class=DataClass.PRIVATE,
    )
    _, token = engine.authorize(ctx=context(), invocation=inv)
    assert token is not None

    swapped = Invocation(
        capability=inv.capability,
        identity_id="other-agent",
        workspace_id=inv.workspace_id,
        args=inv.args,
        input_data_class=inv.input_data_class,
    )
    with pytest.raises(PermissionError, match="identity"):
        engine.verify_token(ctx=context(), invocation=swapped, token=token)


def test_policy_revision_invalidates_old_token() -> None:
    registry = build_default_registry()
    engine = PolicyEngine(registry, PolicySnapshot.create("rev-1"))
    inv = Invocation(
        capability=CapabilityName.FILESYSTEM_READ_FILE,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args=ReadFileArgs(path="a.txt"),
        input_data_class=DataClass.PRIVATE,
    )
    _, token = engine.authorize(ctx=context(), invocation=inv)
    assert token is not None

    engine.snapshot = PolicySnapshot(secret=engine.snapshot.secret, revision="rev-2")
    with pytest.raises(PermissionError, match="policy revision"):
        engine.verify_token(ctx=context(), invocation=inv, token=token)


def test_token_expiry_is_enforced() -> None:
    engine = PolicyEngine(build_default_registry())
    inv = Invocation(
        capability=CapabilityName.SYSTEM_GET_STATUS,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args={},  # type: ignore[arg-type]
        input_data_class=DataClass.PUBLIC,
    )
    # Build a valid status invocation through the registered argument model.
    descriptor = engine.registry.get(CapabilityName.SYSTEM_GET_STATUS)
    valid = Invocation(
        capability=inv.capability,
        identity_id=inv.identity_id,
        workspace_id=inv.workspace_id,
        args=descriptor.args_model(),
        input_data_class=inv.input_data_class,
    )
    _, token = engine.authorize(ctx=TaskContext(
        identity=Identity("viki-agent"),
        workspace=Workspace("ws-1", r"C:\workspace"),
        input_data_class=DataClass.PUBLIC,
        mode=UserMode.OBSERVE,
    ), invocation=valid, ttl_s=0.001)
    assert token is not None

    with pytest.raises(PermissionError, match="expired"):
        engine.verify_token(ctx=TaskContext(Identity("viki-agent"), Workspace("ws-1", r"C:\workspace"), DataClass.PUBLIC, UserMode.OBSERVE), invocation=valid, token=token, now=9999999999.0)


def test_deep_freeze_protects_nested_payloads() -> None:
    value = deep_freeze({"args": {"path": "a.txt", "tags": ["one", "two"]}})
    with pytest.raises(TypeError):
        value["args"]["path"] = "b.txt"  # type: ignore[index]
    assert tuple(value["args"]["tags"]) == ("one", "two")

