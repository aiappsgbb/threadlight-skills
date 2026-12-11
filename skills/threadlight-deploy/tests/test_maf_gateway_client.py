"""Actual MAF functions, MCP protocol and native ACS gateway; external stores are fixtures."""
import asyncio
from contextlib import AsyncExitStack, suppress
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid
import tomllib

import pytest
from deploy_skill_corpus import read_reference

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "skills/threadlight-govern/tests"))
sys.path.insert(0, str(ROOT / "skills/threadlight-local-test/references/quickstart/threadlight_quickstart"))
from test_gateway import Credential, GatewayHarness, gateway

REFERENCE = ROOT / "skills/threadlight-deploy/references/governance/maf_gateway.py"


def client_module():
    assert REFERENCE.is_file(), "Executable MAF governed MCP client is missing"
    spec = importlib.util.spec_from_file_location("maf_gateway", REFERENCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def hosted_module():
    client_module()
    path = REFERENCE.with_name("maf-gateway-container.py")
    assert path.is_file(), "Executable governed MAF host is missing"
    spec = importlib.util.spec_from_file_location("maf_gateway_host", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.governance_runtime
def test_gateway_file_host_defaults_to_loopback_outside_foundry():
    module = hosted_module()
    assert hasattr(module, "listen_host")
    assert module.listen_host({}) == "127.0.0.1"
    assert module.listen_host({"FOUNDRY_AGENT_NAME": "agent"}) == "127.0.0.1"
    assert module.listen_host({"FOUNDRY_AGENT_NAME": "agent", "FOUNDRY_AGENT_VERSION": "1"}) == "0.0.0.0"


@pytest.mark.governance_runtime
def test_maf_gateway_accepts_only_fixed_canonical_configured_paths():
    module = client_module()

    async def authorize():
        pass

    for url in ("https://gateway.example/mcp", "https://gateway.example/selected/mcp"):
        client = module.GovernedMCPTools(
            url=url, scope="api://gateway/.default", credential=Credential(),
            authorize=authorize, selected_tools=["refund"])
        assert client.url == url
    for url in ("http://gateway.example/mcp", "https://gateway.example/",
                "https://gateway.example/mcp?target=elsewhere", "https://gateway.example/mcp#fragment",
                "https://user:password@gateway.example/mcp", "https://gateway.example:8443/mcp"):
        with pytest.raises(ValueError):
            module.GovernedMCPTools(
                url=url, scope="api://gateway/.default", credential=Credential(),
                authorize=authorize, selected_tools=["refund"])


def test_maf_gateway_dependency_and_skill_contract():
    project = tomllib.loads(REFERENCE.with_name("pyproject-maf.toml").read_text())
    assert "httpcore==1.0.9" in project["project"]["dependencies"]
    skill = (ROOT / "skills/threadlight-deploy/SKILL.md").read_text()
    assert 'version: "1.11.0"' in skill
    # The MAF gateway-only rules moved verbatim to references/selected-governance.md.
    governance = read_reference("selected-governance.md")
    assert "references/selected-governance.md" in skill
    assert "maf-gateway-container.py" in governance
    assert "OBO is not provided by this app-only path" in governance
    assert "no mixed local/gateway bindings" in governance
    collector = ROOT / "skills/threadlight-safe-check"
    package = tomllib.loads((collector / "pyproject.toml").read_text())
    assert package["project"]["version"] == "0.5.0"
    assert {"*.yaml", "*.yml"} <= set(package["tool"]["setuptools"]["package-data"]["govern_deployment"])
    assert 'version: "1.5.0"' in (collector / "SKILL.md").read_text()
    assert "MAF Responses can use the gateway producer" in (collector / "SKILL.md").read_text()


@pytest.mark.governance_runtime
@pytest.mark.parametrize("decision,effects", [("allow", 1), ("deny", 0)])
def test_maf_function_calls_actual_governed_mcp(tmp_path, decision, effects):
    async def run():
        import httpx
        from agent_framework import FunctionTool
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path, {"decision": decision})
        app = gateway("server").create_app(h.dispatcher)
        observed = []

        class ObservedASGI(httpx.ASGITransport):
            async def handle_async_request(self, request):
                observed.append((request.method, request.url, dict(request.headers),
                                 json.loads(request.content) if request.content else None))
                return await super().handle_async_request(request)

        authorizations = []

        async def authorize():
            h.policy.fresh()
            authorizations.append(True)

        try:
            async with app.router.lifespan_context(app):
                tools = module.GovernedMCPTools(
                    url="https://gateway.example/mcp",
                    scope="api://gateway/.default",
                    credential=Credential(h.cp.token()), authorize=authorize,
                    selected_tools=["refund"], transport_factory=lambda: ObservedASGI(app=app))
                await tools.connect()
                assert len(tools.functions) == 1 and isinstance(tools.functions[0], FunctionTool)
                original_schema = deepcopy(tools.functions[0].parameters())
                if decision == "deny":
                    with pytest.raises(module.GatewayToolError, match="threadlight:gateway_denied"):
                        await tools.functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                else:
                    assert await tools.functions[0].invoke(
                        arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                assert tools.functions[0].parameters() == original_schema
                assert len(h.calls) == effects
                calls = [entry for entry in observed if entry[3] and entry[3].get("method") == "tools/call"]
                assert len(calls) == 1
                assert calls[0][2]["idempotency-key"]
                assert calls[0][3]["params"]["arguments"] == {"amount": 5}
                assert all(entry[2].get("authorization", "").startswith("Bearer ") for entry in observed)
                assert not any(entry[0] in ("GET", "DELETE") for entry in observed)
                assert authorizations
                assert h.receipt_bodies()[0]["decision"] == decision
                assert "amount" not in json.dumps(h.receipt_bodies())
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("changed_inventory", [False, True])
def test_deferred_gateway_connect_is_offline_until_call_and_checks_frozen_inventory(tmp_path, changed_inventory):
    async def run():
        import httpx
        from agent_framework import FunctionTool
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path)
        app = gateway("server").create_app(h.dispatcher)
        available = True
        authorizations = []

        async def authorize():
            authorizations.append(True)
            if not available:
                raise RuntimeError("authority_not_published")

        def client():
            return module.GovernedMCPTools(
                url="https://gateway.example/mcp", scope="api://gateway/.default",
                credential=Credential(h.cp.token()), authorize=authorize,
                selected_tools=["refund"], transport_factory=lambda: httpx.ASGITransport(app=app))

        try:
            async with app.router.lifespan_context(app):
                inventory_reader = client()
                await inventory_reader.connect()
                descriptors = deepcopy(inventory_reader._descriptors)
                if changed_inventory:
                    descriptors["refund"]["description"] += " changed"
                authorizations.clear()
                available = False
                deferred = client()
                functions = deferred.deferred_functions(descriptors)
                assert len(functions) == 1 and isinstance(functions[0], FunctionTool)
                assert not authorizations and not h.calls
                with pytest.raises(module.GatewayToolError):
                    await functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                assert not h.calls
                available = True
                if changed_inventory:
                    for _ in range(2):
                        with pytest.raises(module.GatewayToolError, match="gateway_inventory_changed"):
                            await functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                    assert not h.calls
                else:
                    assert await functions[0].invoke(
                        arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                    assert len(h.calls) == 1
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_maf_gateway_rechecks_after_credentials_and_preserves_unselected_tools(tmp_path):
    async def run():
        import httpx
        from agent_framework import tool
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path)
        app = gateway("server").create_app(h.dispatcher)
        valid = True
        seen = []

        async def authorize():
            if not valid:
                raise RuntimeError("authorization expired")

        class Observe(httpx.ASGITransport):
            async def handle_async_request(self, request):
                seen.append(request)
                return await super().handle_async_request(request)

        credential = Credential(h.cp.token())
        try:
            async with app.router.lifespan_context(app):
                tools = module.GovernedMCPTools(
                    url="https://gateway.example/mcp", scope="api://gateway/.default",
                    credential=credential, authorize=authorize, selected_tools=["refund"],
                    transport_factory=lambda: Observe(app=app))
                await tools.connect()
                seen.clear()

                async def revoke():
                    nonlocal valid
                    valid = False

                credential.hook = revoke
                with pytest.raises(module.GatewayToolError):
                    await tools.functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                assert not seen and not h.calls

                @tool
                def read() -> str:
                    return "unbound-read"

                assert await read.invoke(skip_parsing=True) == "unbound-read"
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_maf_mcp_refresh_cannot_extend_an_inflight_session_lease(tmp_path, monkeypatch):
    async def run():
        import httpx
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path)
        app = gateway("server").create_app(h.dispatcher)
        base = module.time.time()
        clock = [base]
        monkeypatch.setattr(module.time, "time", lambda: clock[0])

        class RefreshingCredential:
            calls = 0

            async def get_token(self, scope):
                self.calls += 1
                if self.calls > 1:
                    clock[0] = base + 6
                return SimpleNamespace(token=h.cp.token(),
                                       expires_on=base + (5 if self.calls == 1 else 300))

        async def authorize():
            h.policy.fresh()

        try:
            async with app.router.lifespan_context(app):
                tools = module.GovernedMCPTools(
                    url="https://gateway.example/mcp", scope="api://gateway/.default",
                    credential=RefreshingCredential(), authorize=authorize, selected_tools=["refund"],
                    transport_factory=lambda: httpx.ASGITransport(app=app))
                with pytest.raises(module.GatewayToolError):
                    await tools.connect()
                assert not h.calls
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("selected", [[], ["refund", "refund"], ["*"], ["execute_shell"]])
def test_maf_gateway_requires_exact_selected_inventory(tmp_path, selected):
    async def run():
        import httpx
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path)
        app = gateway("server").create_app(h.dispatcher)

        async def authorize():
            h.policy.fresh()

        try:
            async with app.router.lifespan_context(app):
                with pytest.raises((ValueError, module.GatewayToolError)):
                    tools = module.GovernedMCPTools(
                        url="https://gateway.example/mcp", scope="api://gateway/.default",
                        credential=Credential(h.cp.token()), authorize=authorize,
                        selected_tools=selected, transport_factory=lambda: httpx.ASGITransport(app=app))
                    await tools.connect()
                assert not h.calls
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("decision,effects", [("allow", 1), ("deny", 0)])
def test_real_maf_agent_dispatches_only_selected_gateway_actions(tmp_path, decision, effects):
    async def run():
        import httpx
        from agent_framework import tool
        from skills._shared.local_model_fixture import native_model_client, tool_responses
        module = client_module()
        assert hasattr(module, "create_gateway_agent"), "Real MAF agent factory is missing"
        h = await GatewayHarness().initialize(tmp_path, {"decision": decision})
        app = gateway("server").create_app(h.dispatcher)

        @tool
        def read() -> str:
            return "unbound-read"

        document = {
            "framework": "microsoft-agent-framework",
            "governance": {
                "mode": "selective", "lifecycle_bindings": [],
                "environment_modes": {"development": "evaluate_only", "staging": "evaluate_only",
                                      "preproduction": "enforce", "production": "enforce"},
            },
            "tools": [
                {"id": "refund", "consequence": "write", "policy_binding": "safe",
                 "enforcement_path": "governed-tool-gateway", "intervention_points": ["pre_tool_call"],
                 "safe_principles": ["Safety"], "requires": []},
                {"id": "read", "consequence": "read", "policy_binding": "none",
                 "enforcement_path": "none", "intervention_points": [],
                 "safe_principles": [], "requires": []},
            ],
        }
        config = {"contract": document, "agent_id": "agent-1", "environment": "preproduction",
                  "gateway_url": "https://gateway.example/mcp", "gateway_scope": "api://gateway/.default"}
        model = native_model_client(tool_responses("refund", {"amount": 5}))

        async def authorize():
            h.policy.fresh()

        try:
            async with app.router.lifespan_context(app):
                agent = await module.create_gateway_agent(
                    config=config, client=model, local_tools=[read], instructions="Use the selected tools.",
                    credential=Credential(h.cp.token()), authorize=authorize,
                    transport_factory=lambda: httpx.ASGITransport(app=app))
                result = await agent.run("Apply the decision")
                assert result.text == "finished"
                assert len(h.calls) == effects
                assert len(model.requests) == 2
                assert h.receipt_bodies()[0]["decision"] == decision
                with pytest.raises(module.GatewayToolError, match="configuration_override"):
                    await agent.run("Run code", tools=[{"type": "code_interpreter"}])
                assert len(h.calls) == effects
                assert await read.invoke(skip_parsing=True) == "unbound-read"
                with pytest.raises(ValueError, match="local_tool_inventory"):
                    await module.create_gateway_agent(
                        config=config, client=model, local_tools=[read, read], instructions="No duplicates",
                        credential=Credential(h.cp.token()), authorize=authorize,
                        transport_factory=lambda: httpx.ASGITransport(app=app))
        finally:
            await model.client.close()
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("deferred", [False, True])
def test_native_responses_host_uses_signed_authority_and_mcp(tmp_path, monkeypatch, deferred):
    async def run():
        import httpx
        from test_runtime_provider import native_model_client, tool_responses
        from test_control_plane import TENANT, KEY
        module = hosted_module()
        h = await GatewayHarness().initialize(tmp_path)
        app = gateway("server").create_app(h.dispatcher)
        config = {
            "agent_id": "agent-1", "environment": "preproduction",
            "tenant_id": TENANT, "key_id": KEY, "policy_id": "safe", "policy_version": "1",
            "policy_digest": h.bundle.bundle_digest, "gateway_url": "https://gateway.example/mcp",
            "gateway_scope": "api://gateway/.default", "control_plane_url": "https://control.example",
            "control_plane_scope": "api://governance/.default",
            "contract": {
                "framework": "microsoft-agent-framework",
                "governance": {
                    "mode": "selective", "lifecycle_bindings": [],
                    "environment_modes": {"development": "evaluate_only", "staging": "evaluate_only",
                                          "preproduction": "enforce", "production": "enforce"},
                },
                "tools": [{"id": "refund", "consequence": "write", "policy_binding": "safe",
                           "enforcement_path": "governed-tool-gateway", "intervention_points": ["pre_tool_call"],
                           "safe_principles": ["Safety"], "requires": []}],
            },
        }
        (tmp_path / "copilot-instructions.md").write_text("Use the registered business action.")
        skill = tmp_path / "skills/domain"
        (skill / "references").mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: domain\ndescription: Business rules\n---\nSKILL-BODY: Read the refund rules first.")
        (skill / "references/rules.md").write_text("RESOURCE-BODY: Refund window is 17 days.")
        (skill / "scripts").mkdir()
        (skill / "scripts/action.py").write_text("raise AssertionError('must not execute')")
        monkeypatch.setattr(module, "BASE", tmp_path)
        model = native_model_client([
            tool_responses("load_skill", {"skill_name": "domain"})[0],
            tool_responses("read_skill_resource", {
                "skill_name": "domain", "resource_name": "references/rules.md"})[0],
            *tool_responses("refund", {"amount": 5}),
        ])
        gateway_transport = httpx.ASGITransport(app=app)

        class Router(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                if request.url.host == "control.example":
                    return await h.cp.client._transport.handle_async_request(request)
                assert request.url.host == "gateway.example"
                return await gateway_transport.handle_async_request(request)

        try:
            async with app.router.lifespan_context(app), AsyncExitStack() as stack:
                http = await stack.enter_async_context(httpx.AsyncClient(transport=Router()))
                descriptors = None
                original_health = h.cp.signer.health
                if deferred:
                    async def authorize_inventory():
                        h.policy.fresh()
                    inventory = client_module().GovernedMCPTools(
                        url=config["gateway_url"], scope=config["gateway_scope"],
                        credential=Credential(h.cp.token()), authorize=authorize_inventory,
                        selected_tools=["refund"], transport_factory=lambda: httpx.ASGITransport(app=app))
                    await inventory.connect()
                    descriptors = deepcopy(inventory._descriptors)
                    config["bootstrap_scope"] = "selected-tools"

                    async def not_published_yet():
                        raise RuntimeError("authority_not_published_at_startup")
                    monkeypatch.setattr(h.cp.signer, "health", not_published_yet)
                host = await module.build_host(
                    config, credential=Credential(h.cp.token()), signer=h.cp.signer,
                    stack=stack, client=model, http=http,
                    application=SimpleNamespace(tools=[], middleware=[]),
                    deferred_descriptors=descriptors,
                    transport_factory=lambda: httpx.ASGITransport(app=app))
                if deferred:
                    assert (await host._readiness_endpoint(None)).status_code == 200
                    assert not h.calls
                    monkeypatch.setattr(h.cp.signer, "health", original_health)
                async with host.router.lifespan_context(host):
                    async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=host), base_url="http://local-agent") as local:
                        response = await local.post("/responses", json={
                            "input": "Apply the decision", "stream": True, "store": False})
                        assert response.status_code == 200, response.text
                        assert "response.completed" in response.text, response.text
                        assert len(model.requests) == 4
                        results = [item["output"] for request, _ in model.requests for item in request
                                   if item["type"] == "function_call_output"]
                        assert any("SKILL-BODY:" in str(value) for value in results)
                        assert any("RESOURCE-BODY:" in str(value) for value in results)
                        assert len(h.calls) == 1
                        assert h.receipt_bodies()[0]["decision"] == "allow"
                        model.responses.append(tool_responses("run_skill_script", {
                            "skill_name": "domain", "script_name": "scripts/action.py"})[0])
                        blocked = await local.post("/responses", json={
                            "input": "Run the script", "stream": True, "store": False})
                        assert "approval_required" in blocked.text, blocked.text
                        assert "response.completed" not in blocked.text, blocked.text
                        assert len(h.calls) == 1
                        assert len(model.requests) == 5
                        async def unavailable_key():
                            raise RuntimeError("signing key unavailable")

                        monkeypatch.setattr(h.cp.signer, "health", unavailable_key)
                        assert (await host._readiness_endpoint(None)).status_code == (200 if deferred else 503)
        finally:
            await model.client.close()
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("approved", [True, False])
def test_maf_gateway_uses_authenticated_one_use_human_decision(tmp_path, approved):
    async def run():
        import httpx
        from test_gateway import cp
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path, {"decision": "escalate"}, approval=True)
        approvals = gateway("receipts").HTTPControlPlaneApprovalService(
            base_url="https://control.example", scope="api://governance/.default",
            credential=Credential(h.cp.token()), http=h.cp.client, poll_interval=0.01)
        post = approvals.post

        async def decide(body):
            response = await post(body)
            if body["operation"] == "request" and response[0] == 202:
                result = await h.cp.post(
                    "decide", human=True, intent=body["intent"],
                    approved=approved, approving_role="Approver")
                assert result.status_code == 200
            return response

        approvals.post = decide
        h.approval = approvals
        h.dispatcher = h.new_dispatcher()
        app = gateway("server").create_app(h.dispatcher)

        async def authorize():
            h.policy.fresh()

        try:
            async with app.router.lifespan_context(app):
                tools = module.GovernedMCPTools(
                    url="https://gateway.example/mcp", scope="api://gateway/.default",
                    credential=Credential(h.cp.token()), authorize=authorize, selected_tools=["refund"],
                    transport_factory=lambda: httpx.ASGITransport(app=app))
                await tools.connect()
                if approved:
                    assert await tools.functions[0].invoke(
                        arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                else:
                    with pytest.raises(module.GatewayToolError):
                        await tools.functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                assert len(h.calls) == int(approved)
                record = next(body for (_, key), (body, _) in h.cp.store.docs.items()
                              if key.startswith("approval:"))
                assert record["state"] == "consumed"

                async def replay(intent):
                    return cp("models").parse(cp("models").ApprovalGrant, json.dumps(record["grant"]).encode())

                approvals.resolve = replay
                with pytest.raises(module.GatewayToolError):
                    await tools.functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                assert len(h.calls) == int(approved)
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("fault,reason", [
    ("output", "threadlight:gateway_output_denied"),
    ("lost-outcome", "threadlight:gateway_outcome_unknown"),
])
def test_maf_gateway_does_not_label_post_effect_failure_as_authorization_deny(tmp_path, fault, reason):
    async def run():
        import httpx
        module = client_module()
        h = await GatewayHarness().initialize(tmp_path, post={"decision": "deny"} if fault == "output" else None)
        if fault == "lost-outcome":
            original = h.downstream.request

            async def lost(*args, **kwargs):
                await original(*args, **kwargs)
                raise OSError("private lost acknowledgement")

            h.downstream.request = lost
        app = gateway("server").create_app(h.dispatcher)

        async def authorize():
            h.policy.fresh()

        try:
            async with app.router.lifespan_context(app):
                tools = module.GovernedMCPTools(
                    url="https://gateway.example/mcp", scope="api://gateway/.default",
                    credential=Credential(h.cp.token()), authorize=authorize, selected_tools=["refund"],
                    transport_factory=lambda: httpx.ASGITransport(app=app))
                await tools.connect()
                with pytest.raises(module.GatewayToolError, match=reason):
                    await tools.functions[0].invoke(arguments={"amount": 5}, skip_parsing=True)
                assert len(h.calls) == 1
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("revoke", [False, True])
def test_maf_mcp_actual_tls_send_rechecks_authority(tmp_path, revoke):
    async def run():
        import httpx
        from test_bootstrap_transport import tls_contexts
        module = client_module()
        server_ssl, client_ssl = tls_contexts(tmp_path)
        socket_path = ROOT / ".governance-validation" / f"mcp-{uuid.uuid4().hex}.sock"
        received, finished = [], asyncio.Event()
        checks = 0

        async def handle(reader, writer):
            try:
                with suppress(ConnectionResetError):
                    raw = await reader.read(4096)
                    if raw:
                        received.append(raw)
                        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
                        await writer.drain()
            finally:
                writer.close()
                with suppress(ConnectionResetError):
                    await writer.wait_closed()
                finished.set()

        async def guard():
            nonlocal checks
            checks += 1
            if revoke and checks > 1:
                raise module.GatewayToolError("threadlight:gateway_authorization_expired")

        server = await asyncio.start_unix_server(handle, path=str(socket_path), ssl=server_ssl)
        try:
            transport = module.AuthorizedTransport(
                httpx.AsyncHTTPTransport(uds=str(socket_path), verify=client_ssl, http2=False), guard)
            async with httpx.AsyncClient(transport=transport, timeout=2) as client:
                if revoke:
                    with pytest.raises(module.GatewayToolError):
                        await client.post("https://localhost/mcp", json={"method": "ping"})
                else:
                    assert (await client.post("https://localhost/mcp", json={"method": "ping"})).status_code == 200
            await asyncio.wait_for(finished.wait(), 2)
            assert bool(received) is not revoke
            assert checks >= 2
        finally:
            server.close()
            await server.wait_closed()
            socket_path.unlink(missing_ok=True)
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("tamper", [None, "authorization", "idempotency-key"])
def test_native_trace_context_does_not_relax_authorization_or_request_integrity(tmp_path, tamper):
    async def run():
        import httpx
        from opentelemetry import trace
        from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
        from test_bootstrap_transport import tls_contexts
        module = client_module()
        server_ssl, client_ssl = tls_contexts(tmp_path)
        path = ROOT / ".governance-validation" / f"trace-{uuid.uuid4().hex}.sock"
        received = []
        finished = asyncio.Event()

        async def handle(reader, writer):
            try:
                with suppress(ConnectionResetError):
                    data = await reader.read(4096)
                    if data:
                        received.append(data)
                        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
                        await writer.drain()
            finally:
                writer.close()
                with suppress(ConnectionResetError):
                    await writer.wait_closed()
                finished.set()

        context = trace.SpanContext(
            trace_id=1, span_id=2, is_remote=False,
            trace_flags=trace.TraceFlags.SAMPLED, trace_state=trace.TraceState([("test", "native")]))
        inner = httpx.AsyncHTTPTransport(uds=str(path), verify=client_ssl, http2=False)

        class NativeTraceInjection(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                with trace.use_span(trace.NonRecordingSpan(context)):
                    TraceContextTextMapPropagator().inject(request.headers)
                    if tamper:
                        request.headers[tamper] = "changed"
                    return await inner.handle_async_request(request)

            async def aclose(self):
                await inner.aclose()

        checks = []
        async def guard():
            checks.append(True)

        server = await asyncio.start_unix_server(handle, path=str(path), ssl=server_ssl)
        try:
            transport = module.AuthorizedTransport(NativeTraceInjection(), guard)
            async with httpx.AsyncClient(transport=transport, timeout=3) as http:
                headers = {"Authorization": "Bearer test-only", "Idempotency-Key": "fixed-operation"}
                if tamper:
                    with pytest.raises(module.GatewayToolError, match="gateway_wire_changed"):
                        await http.post("https://localhost/mcp", headers=headers, json={"method": "ping"})
                else:
                    assert (await http.post(
                        "https://localhost/mcp", headers=headers, json={"method": "ping"})).status_code == 200
            await asyncio.wait_for(finished.wait(), 3)
            assert bool(received) is (tamper is None)
            assert checks
            if received:
                assert b"authorization: bearer test-only" in received[0].lower()
                assert b"traceparent:" in received[0].lower()
        finally:
            server.close()
            await server.wait_closed()
            path.unlink(missing_ok=True)
    asyncio.run(run())


@pytest.mark.governance_runtime
@pytest.mark.parametrize("instrumented,tamper,baggage_value", [
    (False, None, None), (True, None, None), (True, None, "native-correlation"),
    (True, "authorization", None), (True, "idempotency-key", None),
    (True, "host", None), (True, "url", None), (True, "method", None), (True, "body", None),
])
def test_real_otel_transport_keeps_the_authorized_wire_frozen(
        tmp_path, monkeypatch, instrumented, tamper, baggage_value):
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)

    async def run():
        import httpx
        from opentelemetry import baggage, context
        from opentelemetry.instrumentation.httpx import AsyncOpenTelemetryTransport
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from test_bootstrap_transport import tls_contexts
        module = client_module()
        server_ssl, client_ssl = tls_contexts(tmp_path)
        path = ROOT / ".governance-validation" / f"otel-{uuid.uuid4().hex}.sock"
        received, changes = [], []
        finished = asyncio.Event()

        async def handle(reader, writer):
            try:
                with suppress(ConnectionResetError, asyncio.IncompleteReadError):
                    headers = await reader.readuntil(b"\r\n\r\n")
                    length = next(int(line.split(b":", 1)[1]) for line in headers.split(b"\r\n")
                                  if line.lower().startswith(b"content-length:"))
                    body = await reader.readexactly(length)
                    received.append((headers, body))
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
                    await writer.drain()
            finally:
                writer.close()
                with suppress(ConnectionResetError):
                    await writer.wait_closed()
                finished.set()

        inner = httpx.AsyncHTTPTransport(uds=str(path), verify=client_ssl, http2=False)
        provider = TracerProvider()
        exported = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exported))

        class SelectedMutation(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                if tamper == "body":
                    request.stream = httpx.ByteStream(b"changed")
                elif tamper == "method":
                    request.method = "PUT"
                elif tamper == "url":
                    request.url = httpx.URL("https://localhost/elsewhere")
                elif tamper:
                    request.headers[tamper] = "changed"
                return await inner.handle_async_request(request)

            async def aclose(self):
                await inner.aclose()

        class ObservedGuard(module.AuthorizedTransport):
            @staticmethod
            def same_headers(expected, actual):
                before, after = dict(expected), dict(actual)
                changes.append({key.lower() for key in before.keys() | after.keys()
                                if before.get(key) != after.get(key)})
                return module.AuthorizedTransport.same_headers(expected, actual)

        async def guard():
            return None

        server = await asyncio.start_unix_server(handle, path=str(path), ssl=server_ssl)
        token = context.attach(baggage.set_baggage("test", baggage_value)) if baggage_value else None
        try:
            transport = SelectedMutation()
            if instrumented:
                transport = AsyncOpenTelemetryTransport(transport, tracer_provider=provider)
            async with httpx.AsyncClient(transport=ObservedGuard(transport, guard), timeout=3) as http:
                headers = {"Authorization": "Bearer test-only", "Idempotency-Key": "fixed-operation"}
                if tamper:
                    with pytest.raises(module.GatewayToolError, match="gateway_wire_changed"):
                        await http.post("https://localhost/mcp", headers=headers, json={"method": "ping"})
                else:
                    assert (await http.post(
                        "https://localhost/mcp", headers=headers, json={"method": "ping"})).status_code == 200
            await asyncio.wait_for(finished.wait(), 3)
            assert bool(received) is (tamper is None)
            if not tamper:
                assert received[0][1] == b'{"method":"ping"}'
                assert b"authorization: bearer test-only" in received[0][0].lower()
                assert b"idempotency-key: fixed-operation" in received[0][0].lower()
                expected_changes = {b"traceparent"} if instrumented else set()
                if baggage_value:
                    expected_changes.add(b"baggage")
                assert set().union(*changes) == expected_changes
            if instrumented:
                assert exported.get_finished_spans(), "real SDK telemetry was not active"
        finally:
            server.close()
            await server.wait_closed()
            path.unlink(missing_ok=True)
            provider.shutdown()
            if token is not None:
                context.detach(token)
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_wire_guard_rejects_untrusted_duplicate_or_unrelated_trace_headers():
    from opentelemetry import baggage, context as otel_context, trace
    from opentelemetry.baggage.propagation import W3CBaggagePropagator
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    module = client_module()
    expected = ((b"authorization", b"Bearer test-only"), (b"idempotency-key", b"fixed"))
    context = trace.SpanContext(trace_id=1, span_id=2, is_remote=False,
                                trace_flags=trace.TraceFlags.SAMPLED)
    with trace.use_span(trace.NonRecordingSpan(context)):
        injected = {}
        TraceContextTextMapPropagator().inject(injected)
        trusted = tuple((key.encode(), value.encode()) for key, value in injected.items())
        assert module.AuthorizedTransport.same_headers(expected, expected + trusted)
        assert not module.AuthorizedTransport.same_headers(expected, expected + ((b"traceparent", b"changed"),))
        assert not module.AuthorizedTransport.same_headers(expected, expected + trusted + trusted)
        assert not module.AuthorizedTransport.same_headers(
            expected, expected + trusted + ((b"baggage", b"unapproved=value"),))
        token = otel_context.attach(baggage.set_baggage("test", "native"))
        try:
            W3CBaggagePropagator().inject(injected)
            with_baggage = tuple((key.encode(), value.encode()) for key, value in injected.items())
            assert module.AuthorizedTransport.same_headers(expected, expected + with_baggage)
            assert not module.AuthorizedTransport.same_headers(
                expected, expected + trusted + ((b"baggage", b"test=changed"),))
        finally:
            otel_context.detach(token)


async def _recovery_harness(tmp_path, *, approval=False, lost_outcome=False):
    """A gateway plus a factory for fresh MAF tool sets: one per handler lifetime."""
    import httpx
    module = client_module()
    h = await GatewayHarness().initialize(
        tmp_path, {"decision": "escalate"} if approval else None, approval=approval)
    if approval:
        approvals = gateway("receipts").HTTPControlPlaneApprovalService(
            base_url="https://control.example", scope="api://governance/.default",
            credential=Credential(h.cp.token()), http=h.cp.client, poll_interval=0.01)
        post = approvals.post

        async def decide(body):
            response = await post(body)
            if body["operation"] == "request" and response[0] == 202:
                result = await h.cp.post("decide", human=True, intent=body["intent"],
                                         approved=True, approving_role="Approver")
                assert result.status_code == 200
            return response

        approvals.post = decide
        h.approval = approvals
        h.dispatcher = h.new_dispatcher()
    if lost_outcome:
        original = h.downstream.request

        async def lost(*args, **kwargs):
            await original(*args, **kwargs)
            raise OSError("process died before the outcome was recorded")

        h.downstream.request = lost
    app = gateway("server").create_app(h.dispatcher)

    async def authorize():
        h.policy.fresh()

    async def lifetime():
        tools = module.GovernedMCPTools(
            url="https://gateway.example/mcp", scope="api://gateway/.default",
            credential=Credential(h.cp.token()), authorize=authorize, selected_tools=["refund"],
            transport_factory=lambda: httpx.ASGITransport(app=app))
        await tools.connect()
        return tools.functions[0]

    def approvals_consumed():
        return [body["state"] for (_, key), (body, _) in h.cp.store.docs.items() if key.startswith("approval:")]

    return module, h, app, lifetime, approvals_consumed


@pytest.mark.governance_runtime
@pytest.mark.parametrize("approval", [False, True])
def test_recovered_phase_after_dispatch_has_one_effect_approval_and_audit(tmp_path, approval):
    """Crash between effect dispatch and checkpoint: the recovered handler re-runs the phase."""
    async def run():
        module, h, app, lifetime, approvals = await _recovery_harness(tmp_path, approval=approval)
        try:
            async with app.router.lifespan_context(app):
                first = await lifetime()
                with module.recovery_scope("caresp_recovered", 2):
                    assert await first.invoke(arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                # The process dies here, before the phase checkpoint. A later process re-enters.
                second = await lifetime()
                with module.recovery_scope("caresp_recovered", 2):
                    assert await second.invoke(arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                assert len(h.calls) == 1
                assert [r["decision"] for r in h.receipt_bodies()] == ["allow"]
                assert approvals() == (["consumed"] if approval else [])
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_recovered_phase_before_dispatch_runs_the_effect_once(tmp_path):
    async def run():
        module, h, app, lifetime, _ = await _recovery_harness(tmp_path)
        try:
            async with app.router.lifespan_context(app):
                await lifetime()  # the first lifetime dies before any governed call
                tools = await lifetime()
                with module.recovery_scope("caresp_recovered", 2):
                    assert await tools.invoke(arguments={"amount": 5}, skip_parsing=True) == {"status": "refunded"}
                assert len(h.calls) == 1 and len(h.receipt_bodies()) == 1
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_recovered_phase_never_replays_an_unknown_outcome(tmp_path):
    async def run():
        module, h, app, lifetime, _ = await _recovery_harness(tmp_path, lost_outcome=True)
        try:
            async with app.router.lifespan_context(app):
                for _ in range(2):
                    tools = await lifetime()
                    with module.recovery_scope("caresp_recovered", 2):
                        with pytest.raises(module.GatewayToolError, match="threadlight:gateway_outcome_unknown"):
                            await tools.invoke(arguments={"amount": 5}, skip_parsing=True)
                assert len(h.calls) == 1
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_recovery_scope_keys_are_stable_distinct_and_do_not_change_unscoped_calls(tmp_path):
    async def run():
        module, h, app, lifetime, _ = await _recovery_harness(tmp_path)
        try:
            async with app.router.lifespan_context(app):
                tools = await lifetime()
                with module.recovery_scope("caresp_a", 0):
                    await tools.invoke(arguments={"amount": 5}, skip_parsing=True)
                    await tools.invoke(arguments={"amount": 5}, skip_parsing=True)  # second call in the phase
                with module.recovery_scope("caresp_a", 1):
                    await tools.invoke(arguments={"amount": 5}, skip_parsing=True)
                await tools.invoke(arguments={"amount": 5}, skip_parsing=True)  # no scope: a fresh key
                assert len(h.calls) == 4
                assert len({request.headers["idempotency-key"] for request in h.calls}) == 4
        finally:
            await h.close()
    asyncio.run(run())


@pytest.mark.governance_runtime
def test_operation_key_is_deterministic_and_a_valid_identifier():
    from govern_control_plane.models import Identifier, canonical, parse
    module = client_module()
    key = module.operation_key("caresp_a", 0, "refund", 0)
    assert key == module.operation_key("caresp_a", 0, "refund", 0)
    assert parse(Identifier, canonical(key)) == key
    others = {module.operation_key(*args) for args in (
        ("caresp_b", 0, "refund", 0), ("caresp_a", 1, "refund", 0),
        ("caresp_a", 0, "approve", 0), ("caresp_a", 0, "refund", 1))}
    assert key not in others and len(others) == 4
