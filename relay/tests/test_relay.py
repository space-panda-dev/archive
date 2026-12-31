"""Relay tests (ADR 0056, ADR 0060).

Every answer the relay gives in these tests is validated against
relay/openapi.json, so the relay cannot drift from its published description
without a test failing. The Door tests run the real `door serve` and
`archive` executables named by ARCHIVE_TEST_DOOR and ARCHIVE_TEST_ARCHIVE (for
example from `cabal list-bin`); without them those tests are skipped and say
so, unless ARCHIVE_REQUIRE_INTEGRATION is set, when they fail.
"""

from __future__ import annotations

import base64
import http.client
import io
import gzip
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from contextlib import redirect_stderr
from datetime import date
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import jsonschema
import numpy as np
from pyoxigraph import RdfFormat, parse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "relay"))

import relay  # noqa: E402
import world  # noqa: E402
from world import documents  # noqa: E402

BOOTSTRAP_EXPORT = ROOT / "world/tests/fixtures/bootstrap-export.json"
# One archive at two snapshots, captured from Door, for reads across a refresh.
CHAIN_CUT_EXPORT = ROOT / "world/tests/fixtures/door-world-chain-cut-export.json"
CHAIN_EXPORT = ROOT / "world/tests/fixtures/door-world-chain-export.json"
DESCRIPTION = json.loads((ROOT / "relay/openapi.json").read_text())
SERVICE_SCHEMA = json.loads((ROOT / "door/service.schema.json").read_text())
LOGIN = "operator@example.test"
AGENT = "urn:uuid:00000000-0000-4000-8000-000000000001"
OTHER = "urn:uuid:00000000-0000-4000-8000-000000000002"
THIRD = "urn:uuid:00000000-0000-4000-8000-000000000003"
ARCHIVE_ID = "urn:uuid:00000000-0000-4000-8000-0000000000aa"
ORIGIN = "https://review.example.test:8449"
DOOR = os.environ.get("ARCHIVE_TEST_DOOR")
ARCHIVE = os.environ.get("ARCHIVE_TEST_ARCHIVE")
if os.environ.get("ARCHIVE_REQUIRE_INTEGRATION") and not (DOOR and ARCHIVE):
    raise RuntimeError("ARCHIVE_REQUIRE_INTEGRATION is set but ARCHIVE_TEST_DOOR or ARCHIVE_TEST_ARCHIVE is not")
needs_door = unittest.skipUnless(DOOR and ARCHIVE, "set ARCHIVE_TEST_DOOR and ARCHIVE_TEST_ARCHIVE to run Door through the relay")


def target(reference: str) -> dict:
    """The part of relay/openapi.json a $ref names."""
    found = DESCRIPTION
    for key in reference.removeprefix("#/").split("/"):
        found = found[key]
    return found


def written_out(node: object) -> object:
    """A part of the description with its shared responses, parameters, and
    headers in place of their $refs. A description beside a $ref wins over the
    shared one (OpenAPI 3.1). A schema's $ref stays: jsonschema follows it."""
    if isinstance(node, list):
        return [written_out(item) for item in node]
    if not isinstance(node, dict):
        return node
    reference = node.get("$ref", "#/components/schemas/")
    if not reference.startswith("#/components/schemas/"):
        return {**written_out(target(reference)), **{key: value for key, value in node.items() if key != "$ref"}}
    return {key: written_out(value) for key, value in node.items()}


OPENAPI = {**DESCRIPTION, "paths": written_out(DESCRIPTION["paths"])}


def private(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def fake_archive(path: Path) -> Path:
    """An archive root holding only its manifest, for tests that never reach Door."""
    private(path)
    (path / "archive.json").write_text(json.dumps({"archive_id": ARCHIVE_ID, "layout": "archive/2", "spec": "archive/0.0.6"}))
    return path


def described(path: str, method: str, status: int) -> dict:
    """The schema relay/openapi.json gives this answer, resolvable on its own."""
    operation = OPENAPI["paths"].get(relay.route_of(path)[0], {}).get(method.lower())
    if operation is None:
        # An unknown route or method is still answered with a described failure.
        operation = next(op for item in OPENAPI["paths"].values() for op in item.values())
    response = operation["responses"].get(str(status))
    if response is None:
        raise AssertionError(f"relay/openapi.json describes no {status} answer for {method} {path}")
    return {**response["content"]["application/json"]["schema"], "components": OPENAPI["components"]}


def validate_service(value: dict) -> None:
    jsonschema.Draft202012Validator(SERVICE_SCHEMA).validate(value)


class RelayHarness:
    """A relay on an ephemeral loopback port, configured like the deployment."""

    def __init__(self, tmp: Path, archive_root: Path, door_socket: Path, world_store: Path, writes: str = "dry-run",
                 role: str = "shadow", archive_command: str = "archive", query_timeout_seconds: float = 30,
                 max_rows: int = 10000, query_workers: int = 3, cache_bytes: int = 64 * 1024 * 1024,
                 callers: dict[str, str] | None = None, media_root: Path | None = None, **more):
        self.config = relay.Config(
            host="127.0.0.1", port=0, archive_root=archive_root, door_socket=door_socket,
            world_store=world_store, archive_command=archive_command, staging=private(tmp / "staging"),
            writes=writes, role=role, origins=frozenset([ORIGIN]), callers=callers or {LOGIN: AGENT},
            query_timeout_seconds=query_timeout_seconds, max_rows=max_rows, query_workers=query_workers,
            cache_bytes=cache_bytes, media_root=media_root, **more)
        self.relay = relay.Relay(self.config)
        # The server the relay itself runs, so tests see its threading.
        self.server = relay.make_server(self.relay, "127.0.0.1", 0)
        self.server.RequestHandlerClass.log_message = lambda *args: None
        # Keep the real threaded server and shutdown handshake; only shorten
        # its idle shutdown polling (stdlib default: 500 ms per harness).
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.relay.stop()

    def call(self, method: str, path: str, body: object = None, login: str | None = LOGIN,
             origin: str | None = None, content_type: str = "application/json",
             raw: bytes | None = None, accept_encoding: str | None = None,
             extra: dict[str, str] | None = None) -> tuple[int, dict, object]:
        headers = dict(extra or {})
        if accept_encoding is not None:
            headers["Accept-Encoding"] = accept_encoding
        if login is not None:
            headers["Tailscale-User-Login"] = login
        if origin is not None:
            headers["Origin"] = origin
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        if data is not None:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                status, headers, payload = response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            with error:
                status, headers, payload = error.code, dict(error.headers), error.read()
        if headers.get("Content-Encoding") == "gzip":
            payload = gzip.decompress(payload)
        answer = json.loads(payload) if payload else None
        if method != "OPTIONS":
            jsonschema.Draft202012Validator(described(path, method, status)).validate(answer)
            if answer.get("ok") and path.startswith("/door/"):
                validate_service({"ok": True, "result": answer["result"]["door"]})
        return status, headers, answer


def allocated(archive_id: str, namespace: str, name: str) -> str:
    return "urn:uuid:" + str(uuid.uuid5(uuid.UUID(archive_id[9:]), namespace + "\0" + name))


def entity_proposal(archive_id: str, name: str, agent: str = AGENT, spec: str = "archive/0.0.6") -> dict:
    object_id = allocated(archive_id, "archive.core/entity", name)
    return {
        "manifest": {
            "protocol": "archive-admission/1",
            "records": ["records/entity.json"],
            "identities": [{"object_id": object_id, "namespace": "archive.core/entity", "name": name}],
            "contents": [],
            "expected_heads": [{"object_id": object_id, "revision_id": None}],
        },
        "records": {"records/entity.json": {
            "spec": spec, "object_id": object_id, "shape": "entity",
            "by": "pkg:generic/archive-relay-test@0", "agent": agent,
            "payload": {"kind": "person", "label": name}, "refs": [], "supersedes": [],
        }},
    }


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="relay-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def harness(self, **options) -> RelayHarness:
        options.setdefault("archive_root", fake_archive(self.tmp / "no-archive"))
        options.setdefault("door_socket", self.tmp / "no-door" / "door.sock")
        options.setdefault("world_store", self.tmp / "no-world")
        harness = RelayHarness(self.tmp, **options)
        self.addCleanup(harness.close)
        return harness


class DescriptionChecks(unittest.TestCase):
    """relay/openapi.json describes exactly what the relay serves."""

    def test_routes_and_methods_are_the_described_ones(self) -> None:
        described_routes = {path: [method.upper() for method in item] for path, item in OPENAPI["paths"].items()}
        self.assertEqual(described_routes, {path: [method] for path, method in relay.ROUTES.items()})

    def test_every_reference_names_a_component_and_every_component_is_used(self) -> None:
        references = set(re.findall(r'"\$ref": "([^"]+)"', json.dumps(DESCRIPTION)))
        for reference in references:
            target(reference)  # KeyError when it names nothing
        # A $ref may point inside a component, as to one property of a schema.
        used = {"/".join(reference.split("/")[:4]) for reference in references}
        shared = {f"#/components/{kind}/{name}" for kind, named in DESCRIPTION["components"].items()
                  if kind != "securitySchemes" for name in named}
        self.assertEqual(used, shared)

    def test_a_shared_refusal_with_its_own_codes_names_them(self) -> None:
        # The shared text of Refused names no code, so each use must.
        for path, item in DESCRIPTION["paths"].items():
            for operation in item.values():
                for status, response in operation["responses"].items():
                    if response.get("$ref") == "#/components/responses/Refused":
                        with self.subTest(path=path, status=status):
                            self.assertIn("description", response)

    def test_codes_are_the_relays_and_doors(self) -> None:
        documented = [option["const"] for option in OPENAPI["components"]["schemas"]["RefusalCode"]["oneOf"]]
        self.assertEqual(sorted(documented), sorted(set(relay.RELAY_CODES) | set(relay.DOOR_STATUSES)))
        door_codes = {option["const"] for option in SERVICE_SCHEMA["$defs"]["refusal_code"]["oneOf"]}
        self.assertEqual(set(relay.DOOR_STATUSES), door_codes)

    def test_every_status_a_code_answers_is_described(self) -> None:
        statuses = {str(status.value) for status in [*relay.RELAY_CODES.values(), *relay.DOOR_STATUSES.values()]}
        described_statuses = {status for item in OPENAPI["paths"].values() for op in item.values()
                              for status in op["responses"]}
        self.assertEqual(statuses - described_statuses, set())

    def test_each_described_code_names_its_status(self) -> None:
        for option in OPENAPI["components"]["schemas"]["RefusalCode"]["oneOf"]:
            code = option["const"]
            with self.subTest(code=code):
                if code in relay.RELAY_CODES:
                    self.assertIn(f"Relay ({relay.RELAY_CODES[code].value})", option["description"])
                if code in relay.DOOR_STATUSES:
                    self.assertIn(f"Door ({relay.DOOR_STATUSES[code].value})", option["description"])


class CallerChecks(Fixture):
    """Identity, origin, and request-shape refusals happen before Door or World."""

    def test_health_names_the_archive_role_and_what_does_not_answer(self) -> None:
        status, _, answer = self.harness().call("GET", "/health")
        self.assertEqual(status, 503)
        self.assertEqual(answer["archive"], {"archive_id": ARCHIVE_ID, "spec": "archive/0.0.6", "role": "shadow",
                                             "projections": [], "writes": "dry-run",
                                             "caller": {"agent": AGENT, "capacity": "operator"}})
        self.assertEqual((answer["ok"], answer["result"]["healthy"], answer["result"]["door"],
                          answer["result"]["world"]["status"]), (False, False, "unreachable", "unavailable"))

    def test_answers_report_the_specification_the_manifest_names_now(self) -> None:
        # A specification upgrade replaces the manifest while the relay runs.
        harness = self.harness()
        _, _, before = harness.call("GET", "/health")
        manifest = self.tmp / "no-archive" / "archive.json"
        manifest.write_text(json.dumps({"archive_id": ARCHIVE_ID, "layout": "archive/2", "spec": "archive/0.0.7"}))
        _, _, after = harness.call("GET", "/health")
        self.assertEqual((before["archive"]["spec"], after["archive"]["spec"]), ("archive/0.0.6", "archive/0.0.7"))

    def test_a_manifest_naming_another_archive_is_an_internal_error(self) -> None:
        # An upgrade never changes the identifier, so another one means the
        # root now holds a different archive; the relay names neither.
        harness = self.harness()
        other = "urn:uuid:" + str(uuid.uuid4())
        self.assertNotEqual(other, ARCHIVE_ID)
        manifest = self.tmp / "no-archive" / "archive.json"
        manifest.write_text(json.dumps({"archive_id": other, "layout": "archive/2", "spec": "archive/0.0.7"}))
        logged = io.StringIO()
        with redirect_stderr(logged):
            status, _, answer = harness.call("GET", "/health")
        self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))
        self.assertNotIn(other, json.dumps(answer))
        self.assertIn("names another archive", logged.getvalue())

    def test_a_request_without_an_allowed_login_is_refused_without_archive_details(self) -> None:
        harness = self.harness()
        for login in ("someone@example.test", ""):
            with self.subTest(login=login):
                status, _, answer = harness.call("GET", "/health", login=login)
                self.assertEqual((status, answer["error"]["code"]), (403, "forbidden_identity"))
                self.assertNotIn("archive", answer)
        status, _, answer = harness.call("POST", "/world/query", {"query": "ASK {}", "projection": 1}, login=None)
        self.assertEqual((status, answer["error"]["code"]), (403, "forbidden_identity"))

    def test_a_local_probe_without_identity_gets_liveness_only(self) -> None:
        # ADR 0114: no archive block, no caller, no World snapshot.
        status, _, answer = self.harness().call("GET", "/health", login=None)
        self.assertEqual(status, 503)
        self.assertEqual(set(answer), {"ok", "healthy", "writes", "commit", "build"})
        self.assertEqual((answer["ok"], answer["healthy"], answer["writes"]), (False, False, "dry-run"))

    def test_a_forwarded_request_without_identity_is_refused(self) -> None:
        harness = self.harness()
        for extra in ({"X-Forwarded-For": "100.64.0.9"}, {"Forwarded": "for=100.64.0.9"},
                      {"Tailscale-User-Name": "Someone"}, {"Origin": ORIGIN}):
            with self.subTest(extra=extra):
                status, _, answer = harness.call("GET", "/health", login=None, extra=extra)
                self.assertEqual((status, answer["error"]["code"]), (403, "forbidden_identity"))
                self.assertNotIn("archive", answer)

    def test_health_names_the_commit_and_build(self) -> None:
        with patch.dict(os.environ, {"ARCHIVE_COMMIT": "0" * 40, "ARCHIVE_BUILD": "nix-test"}):
            harness = self.harness()
        _, _, answer = harness.call("GET", "/health")
        self.assertEqual((answer["result"]["commit"], answer["result"]["build"]), ("0" * 40, "nix-test"))
        _, _, local = harness.call("GET", "/health", login=None)
        self.assertEqual((local["commit"], local["build"]), ("0" * 40, "nix-test"))

    def test_the_build_is_read_from_a_stamp_or_the_checkout(self) -> None:
        stamped = self.tmp / "stamped"
        stamped.mkdir()
        (stamped / "commit.txt").write_text("a" * 40 + "\n")
        unstamped = self.tmp / "unstamped"
        unstamped.mkdir()
        (unstamped / "commit.txt").write_text("$Format:%H$\n")
        with patch.dict(os.environ, {"ARCHIVE_COMMIT": "", "ARCHIVE_BUILD": ""}):
            self.assertEqual(relay.served_build(stamped), ("a" * 40, "export"))
            self.assertEqual(relay.served_build(unstamped), (None, None))

    def test_origins_must_be_listed(self) -> None:
        harness = self.harness()
        status, headers, answer = harness.call("GET", "/health", origin="https://elsewhere.example.test")
        self.assertEqual((status, answer["error"]["code"]), (403, "forbidden_origin"))
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        status, headers, _ = harness.call("GET", "/health", origin=ORIGIN)
        self.assertEqual(headers["Access-Control-Allow-Origin"], ORIGIN)

    def test_preflight_is_answered_only_for_listed_origins_and_callers(self) -> None:
        harness = self.harness()
        status, headers, _ = harness.call("OPTIONS", "/door/admit-dry-run", origin=ORIGIN)
        self.assertEqual(status, 204)
        self.assertEqual(headers["Access-Control-Allow-Origin"], ORIGIN)
        self.assertIn("Content-Type", headers["Access-Control-Allow-Headers"])
        self.assertEqual(harness.call("OPTIONS", "/door/admit", origin="https://elsewhere.example.test")[0], 403)
        self.assertEqual(harness.call("OPTIONS", "/door/admit", origin=ORIGIN, login="someone@example.test")[0], 403)

    def test_unknown_routes_and_wrong_methods(self) -> None:
        harness = self.harness()
        status, _, answer = harness.call("GET", "/nowhere")
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        status, headers, answer = harness.call("GET", "/world/query")
        self.assertEqual((status, answer["error"]["code"], headers["Allow"]), (405, "method_not_allowed", "POST"))
        status, headers, answer = harness.call("DELETE", "/health")
        self.assertEqual((status, headers["Allow"]), (405, "GET"))

    def test_writes_and_queries_must_be_json(self) -> None:
        harness = self.harness()
        status, _, answer = harness.call("POST", "/world/query", {"query": "ASK {}", "projection": 6}, content_type="text/plain")
        self.assertEqual((status, answer["error"]["code"]), (415, "unsupported_media_type"))
        status, _, answer = harness.call("POST", "/world/query", raw=b"{not json")
        self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))
        # The relay answers from the declared length, before reading any body.
        for length, expected in ((str(relay.MAX_BODY + 1), 413), ("-1", 400), ("many", 400)):
            with self.subTest(length=length):
                connection = http.client.HTTPConnection("127.0.0.1", harness.server.server_address[1], timeout=30)
                connection.putrequest("POST", "/world/query")
                for header, value in (("Tailscale-User-Login", LOGIN), ("Content-Type", "application/json"),
                                      ("Content-Length", length)):
                    connection.putheader(header, value)
                connection.endheaders()
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                json.loads(response.read())
                connection.close()

    def test_a_malformed_request_line_is_answered(self) -> None:
        harness = self.harness()
        with socket.create_connection(("127.0.0.1", harness.server.server_address[1]), timeout=30) as connection:
            connection.sendall(b"GARBAGE\r\n\r\n")
            # Headers and body are two writes, so one read may hold only the first.
            reply = b"".join(iter(lambda: connection.recv(65536), b""))
        # A line with no HTTP version is answered as HTTP/0.9: the body alone.
        body = reply.split(b"\r\n\r\n", 1)[1] if reply.startswith(b"HTTP/") else reply
        self.assertEqual(json.loads(body)["error"]["code"], "request_malformed")

    def test_logs_name_the_agent_never_the_login(self) -> None:
        handler = relay.make_handler(self.harness().relay)
        instance = handler.__new__(handler)
        instance.headers = {"Tailscale-User-Login": LOGIN}
        logged = io.StringIO()
        with redirect_stderr(logged):
            instance.log_message("%s", "GET /health 200")
            del instance.headers
            instance.log_message("%s", "malformed")
        self.assertIn(AGENT, logged.getvalue())
        self.assertNotIn(LOGIN, logged.getvalue())

    def test_an_unexpected_failure_is_answered_as_internal_error(self) -> None:
        harness = self.harness()
        with patch.object(harness.relay, "health", side_effect=KeyError("boom")), redirect_stderr(io.StringIO()):
            status, _, answer = harness.call("GET", "/health")
        self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))

    def test_a_draft_naming_another_agent_never_reaches_door(self) -> None:
        # The configured socket does not exist: reaching Door would answer 503.
        harness = self.harness()
        proposal = entity_proposal("urn:uuid:" + str(uuid.uuid4()), "someone-else",
                                   agent="urn:uuid:00000000-0000-4000-8000-0000000000ff")
        status, _, answer = harness.call("POST", "/door/admit-dry-run", proposal)
        self.assertEqual((status, answer["error"]["code"]), (403, "agent_mismatch"))
        self.assertEqual(list(harness.config.staging.iterdir()), [])

    def test_the_unreachable_socket_is_reported(self) -> None:
        # Anchors the test above: a well-formed proposal does reach the socket.
        harness = self.harness()
        status, _, answer = harness.call("POST", "/door/admit-dry-run",
                                         entity_proposal("urn:uuid:" + str(uuid.uuid4()), "anyone"))
        self.assertEqual((status, answer["error"]["code"]), (503, "door_unreachable"))
        self.assertEqual(list(harness.config.staging.iterdir()), [])

    def test_content_bearing_admissions_are_refused(self) -> None:
        proposal = entity_proposal("urn:uuid:" + str(uuid.uuid4()), "with-content")
        proposal["manifest"]["contents"] = [{"digest": "sha256:" + "0" * 64, "size": 0,
                                             "annex_key": "SHA256E-s0--" + "0" * 64, "staging_remote": "laptop"}]
        status, _, answer = self.harness().call("POST", "/door/admit-dry-run", proposal)
        self.assertEqual((status, answer["error"]["code"]), (422, "content_not_relayed"))

    def test_proposal_shape_is_checked(self) -> None:
        harness = self.harness()
        good = entity_proposal("urn:uuid:" + str(uuid.uuid4()), "shape")
        cases = {
            "extra field": {**good, "extra": 1},
            "unnamed draft": {**good, "records": {**good["records"], "records/other.json": {}}},
            "escaping path": {"manifest": {**good["manifest"], "records": ["../entity.json"]},
                              "records": {"../entity.json": good["records"]["records/entity.json"]}},
            "unhashable path": {"manifest": {**good["manifest"], "records": [["records/entity.json"]]},
                                "records": good["records"]},
            "wrong protocol": {"manifest": {**good["manifest"], "protocol": "archive-transition/1"},
                               "records": good["records"]},
        }
        for name, body in cases.items():
            with self.subTest(name):
                status, _, answer = harness.call("POST", "/door/admit-dry-run", body)
                self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_commits_are_refused_in_dry_run_mode(self) -> None:
        harness = self.harness()
        for path in ("/door/admit", "/door/transition"):
            with self.subTest(path):
                status, _, answer = harness.call("POST", path, {"manifest": {}, "records": {}})
                self.assertEqual((status, answer["error"]["code"]), (403, "commits_disabled"))


class FakeDoor:
    """A Door socket that accepts a request and then misbehaves."""

    def __init__(self, path: Path, reply: bytes):
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen(4)
        self.reply = reply
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            with connection:
                connection.recv(65536)
                connection.sendall(self.reply)

    def close(self) -> None:
        self.listener.close()


class DoorAnswerChecks(Fixture):
    """What the relay says when Door's service fails to answer."""

    def door(self, reply: bytes) -> Path:
        path = private(self.tmp / "fake-door") / "door.sock"
        fake = FakeDoor(path, reply)
        self.addCleanup(fake.close)
        return path

    def test_no_answer_to_a_commit_is_an_uncertain_outcome_and_to_a_dry_run_a_failure(self) -> None:
        socket_path = self.door(b"")
        harness = self.harness(door_socket=socket_path, writes="commit", role="scratch")
        proposal = entity_proposal(ARCHIVE_ID, "silent")
        status, _, answer = harness.call("POST", "/door/admit", proposal)
        self.assertEqual((status, answer["error"]["code"]), (503, "outcome_uncertain"))
        status, _, answer = harness.call("POST", "/door/admit-dry-run", proposal)
        self.assertEqual((status, answer["error"]["code"]), (502, "door_failed"))

    def test_an_uncoded_door_refusal_is_not_passed_off_as_a_code(self) -> None:
        socket_path = self.door(b'{"ok":false,"error":"plain text"}\n')
        status, _, answer = self.harness(door_socket=socket_path).call(
            "POST", "/door/admit-dry-run", entity_proposal(ARCHIVE_ID, "old-door"))
        self.assertEqual((status, answer["error"]["code"]), (502, "door_failed"))

    def test_a_coded_door_refusal_keeps_its_code_and_fields(self) -> None:
        socket_path = self.door(json.dumps({"ok": False, "error": {
            "code": "io_failure", "message": "disk", "unadmitted_keys": ["K"]}}).encode() + b"\n")
        status, _, answer = self.harness(door_socket=socket_path).call(
            "POST", "/door/admit-dry-run", entity_proposal(ARCHIVE_ID, "coded"))
        self.assertEqual((status, answer["error"]), (500, {"code": "io_failure", "message": "disk", "unadmitted_keys": ["K"]}))


class EnrichmentRouteChecks(Fixture):
    """Real HTTP dispatch and exact scope checks; the shared producer is tested in enrich."""

    def setUp(self) -> None:
        super().setUp()
        self.source = {"object_id": "urn:uuid:00000000-0000-4000-8000-000000000011",
                       "revision_id": "sha256:" + "1" * 64, "shape": "artifact", "head": True,
                       "payload": {"content": {"digest": "sha256:" + "3" * 64}}}
        self.stream = {"object_id": "urn:uuid:00000000-0000-4000-8000-000000000012",
                       "revision_id": "sha256:" + "2" * 64, "shape": "claim", "head": True,
                       "contracts": [{"id": "archive.claim/audio_stream", "version": "1"}],
                       "refs": [{"role": "artifact", "id": self.source["object_id"],
                                 "revision_id": self.source["revision_id"]}],
                       "payload": {"sample_rate": 48000, "sample_count": 480000}}
        self.body = {"source": {"id": self.source["object_id"], "revision_id": self.source["revision_id"]},
                     "stream": {"id": self.stream["object_id"], "revision_id": self.stream["revision_id"]},
                     "region": {"start": 4800, "end": 19200, "rate": 48000}}

    def configured(self, **options) -> RelayHarness:
        policy = self.tmp / "enrichment.json"
        policy.write_text(json.dumps({"composition": {"backfill": {"produce": [
            {"contract": ["archive.claim/notes", "1"], "methods": ["vocal-notes"]}]}}}))
        return self.harness(bank_root=self.tmp / "bank", bank_scheduler=True,
                            enrichment_config=policy, **options)

    def test_post_reaches_canonical_policy_with_exact_pins_and_never_runs_a_model(self) -> None:
        harness = self.configured()
        result = {"status": "queued", **self.body, "inference_region": None,
                  "requests": ["sha256:" + "4" * 64], "diagnostics": []}
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])), \
             patch.object(relay.enrichment_requests, "request", return_value=result) as requested:
            for _ in range(2):
                status, _, answer = harness.call("POST", "/enrich/request", self.body)
                self.assertEqual(status, 200)
                self.assertEqual(answer["result"], result)
            args, kwargs = requested.call_args
            self.assertEqual(args[0].root, self.tmp / "bank")
            self.assertEqual(args[1], harness.relay.enrichment_policy)
            self.assertEqual(args[2:5], (self.source, self.stream, self.body["region"]))
            self.assertEqual(kwargs, {"scheduler": True, "asked_by": AGENT})

    def test_bad_shape_is_refused_before_world_and_a_stale_pin_cannot_queue(self) -> None:
        harness = self.configured()
        with patch.object(harness.relay.queries, "records", side_effect=AssertionError("malformed input reached World")):
            status, _, _ = harness.call("POST", "/enrich/request", {**self.body, "method": "arbitrary"})
            self.assertEqual(status, 400)
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])), \
             patch.object(relay.enrichment_requests, "request", side_effect=AssertionError("stale input queued")):
            status, _, answer = harness.call("POST", "/enrich/request", {**self.body, "source": {
                **self.body["source"], "revision_id": "sha256:" + "9" * 64}})
            self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_a_member_cannot_queue_and_unconfigured_installations_stay_explicit(self) -> None:
        harness = self.harness()
        with patch.object(harness.relay.queries, "records", side_effect=AssertionError("member reached records")):
            with self.assertRaises(relay.Refused) as refused:
                harness.relay.enrichment_request(self.body, relay.Caller(OTHER, "member"))
            self.assertEqual(refused.exception.code, "operator_only")
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])):
            status, _, answer = harness.call("POST", "/enrich/request", self.body)
            self.assertEqual((status, answer["result"]["status"]), (200, "not_configured"))

    def test_damaged_bank_is_a_failure_not_an_absent_or_queued_result(self) -> None:
        harness = self.configured()
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])), \
             patch.object(relay.enrichment_requests, "request", side_effect=relay.bank.BankError("damaged entry")):
            status, _, answer = harness.call("POST", "/enrich/request", self.body)
            self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))


    def test_unconfigured_status_still_validates_source_stream_and_bounds(self) -> None:
        harness = self.harness()
        unrelated = {**self.stream, "refs": []}
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, unrelated])):
            status, _, answer = harness.call("POST", "/enrich/request", self.body)
            self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])):
            status, _, answer = harness.call("POST", "/enrich/request", {**self.body, "region": {
                **self.body["region"], "end": 480001}})
            self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_invalid_operator_policy_fails_startup_and_proposer_damage_is_structured(self) -> None:
        policy = self.tmp / "bad-policy.json"
        policy.write_text(json.dumps({"composition": {"backfill": {"produce": [
            {"contract": ["archive.claim/notes", "1"], "methods": ["missing-method"]}]}}}))
        with self.assertRaisesRegex(ValueError, "invalid enrichment_config"):
            self.harness(bank_root=self.tmp / "bank", enrichment_config=policy)
        harness = self.configured()
        with patch.object(harness.relay.queries, "records", return_value=("generation", "snapshot", [self.source, self.stream])), \
             patch.object(relay.enrichment_requests, "request", side_effect=relay.proposers.ProposerError("bad contour")):
            status, _, answer = harness.call("POST", "/enrich/request", self.body)
            self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))


class TalkRouteChecks(Fixture):
    """Where people talk, read from the made feature (ADR 0134)."""
    DIGEST = "sha256:" + "3" * 64
    PATH = f"/media/{DIGEST}/talk"

    def configured(self) -> RelayHarness:
        path = self.tmp / "enrichment.json"
        path.write_text("{}")
        return self.harness(bank_root=self.tmp / "bank", enrichment_config=path)

    def test_a_measured_recording_answers_its_stretches(self) -> None:
        harness = self.configured()
        entry = SimpleNamespace(items=lambda output: [{"start": 60, "end": 110}])
        with patch.object(harness.relay, "media_gate"), \
             patch.object(harness.relay.enrichment_bank, "feature", return_value=(entry, "talk")) as asked:
            status, _, answer = harness.call("GET", self.PATH)
        asked.assert_called_once_with(self.DIGEST, "talk-vibe/talk")
        self.assertEqual((status, answer["result"]), (200, {"status": "ready", "talk": [{"start": 60, "end": 110}]}))

    def test_what_is_not_measured_or_not_configured_says_so(self) -> None:
        for harness, expected in ((self.configured(), "not_made"), (self.harness(), "not_configured")):
            with patch.object(harness.relay, "media_gate"):
                status, _, answer = harness.call("GET", self.PATH)
            self.assertEqual((status, answer["result"]), (200, {"status": expected, "talk": []}))

    def test_a_caller_who_may_not_hear_it_learns_nothing(self) -> None:
        harness = self.configured()
        with patch.object(harness.relay, "media_gate", side_effect=relay.Refused("media_forbidden", "no")), \
             patch.object(harness.relay.enrichment_bank, "feature", side_effect=AssertionError("read past the gate")):
            status, _, answer = harness.call("GET", self.PATH)
        self.assertEqual((status, answer["error"]["code"]), (403, "media_forbidden"))

    def test_a_damaged_bank_is_a_failure_and_not_no_talk(self) -> None:
        harness = self.configured()
        with patch.object(harness.relay, "media_gate"), \
             patch.object(harness.relay.enrichment_bank, "feature", side_effect=relay.bank.BankError("damaged")):
            status, _, answer = harness.call("GET", self.PATH)
        self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))


class HumRouteChecks(Fixture):
    """Where a hum was sung or played (ADR 0137), over lines given in place of the bank's."""
    SONG = "sha256:" + "5" * 64
    OTHER_SONG = "sha256:" + "6" * 64
    NOTES = [57, 60, 62, 64, 62, 60, 55, 57, 67, 64]

    def setUp(self) -> None:
        super().setUp()
        path = self.tmp / "enrichment.json"
        path.write_text("{}")
        self.hums = self.harness(bank_root=self.tmp / "bank", enrichment_config=path)
        line = lambda notes: relay.humming.hum.bins_of(np.repeat(np.array(notes, dtype=float), 5))
        self.lines = {(self.SONG, "vocals"): line([50] * 20 + self.NOTES + [50] * 20),
                      (self.OTHER_SONG, "bass"): line([40, 43, 41, 46] * 10)}
        self.contents = frozenset({self.SONG, self.OTHER_SONG, "sha256:" + "7" * 64})

    def hum(self, transposed: float = 3, seconds: float = 0.5) -> str:
        t = np.arange(int(16000 * seconds)) / 16000
        parts = [np.sin(2 * np.pi * 440 * 2 ** ((n + transposed - 69) / 12) * t) for n in self.NOTES]
        return base64.b64encode(np.rint(np.concatenate(parts) * 9000).astype("<i2").tobytes()).decode()

    def ask(self, ready: bool = True, **body: object) -> tuple[int, dict]:
        operator = SimpleNamespace(operator=lambda: AGENT, served=lambda: self.contents)
        lines = {key: (Path("entry"), line) for key, line in self.lines.items()}
        self.hums.relay.humming.lines = lines if ready else None
        with patch.object(self.hums.relay, "media_index", return_value=operator), \
             patch.object(self.hums.relay.humming, "refresh_soon"):
            status, _, answer = self.hums.call("POST", "/hum", {"audio": self.hum(), "sample_rate": 16000, **body})
        return status, answer

    def test_a_hum_in_another_key_finds_its_place(self) -> None:
        status, answer = self.ask()
        result = answer["result"]
        self.assertEqual((status, result["status"], result["recordings"]), (200, "ready", {"asked": 3, "searched": 2}))
        first = result["places"][0]
        self.assertEqual((first["content"], first["part"]), (self.SONG, "vocals"))
        self.assertAlmostEqual(first["start"], 10, delta=0.3)
        self.assertAlmostEqual(first["end"], 15, delta=0.3)
        self.assertLess(first["distance"], 0.1)

    def test_only_the_recordings_asked_for_and_still_served_are_searched(self) -> None:
        _, answer = self.ask(contents=[self.OTHER_SONG])
        self.assertEqual({p["content"] for p in answer["result"]["places"]}, {self.OTHER_SONG})
        self.contents = frozenset({self.OTHER_SONG})  # the song's content was destroyed since its line was read
        _, answer = self.ask()
        self.assertEqual({p["content"] for p in answer["result"]["places"]}, {self.OTHER_SONG})

    def test_before_the_lines_are_read_and_without_a_pitch_it_says_so(self) -> None:
        _, answer = self.ask(ready=False)
        self.assertEqual((answer["result"]["status"], answer["result"]["places"]), ("preparing", []))
        _, answer = self.ask(audio=base64.b64encode(bytes(64000)).decode())
        self.assertEqual((answer["result"]["status"], answer["result"]["hum"]),
                         ("no_pitch", {"seconds": 2.0, "pitched_seconds": 0}))

    def test_lines_are_read_once_and_a_damaged_one_ends_nothing_else(self) -> None:
        humming, made = self.hums.relay.humming, {}
        entry_of = lambda store, content, part: made.get((content, part))
        made[self.SONG, "vocals"] = SimpleNamespace(path=Path("one"))
        made[self.OTHER_SONG, "bass"] = SimpleNamespace(path=Path("damaged"))
        humming.contents = lambda: self.contents

        def line_of(entry: SimpleNamespace) -> object:
            if entry.path == Path("damaged"):
                raise relay.bank.BankError("damaged")
            return self.lines[self.SONG, "vocals"]
        with patch.object(relay.humming.hum, "entry_of", entry_of), redirect_stderr(io.StringIO()) as said, \
             patch.object(relay.humming.hum, "line_of", side_effect=line_of) as read:
            humming.refresh()
            self.assertEqual(set(humming.lines), {(self.SONG, "vocals")})
            self.assertIn("damaged", said.getvalue())
            read.reset_mock()
            del made[self.OTHER_SONG, "bass"]
            humming.refresh()
            read.assert_not_called()
            made[self.SONG, "vocals"].path = Path("measured again")
            humming.refresh()
            read.assert_called_once()
            self.contents = frozenset()
            humming.refresh()
            self.assertEqual(humming.lines, {})

    def test_what_is_no_hum_is_refused(self) -> None:
        for wrong in ({"audio": "?"}, {"audio": self.hum(seconds=0.1)}, {"audio": self.hum(seconds=4.6)},
                      {"sample_rate": 44100}, {"limit": 0}, {"contents": []}, {"contents": ["song"]}, {"keep": True}):
            with self.subTest(wrong={k: str(v)[:20] for k, v in wrong.items()}):
                status, answer = self.ask(**wrong)
                self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_a_relay_without_enrichment_says_so(self) -> None:
        harness = self.harness()
        with patch.object(harness.relay, "media_index", return_value=SimpleNamespace(operator=lambda: AGENT)):
            status, _, answer = harness.call("POST", "/hum", {"audio": self.hum(), "sample_rate": 16000})
        self.assertEqual((status, answer["result"]["status"]), (200, "not_configured"))

    def test_a_member_is_refused(self) -> None:
        with patch.object(self.hums.relay, "caller", return_value=relay.Caller(OTHER, "member")), \
             patch.object(self.hums.relay.humming, "answer", side_effect=AssertionError("searched for a member")):
            status, _, answer = self.hums.call("POST", "/hum", {"audio": self.hum(), "sample_rate": 16000})
        self.assertEqual((status, answer["error"]["code"]), (403, "operator_only"))


def bank_entry(root: Path, content: str, extractor_id: str, files: dict[str, bytes] | None = None,
               scalars: dict[str, object] | None = None, rows: list[list[float]] | None = None) -> str:
    """A whole entry as the runner leaves one, under the key the installed
    extractor gives it; what is not given is a stand-in."""
    catalog = relay.bank.Catalog.load()
    extractor = catalog[extractor_id]
    key = catalog.keys(content, [extractor_id])[extractor_id]
    directory = relay.bank.entry_directory(root, content, extractor_id, key)
    directory.mkdir(parents=True)
    files, outputs = dict(files or {}), {}
    if rows is not None:
        files["levels"] = b"".join(struct.pack(f"<{len(row)}f", *row) for row in rows)
    for name, declared in extractor.outputs.items():
        described = {k: v for k, v in declared.items() if k != "description"}
        if declared["kind"] == "scalar":
            described["value"] = (scalars or {}).get(name, 0)
        else:
            data = files.get(name, b"[]" if declared["kind"] in ("spans", "events") else b"-")
            described["file"] = relay.bank.output_file(name, declared)
            (directory / described["file"]).write_bytes(data)
            described |= {"bytes": len(data), "sha256": relay.bank.digest_of(data)}
            if declared["kind"] == "series":
                described["shape"] = [len(rows or []), declared["columns"]]
        outputs[name] = described
    (directory / relay.bank.ENTRY).write_text(json.dumps({
        "contract": relay.bank.ENTRY_CONTRACT, "key": key,
        "extractor": {"id": extractor_id, "version": extractor.version},
        "parameters": catalog.parameters(extractor_id), "content": content, "media_type": "audio/wav",
        "needs": catalog_needs(catalog, content, extractor), "software": [],
        "grids": {"stems": {"sample_rate": 44100, "hop": 4096, "frame": 8192, "first_centre": 0}}, "outputs": outputs,
        "started_at": "2026-01-01T00:00:00Z", "ended_at": "2026-01-01T00:00:01Z", "runner": "relay-test"}))
    return key


def catalog_needs(catalog, content: str, extractor) -> dict[str, str]:
    keys = catalog.keys(content, [need.split("/", 1)[0] for need in extractor.needs])
    return {need: keys[need.split("/", 1)[0]] for need in extractor.needs}


class FactsRouteChecks(Fixture):
    """What was measured of a recording, from the bank's entries (ADR 0135)."""
    DIGEST = "sha256:" + "4" * 64
    PATH = f"/media/{DIGEST}/facts"

    def setUp(self) -> None:
        super().setUp()
        self.bank = self.tmp / "bank"
        (self.tmp / "enrichment.json").write_text("{}")

    def result(self, **options) -> dict:
        options = options or {"bank_root": self.bank, "enrichment_config": self.tmp / "enrichment.json"}
        harness = self.harness(**options)
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("GET", self.PATH)
        self.assertEqual(status, 200, answer)
        return answer["result"]

    def test_nothing_measured_is_null_and_never_an_empty_list(self) -> None:
        nothing = {"levels": None, "structure": None, "quality": None}
        self.assertEqual(self.result(), {"status": "not_made", **nothing})
        self.assertFalse((self.bank / relay.bank.REQUESTS).exists())
        self.assertEqual(self.result(bank_root=None), {"status": "not_configured", **nothing})

    def test_levels_are_mean_power_a_step_and_the_six_stems_win(self) -> None:
        seconds = 1.2
        count = -(-round(seconds * 44100) // 4096) + 1
        # Bass plays only in the first half second: rows 0 to 5 are centred in it.
        rows = [[-120, -20, -10 if k % 2 else -120, -120] if k < 6 else [-120, -20, -120, -120] for k in range(count)]
        bank_entry(self.bank, self.DIGEST, "stems", rows=rows, scalars={"seconds": seconds})
        found = self.result()
        self.assertEqual((found["status"], found["structure"], found["quality"]), ("ready", None, None))
        self.assertEqual(found["levels"], {"extractor": "stems", "step": 0.5, "instruments": {
            "vocals": [-120] * 3, "drums": [-20] * 3, "bass": [-13, -120, -120], "other": [-120] * 3}})
        bank_entry(self.bank, self.DIGEST, "stems-6s", rows=[[-30] * 6] * count, scalars={"seconds": seconds})
        found = self.result()["levels"]
        self.assertEqual((found["extractor"], list(found["instruments"])),
                         ("stems-6s", ["bass", "drums", "guitar", "other", "piano", "vocals"]))

    def test_structure_names_how_it_ends_and_what_repeats(self) -> None:
        spans = {"count_ins": [{"start": 1, "end": 3, "value": 0.9, "label": "clicks=4 interval=0.500"}],
                 "endings": [{"start": 30.5, "end": 32, "value": 0.8, "label": "fade"}],
                 "loops": [{"start": 4, "end": 20, "value": 0.7, "label": "period=2.000 repeats=8 beats=4"}]}
        bank_entry(self.bank, self.DIGEST, "structure", {k: json.dumps(v).encode() for k, v in spans.items()},
                   {"floor": True})
        self.assertEqual(self.result()["structure"], {
            "tuning": [], "count_ins": [{"start": 1, "end": 3, "confidence": 0.9}], "false_starts": [],
            "endings": [{"start": 30.5, "end": 32, "confidence": 0.8, "how": "fade"}],
            "loops": [{"start": 4, "end": 20, "confidence": 0.7, "period": 2.0, "repeats": 8}]})

    def test_what_a_measure_did_not_look_for_is_null(self) -> None:
        bank_entry(self.bank, self.DIGEST, "structure", scalars={"floor": False})
        bank_entry(self.bank, self.DIGEST, "quality", scalars={"hum_examined": False})
        found = self.result()
        self.assertEqual(found["structure"], {"tuning": None, "count_ins": None, "false_starts": None,
                                              "endings": [], "loops": []})
        self.assertEqual(found["quality"], {"clipping": [], "dropouts": [], "hum": None})

    def test_quality_joins_channels_and_clipping_heard_as_one(self) -> None:
        spans = {"clipping": [{"start": 1, "end": 1.1, "label": "1"}, {"start": 1.05, "end": 1.2, "label": "2"},
                              {"start": 1.6, "end": 1.7, "label": "1"}, {"start": 2.2, "end": 2.3, "label": "1"}],
                 "gaps": [{"start": 5, "end": 6, "label": "1"}, {"start": 5, "end": 5.5, "label": "2"},
                          {"start": 6.1, "end": 6.2, "label": "1"}]}
        bank_entry(self.bank, self.DIGEST, "quality", {k: json.dumps(v).encode() for k, v in spans.items()},
                   {"hum_examined": True})
        self.assertEqual(self.result()["quality"], {
            "clipping": [{"start": 1, "end": 1.7}, {"start": 2.2, "end": 2.3}],
            "dropouts": [{"start": 5, "end": 6}, {"start": 6.1, "end": 6.2}], "hum": []})

    def test_the_gate_comes_first_and_damage_is_a_failure(self) -> None:
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        with patch.object(harness.relay, "media_gate", side_effect=relay.Refused("media_forbidden", "no")), \
             patch.object(relay.music.facts, "of", side_effect=AssertionError("read past the gate")):
            status, _, answer = harness.call("GET", self.PATH)
        self.assertEqual((status, answer["error"]["code"]), (403, "media_forbidden"))
        key = bank_entry(self.bank, self.DIGEST, "structure")
        (relay.bank.entry_directory(self.bank, self.DIGEST, "structure", key) / relay.bank.ENTRY).write_text("{")
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("GET", self.PATH)
        self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))


class SwingChecks(Fixture):
    """Whether a stretch swings, from the bank's rhythm (ADR 0136)."""
    DIGEST = "sha256:" + "6" * 64
    PATH = f"/media/{DIGEST}/swing"

    def setUp(self) -> None:
        super().setUp()
        self.bank = self.tmp / "bank"
        (self.tmp / "enrichment.json").write_text("{}")

    @staticmethod
    def played(offbeat: float, start: float = 0.0, bpm: float = 120, beats: int = 120, sixteenth: float | None = None,
               late: float = -0.01) -> tuple[list[float], list[float]]:
        """Beats, and onsets on each beat and at `offbeat` in it, a few ms
        uneven; with `sixteenth`, also there in each half of the beat."""
        random = Random(7)
        places = [0.0, offbeat] + ([] if sixteenth is None else [sixteenth / 2, (1 + sixteenth) / 2])
        pulse = [start + k * 60 / bpm for k in range(beats)]
        return pulse, [t + place * 60 / bpm + random.gauss(late, 0.006) for t in pulse for place in places]

    def made(self, *played: tuple[list[float], list[float]]) -> None:
        def events(times: list[float]) -> bytes:
            return json.dumps([{"time": max(0.0, t)} for t in sorted(times)]).encode()
        bank_entry(self.bank, self.DIGEST, "rhythm", {"pulse": events([t for pulse, _ in played for t in pulse]),
                                                      "onsets": events([t for _, onsets in played for t in onsets])})

    def ask(self, *spans: tuple[float, float], **options) -> dict:
        options = options or {"bank_root": self.bank, "enrichment_config": self.tmp / "enrichment.json"}
        harness = self.harness(**options)
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("POST", self.PATH, {"spans": [{"start": a, "end": b} for a, b in spans]})
        self.assertEqual(status, 200, answer)
        return answer["result"]

    def test_each_stretch_is_read_by_itself_and_in_the_order_asked(self) -> None:
        self.made(self.played(0.5), self.played(0.66, start=100))
        found = self.ask((99, 160), (0, 60))
        self.assertEqual(found["status"], "ready")
        self.assertEqual([(s["start"], s["end"], s["reading"]) for s in found["spans"]],
                         [(99, 160, "swung"), (0, 60, "straight")])
        self.assertAlmostEqual(found["spans"][0]["offbeat"], 0.66, delta=0.015)
        self.assertAlmostEqual(found["spans"][1]["offbeat"], 0.5, delta=0.015)

    def test_a_tracker_counting_double_or_half_reads_the_same(self) -> None:
        for bpm, offbeat in ((240, None), (60, 0.66)):
            with self.subTest(bpm=bpm):
                pulse, onsets = self.played(0.66)
                pulse = [k * 60 / bpm for k in range(120 * bpm // 120)]
                reading = relay.music.swing.read(np.array(sorted(onsets)), np.array(pulse))
                self.assertEqual(reading["reading"], "swung")

    def test_what_the_beats_do_not_say_clearly_is_null_and_not_straight(self) -> None:
        random = Random(3)
        pulse = [k * 0.5 for k in range(120)]
        halves = self.played(0.5, beats=60), self.played(0.66, start=30, beats=60)
        cases = {
            "nothing played": ([], []),
            "too few beats": self.played(0.66, beats=20),
            "onsets anywhere": (pulse, [random.uniform(0, 60) for _ in range(400)]),
            "halves that disagree": tuple(a + b for a, b in zip(*halves)),
            "swung sixteenths": self.played(0.5, bpm=85, sixteenth=0.66),
        }
        for name, (beats, onsets) in cases.items():
            with self.subTest(name):
                self.assertIsNone(relay.music.swing.read(np.array(sorted(onsets)), np.array(beats))["reading"])

    def test_even_sixteenths_are_straight(self) -> None:
        pulse, onsets = self.played(0.5, bpm=85, sixteenth=0.5)
        self.assertEqual(relay.music.swing.read(np.array(sorted(onsets)), np.array(pulse))["reading"], "straight")

    def test_rhythm_not_measured_is_null(self) -> None:
        self.assertEqual(self.ask((0, 60)), {"status": "not_made", "spans": None})
        self.assertFalse((self.bank / relay.bank.REQUESTS).exists())
        self.assertEqual(self.ask((0, 60), bank_root=None), {"status": "not_configured", "spans": None})

    def test_a_malformed_request_is_refused(self) -> None:
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        good = {"start": 0, "end": 1}
        for body in ([], {}, {"spans": []}, {"spans": [good] * 201}, {"spans": [good], "more": 1}, {"spans": [{"start": 1}]},
                     {"spans": [{"start": 2, "end": 1}]}, {"spans": [{"start": -1, "end": 1}]},
                     {"spans": [{"start": True, "end": 2}]}, {"spans": [{"start": 0, "end": 10 ** 400}]}):
            with self.subTest(body=str(body)[:60]), patch.object(harness.relay, "media_gate"):
                status, _, answer = harness.call("POST", self.PATH, body)
                self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_the_gate_comes_first_and_damage_is_a_failure(self) -> None:
        self.made(self.played(0.5))
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        body = {"spans": [{"start": 0, "end": 60}]}
        with patch.object(harness.relay, "media_gate", side_effect=relay.Refused("media_forbidden", "no")), \
             patch.object(relay.music.swing, "of", side_effect=AssertionError("read past the gate")):
            status, _, answer = harness.call("POST", self.PATH, body)
        self.assertEqual((status, answer["error"]["code"]), (403, "media_forbidden"))
        next(self.bank.rglob("pulse.json")).write_text("{")
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("POST", self.PATH, body)
        self.assertEqual((status, answer["error"]["code"]), (500, "internal_error"))


class KeyChecks(Fixture):
    """What key a stretch is in and where it changes, from the bank's chords (ADR 0138)."""
    DIGEST = "sha256:" + "7" * 64
    PATH = f"/media/{DIGEST}/key"

    def setUp(self) -> None:
        super().setUp()
        self.bank = self.tmp / "bank"
        (self.tmp / "enrichment.json").write_text("{}")

    @staticmethod
    def played(chords: str, each: float = 2.0, start: float = 0.0) -> list[tuple[float, float, str]]:
        return [(start + i * each, start + (i + 1) * each, label) for i, label in enumerate(chords.split())]

    def heard(self, chords: str, sections: tuple = (), each: float = 2.0) -> dict:
        return relay.music.home_key.read(self.played(chords, each), sections, 0, 10_000)

    def names(self, keys: list[dict]) -> list[tuple[int, bool]]:
        return [(key["tonic"], key["minor"]) for key in keys]

    def ask(self, *spans: tuple[float, float], **options) -> dict:
        options = options or {"bank_root": self.bank, "enrichment_config": self.tmp / "enrichment.json"}
        harness = self.harness(**options)
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("POST", self.PATH, {"spans": [{"start": a, "end": b} for a, b in spans]})
        self.assertEqual(status, 200, answer)
        return answer["result"]

    def made(self, chords: list[tuple[float, float, str]], sections: list[tuple[float, float]] | None = None) -> None:
        def spans(items: list[dict]) -> bytes:
            return json.dumps(items).encode()
        bank_entry(self.bank, self.DIGEST, "chords-jiang",
                   {"chords": spans([{"start": a, "end": b, "label": label, "value": 1} for a, b, label in chords])})
        if sections is not None:
            bank_entry(self.bank, self.DIGEST, "structure",
                       {"sections": spans([{"start": a, "end": b, "label": "A", "value": 1} for a, b in sections])})

    def test_each_stretch_is_read_by_itself_and_in_the_order_asked(self) -> None:
        minor, major = "A:min D:min7 E:7 A:min " * 4, "C:maj F:maj G:7 C:maj " * 4
        self.made(self.played(minor) + self.played(major, start=100), [(0, 32), (100, 132)])
        found = self.ask((100, 132), (0, 32))
        self.assertEqual(found["status"], "ready")
        self.assertEqual([(s["start"], s["key"]["reading"], self.names(s["key"]["keys"])) for s in found["spans"]],
                         [(100, "clear", [(0, False)]), (0, "clear", [(9, True)])])
        self.assertEqual([(s["start"], s["end"]) for s in found["spans"][1]["sections"]], [(0, 32)])

    def test_a_minor_song_is_not_its_relative_major(self) -> None:
        for chords, tonic, mode in (("A:min D:min7 E:7 A:min " * 4, 9, "harmonic minor"),
                                    ("D:min C:maj D:min G:maj " * 4 + "D:min", 2, "dorian")):
            with self.subTest(chords[:20]):
                key = self.heard(chords)["key"]
                self.assertEqual(self.names(key["keys"]), [(tonic, True)])
                self.assertEqual(key["keys"][0]["mode"], mode)

    def test_a_dominant_seventh_can_be_home(self) -> None:
        key = self.heard("C:7 C:7 Bb:maj F:maj C:7 C:7 G:min7 F:maj C:7 " * 3, each=4)["key"]
        self.assertEqual(self.names(key["keys"]), [(0, False)])
        self.assertEqual(key["keys"][0]["mode"], "mixolydian")
        self.assertEqual(key["keys"][0]["degrees"]["seventh"], 0)

    def test_a_dominant_seventh_that_resolves_is_not_home(self) -> None:
        self.assertEqual(self.names(self.heard("F:maj Bb:maj C:7 F:maj " * 4)["key"]["keys"]), [(5, False)])

    def test_a_change_of_key_is_found_where_it_happens(self) -> None:
        loop, up = "Db:maj7 Eb:min7 Ab:7 Db:maj7 ", "D:maj7 E:min7 A:7 D:maj7 "
        regions = self.heard(loop * 4 + up * 4)["regions"]
        self.assertEqual([(r["start"], self.names(r["keys"])) for r in regions], [(0, [(1, False)]), (32, [(2, False)])])

    def test_the_key_of_a_stretch_that_changes_is_the_one_it_is_in_longest(self) -> None:
        in_d, in_f = "D:maj G:maj A:7 D:maj ", "F:maj Bb:maj C:7 F:maj "
        for chords, tonic in ((in_d * 4 + in_f * 4, 2), (in_d * 4 + in_f * 6, 5), (in_d * 4 + in_f * 6 + in_d * 4, 2)):
            with self.subTest(chords):
                found = self.heard(chords)
                self.assertGreater(len(found["regions"]), 1)
                self.assertEqual((found["key"]["reading"], self.names(found["key"]["keys"])), ("clear", [(tonic, False)]))
                # The other key's notes are not measured against this one.
                self.assertEqual(found["key"]["keys"][0]["degrees"]["third"], 1)

    def test_a_borrowed_chord_is_no_change_of_key(self) -> None:
        self.assertEqual(len(self.heard("C:maj F:maj F:min C:maj D:7 G:7 C:maj Bb:maj C:maj " * 3)["regions"]), 1)

    def test_the_seventh_is_read_section_by_section(self) -> None:
        found = self.heard("C:maj7 F:maj G:7 C:maj7 " * 3 + "C:7 F:maj C:7 F:maj C:7 Bb:maj C:7 C:7", ((0, 24), (24, 40)))
        self.assertEqual(self.names(found["key"]["keys"]), [(0, False)])
        verse, chorus = (s["keys"][0]["degrees"]["seventh"] for s in found["sections"])
        self.assertEqual((verse, chorus), (1, 0))

    def test_a_section_says_which_degrees_leave_the_rest(self) -> None:
        verse, chorus = "C:maj7 F:maj G:7 C:maj7 " * 3, "C:7 F:maj C:7 F:maj C:7 Bb:maj C:7 C:7"
        found = self.heard(verse + chorus, ((0, 24), (24, 40)))
        self.assertEqual([s["keys"][0]["sides"]["seventh"] for s in found["sections"]], ["high", "low"])
        self.assertEqual([s["keys"][0]["differs"] for s in found["sections"]], [[], ["seventh"]])
        self.assertEqual(self.heard(verse, ((0, 24),))["sections"][0]["keys"][0]["differs"], [])

    def comes_in(self, chords: str, *sections: tuple[float, float]) -> list[list[dict]]:
        return [s["keys"][0]["comes_in"] for s in self.heard(chords, sections)["sections"]]

    def test_a_degree_that_leaves_the_rest_says_on_which_chord(self) -> None:
        verse, chorus = "C:maj7 F:maj G:7 C:maj7 " * 3, "F:maj A:min C:7 F:maj C:7 Bb:maj C:7 C:7"
        self.assertEqual(self.comes_in(verse + chorus, (0, 24), (24, 40)),
                         [[], [{"degree": "seventh", "side": "low", "start": 28, "dominant": False}]])

    def test_the_dominant_of_a_minor_key_is_told_apart(self) -> None:
        verse = "E:min A:min D:maj E:min " * 3
        for chorus, start, dominant in (
                ("E:min A:min E:min B:7 E:min A:min", 30, True),
                ("E:min A:min E:min D#:hdim7 E:min A:min", 30, True),
                # Its raised 7th over home is no dominant, and is where it is news.
                ("E:min B:7 E:min E:minmaj7 E:min A:min", 30, False)):
            with self.subTest(chorus):
                sevenths = [x for x in self.comes_in(verse + chorus, (0, 24), (24, 36))[1] if x["degree"] == "seventh"]
                self.assertEqual(sevenths, [{"degree": "seventh", "side": "high", "start": start, "dominant": dominant}])

    def test_a_note_heard_only_briefly_in_a_major_key_is_no_dominant(self) -> None:
        chords = [*self.played("C:maj7 F:maj G:maj C:maj " * 4), (32, 33, "C:7"), (33, 34.4, "G:maj"),
                  (34.4, 36, "F:maj"), *self.played("C:maj F:maj " * 5, start=36)]
        found = relay.music.home_key.read(chords, ((0, 32), (32, 56)), 0, 10_000)
        self.assertEqual([x["dominant"] for x in found["sections"][1]["keys"][0]["comes_in"]], [False])

    def test_a_moment_of_another_chord_does_not_outweigh_the_dominant(self) -> None:
        chords = [*self.played("E:min A:min D:maj E:min " * 3), *self.played("E:min B:7 E:min B:7 E:min A:min", start=24)]
        chords += [(36, 36.4, "E:minmaj7"), (36.4, 40, "E:min")]
        found = relay.music.home_key.read(chords, ((0, 24), (24, 40)), 0, 10_000)
        self.assertEqual(found["sections"][1]["keys"][0]["comes_in"],
                         [{"degree": "seventh", "side": "high", "start": 26, "dominant": True}])

    def test_a_degree_heard_both_ways_everywhere_has_nothing_to_differ_from(self) -> None:
        both, high = "C:maj7 F:maj C:7 C:maj C:maj7 C:7 ", "C:maj7 F:maj G:7 C:maj7 "
        found = self.heard(both * 2 + high, ((0, 24), (24, 32)))
        self.assertEqual([s["keys"][0]["sides"]["seventh"] for s in found["sections"]], ["both", "high"])
        self.assertEqual([s["keys"][0]["differs"] for s in found["sections"]], [[], []])

    def test_a_change_of_key_is_not_a_change_of_degree(self) -> None:
        loop, up = "Db:maj7 Eb:min7 Ab:7 Db:maj7 ", "D:maj7 E:min7 A:7 D:maj7 "
        found = self.heard(loop * 4 + up * 4, ((0, 32), (32, 64)))
        self.assertEqual([s["keys"][0]["differs"] for s in found["sections"]], [[], []])

    def test_a_given_key_is_measured_and_changes_nothing_heard(self) -> None:
        chords, sections = "B:min A:maj E:maj A:maj " * 6, ((0, 24), (24, 48))
        heard = self.heard(chords, sections)
        self.assertNotIn((11, True), self.names(heard["key"]["keys"]))
        found = relay.music.home_key.read(self.played(chords), sections, 0, 10_000, (11, True))
        given = found.pop("given")
        self.assertEqual(found, heard)
        self.assertEqual((given["key"]["tonic"], given["key"]["minor"], given["key"]["mode"]), (11, True, "dorian"))
        self.assertEqual([(s["start"], s["key"]["sides"]["third"], s["key"]["differs"]) for s in given["sections"]],
                         [(0, "low", []), (24, "low", [])])

    def test_a_given_key_is_answered_for_its_own_stretch(self) -> None:
        self.made(self.played("B:min A:maj E:maj A:maj " * 6), [(0, 48)])
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        spans = [{"start": 0, "end": 48, "given": {"tonic": 11, "minor": True}}, {"start": 0, "end": 48},
                 {"start": 60, "end": 90, "given": {"tonic": 0, "minor": False}}]
        with patch.object(harness.relay, "media_gate"):
            status, _, answer = harness.call("POST", self.PATH, {"spans": spans})
        self.assertEqual(status, 200, answer)
        given, plain, silent = answer["result"]["spans"]
        self.assertEqual(given["given"]["key"]["mode"], "dorian")
        self.assertNotIn("given", plain)
        self.assertEqual((silent["key"]["reading"], silent["given"]["key"]["mode"], silent["given"]["sections"]), (None, None, []))

    def test_too_close_to_call_gives_both_keys(self) -> None:
        key = self.heard("A:min F:maj C:maj G:maj " * 4)["key"]
        self.assertEqual(key["reading"], "close")
        self.assertEqual(set(self.names(key["keys"])), {(0, False), (9, True)})

    def test_too_few_chords_is_null(self) -> None:
        for chords in ("", "N N N N N N", "C:maj G:7 C:maj", "C:maj C:maj C:maj C:maj C:maj"):
            with self.subTest(chords):
                self.assertEqual(self.heard(chords), {"key": {"reading": None, "keys": []}, "regions": [], "sections": []})

    def test_without_sections_the_chords_still_answer(self) -> None:
        self.made(self.played("C:maj F:maj G:7 C:maj " * 4))
        [found] = self.ask((0, 32))["spans"]
        self.assertEqual((found["key"]["reading"], found["sections"]), ("clear", []))

    def test_chords_not_measured_is_null(self) -> None:
        self.assertEqual(self.ask((0, 60)), {"status": "not_made", "spans": None})
        self.assertFalse((self.bank / relay.bank.REQUESTS).exists())
        self.assertEqual(self.ask((0, 60), bank_root=None), {"status": "not_configured", "spans": None})

    def test_a_malformed_request_is_refused(self) -> None:
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        whole = {"start": 0, "end": 9}
        given = ({"tonic": 12, "minor": True}, {"tonic": 1}, {"tonic": True, "minor": True}, {"tonic": 1, "minor": 0}, None)
        for body in ({}, [], {"spans": 3}, {"spans": []}, {"spans": [3]}, {"spans": [{"start": 2, "end": 1}]},
                     {"spans": [whole], "given": given[0]}, *({"spans": [{**whole, "given": key}]} for key in given)):
            with self.subTest(body=body):
                self.assertEqual(harness.call("POST", self.PATH, body)[0], 400)

    def test_nothing_is_read_before_the_gate(self) -> None:
        harness = self.harness(bank_root=self.bank, enrichment_config=self.tmp / "enrichment.json")
        with patch.object(harness.relay, "media_gate", side_effect=relay.Refused("media_forbidden", "no")), \
             patch.object(relay.music.home_key, "of", side_effect=AssertionError("read past the gate")):
            self.assertEqual(harness.call("POST", self.PATH, {"spans": [{"start": 0, "end": 1}]})[0], 403)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg makes the copies")
class SmallCopyChecks(Fixture):
    """The small copies of tracks and practice renders (ADR 0135)."""
    DIGEST = "sha256:" + "5" * 64
    FEATURES = ("stems/bass", "stems/drums", "stems-6s/guitar")

    def setUp(self) -> None:
        super().setUp()
        self.root = private(self.tmp / "derived")
        tone = self.tmp / "tone.flac"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:r=44100:d=2", "-ac", "2", str(tone)],
                       check=True)
        self.tone = tone.read_bytes()
        self.key = bank_entry(self.root, self.DIGEST, "stems", {"bass": self.tone, "drums": self.tone})
        # A renderer that answers with one of the tracks it is given.
        renderer = self.tmp / "render.py"
        renderer.write_text("import json, shutil, sys\ngiven = json.load(open(sys.argv[1]))\n"
                            "shutil.copyfile(sorted(given['inputs'].values())[0], sys.argv[2])\n")
        self.renderers = {"practice-test": {"version": "1", "command": [sys.executable, str(renderer)]}}

    def relay_of(self, **options) -> RelayHarness:
        harness = self.harness(media_root=self.root, bank_root=self.root, practice_features=self.FEATURES,
                               renderers=self.renderers, **options)
        gate = patch.object(harness.relay, "media_gate")
        gate.start()
        self.addCleanup(gate.stop)
        return harness

    def fetch(self, harness: RelayHarness, path: str, first: int, last: int) -> tuple[int, str, bytes]:
        request = urllib.request.Request(harness.base + path, headers={
            "Tailscale-User-Login": LOGIN, "Range": f"bytes={first}-{last}"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers["Content-Type"], response.read()

    def test_a_track_offers_its_copy_only_where_one_is_made(self) -> None:
        harness = self.relay_of()
        route = f"/media/{self.DIGEST}/bank/stems/bass/listen"
        _, _, answer = harness.call("GET", f"/media/{self.DIGEST}/bank")
        self.assertEqual([("listen" in f) for f in answer["result"]["features"]], [False, False])
        status, _, answer = harness.call("GET", route)
        self.assertEqual((status, answer["error"]["code"]), (404, "media_not_derived"))
        copy = relay.derived.track_copy(self.root, self.DIGEST, "stems", self.key, "bass")
        relay.practice.media.small_copy(
            relay.bank.entry_directory(self.root, self.DIGEST, "stems", self.key) / "bass.flac", copy)
        _, _, answer = harness.call("GET", f"/media/{self.DIGEST}/bank")
        self.assertEqual({f["name"]: f.get("listen") for f in answer["result"]["features"]},
                         {"stems/bass": route, "stems/drums": None})
        self.assertEqual(self.fetch(harness, route, 4, 7), (206, "audio/mp4", b"ftyp"))
        status, _, answer = harness.call("GET", f"/media/{self.DIGEST}/bank/stems/vocals/listen")
        self.assertEqual((status, answer["error"]["code"]), (404, "feature_not_served"))

    def test_a_ready_render_has_its_copy(self) -> None:
        harness = self.relay_of()
        path = f"/media/{self.DIGEST}/practice"
        body = {"content": self.DIGEST, "stems": {"extractor": "stems", "key": self.key},
                "gains": {"bass": 100, "drums": 100}, "renderer": {"id": "practice-test", "version": "1"}}
        _, _, answer = harness.call("POST", path, body)
        self.assertEqual((answer["result"]["status"], "listen" in answer["result"]), ("rendering", False))
        harness.relay.renderer.work.join()
        _, _, answer = harness.call("POST", path, body)
        self.assertEqual((answer["result"]["status"], answer["result"]["listen"]),
                         ("ready", f"{path}/{answer['result']['key']}/listen"))
        self.assertEqual(self.fetch(harness, answer["result"]["listen"], 4, 7), (206, "audio/mp4", b"ftyp"))

    def test_a_render_whose_copy_fails_is_still_ready(self) -> None:
        harness = self.relay_of()
        path = f"/media/{self.DIGEST}/practice"
        body = {"content": self.DIGEST, "stems": {"extractor": "stems", "key": self.key}, "gains": {"bass": 100},
                "renderer": {"id": "practice-test", "version": "1"}}
        with patch.object(relay.practice.media, "small_copy", side_effect=relay.practice.MediaError("no")), \
             redirect_stderr(io.StringIO()):
            harness.call("POST", path, body)
            harness.relay.renderer.work.join()
        _, _, answer = harness.call("POST", path, body)
        self.assertEqual((answer["result"]["status"], "listen" in answer["result"]), ("ready", False))
        status, _, answer = harness.call("GET", f"{path}/{answer['result']['key']}/listen")
        self.assertEqual((status, answer["error"]["code"]), (404, "media_not_derived"))

    def test_an_extractor_run_by_hand_is_served_and_never_asked_for(self) -> None:
        harness = self.relay_of(bank_scheduler=True, practice_by_hand=("stems-6s",))
        _, _, answer = harness.call("GET", f"/media/{self.DIGEST}/bank")
        self.assertEqual((answer["result"]["missing"], answer["result"]["queued"]), (["stems-6s/guitar"], []))
        status, _, answer = harness.call("GET", f"/media/{self.DIGEST}/bank/stems-6s/guitar")
        self.assertEqual((status, answer["error"]["code"]), (404, "feature_not_made"))
        self.assertFalse((self.root / relay.bank.REQUESTS).exists())
        with self.assertRaisesRegex(ValueError, "practice_by_hand"):
            relay.practice.Features(self.root, ("stems/bass",), None, by_hand=("stems-6s",))


class ConfigChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="relay-config-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.base = {
            "listen": {"host": "127.0.0.1", "port": 8450}, "archive_root": "/a", "door_socket": "/s/door.sock",
            "world_store": "/w", "staging": "/st", "writes": "dry-run", "role": "shadow",
            "origins": [ORIGIN], "callers": {LOGIN: AGENT},
        }

    def load(self, **changes) -> relay.Config:
        path = self.tmp / "relay.json"
        path.write_text(json.dumps({**self.base, **changes}))
        return relay.load_config(path)

    def test_a_valid_configuration_loads(self) -> None:
        self.assertEqual((self.load().callers, self.load().role), ({LOGIN: AGENT}, "shadow"))
        self.assertEqual(self.load(role="scratch", writes="commit").writes, "commit")
        self.assertFalse(self.load().bank_scheduler)
        self.assertTrue(self.load(bank_root="/b", bank_scheduler=True).bank_scheduler)

    def test_enrichment_policy_needs_a_bank_and_an_absolute_operator_path(self) -> None:
        with self.assertRaisesRegex(ValueError, "bank_root"):
            self.load(enrichment_config="/policy.json")
        with self.assertRaisesRegex(ValueError, "absolute"):
            self.load(bank_root="/b", enrichment_config="relative.json")
        self.assertEqual(self.load(bank_root="/b", enrichment_config="/policy.json").enrichment_config,
                         Path("/policy.json"))

    def test_refusals(self) -> None:
        for name, changes in {
            "tailnet address": {"listen": {"host": "192.0.2.10", "port": 8450}},
            "all interfaces": {"listen": {"host": "0.0.0.0", "port": 8450}},
            "unknown write mode": {"writes": "on"},
            "no role": {"role": None},
            "unknown role": {"role": "staging"},
            "a committing shadow": {"writes": "commit"},
            "plain http origin": {"origins": ["http://review.example.test"]},
            "no callers": {"callers": {}},
            "caller without an agent": {"callers": {LOGIN: "not-an-agent"}},
            "two agents and no circle": {"callers": {LOGIN: AGENT, "other@example.test": OTHER}},
            "a member who is no caller": {"callers": {LOGIN: AGENT, "other@example.test": OTHER},
                                         "circle": {"destination": "band", "members": [OTHER, THIRD]}},
            "a circle with no members": {"circle": {"destination": "band", "members": []}},
            "an unknown practice feature": {"bank_root": "/b", "practice_features": ["stems/levels"]},
            "practice features without a bank": {"practice_features": ["stems/bass"]},
            "a scheduler without a bank": {"bank_scheduler": True},
            "a scheduler that is not a flag": {"bank_root": "/b", "bank_scheduler": "yes"},
            "a renderer named by a relative path": {"renderers": {"practice": {"version": "1",
                                                                              "command": ["render"]}}},
            "an exporter without a version": {"exporters": {"lead-sheet": {"command": ["/bin/true"]}}},
            "a zero timeout": {"render_timeout_seconds": 0},
            "unknown field": {"funnel": True},
        }.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.load(**changes)

    def test_a_circle_names_the_operator_by_who_is_not_a_member(self) -> None:
        config = self.load(callers={LOGIN: AGENT, "other@example.test": OTHER},
                           circle={"destination": "band", "members": [OTHER]})
        self.assertEqual(relay.access.check_config(config.callers, config.circle)[0], AGENT)
        # Anchor: without the circle the same callers are refused.
        with self.assertRaises(ValueError):
            self.load(callers={LOGIN: AGENT, "other@example.test": OTHER})

    def test_practice_features_installed_renderers_and_exporters_load(self) -> None:
        config = self.load(bank_root="/b", practice_features=["stems/bass", "stems/drums"],
                           renderers={"practice-test": {"version": "1", "command": ["/usr/bin/env", "true"]}},
                           exporters={"lead-sheet": {"version": "1.2", "command": ["/usr/bin/env", "true"]}})
        self.assertEqual((config.practice_features, set(config.renderers), set(config.exporters)),
                         (("stems/bass", "stems/drums"), {"practice-test"}, {"lead-sheet"}))

    def test_the_derived_media_root_is_optional(self) -> None:
        # The deployed relay's configuration predates media and must still load.
        self.assertIsNone(self.load().media_root)
        self.assertEqual(self.load(media_root="/m").media_root, Path("/m"))
        for value in (None, 7, ["/m"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.load(media_root=value)

    def test_staging_must_be_private(self) -> None:
        staging = self.tmp / "staging"
        staging.mkdir(mode=0o755)
        staging.chmod(0o755)
        with self.assertRaises(ValueError):
            relay.private_directory(staging)
        staging.chmod(0o700)
        relay.private_directory(staging)

    def test_the_archive_manifest_must_name_the_archive(self) -> None:
        root = fake_archive(self.tmp / "archive")
        self.assertEqual(relay.read_archive_manifest(root), (ARCHIVE_ID, "archive/0.0.6"))
        (root / "archive.json").write_text("{}")
        with self.assertRaises(ValueError):
            relay.read_archive_manifest(root)


class QueryChecks(Fixture):
    def setUp(self) -> None:
        super().setUp()
        self.archive_root = fake_archive(self.tmp / "archive")
        self.store = self.tmp / "world-store"
        world.rebuild_store(self.archive_root, self.store, export_file=BOOTSTRAP_EXPORT)
        self.version = world.PROJECTION_VERSION

    def ask(self, harness: RelayHarness, query: str, **extra) -> tuple[int, dict]:
        status, _, answer = harness.call("POST", "/world/query", {"query": query, "projection": self.version, **extra})
        return status, answer

    def test_internal_request_records_are_one_complete_world_generation(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        generation, snapshot, records = harness.relay.queries.records(self.version)
        expected = world._read_current(self.store)
        self.assertEqual(snapshot, expected.snapshot)
        self.assertEqual(generation, world.selected_generation(self.store, self.version))
        projected = relay.view_records.records(expected)
        self.assertEqual({r["revision_id"] for r in records}, {r["revision_id"] for r in projected})
        self.assertTrue(all("head" in r for r in records))

    def test_select_answers_standard_results_from_the_selected_generation(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        status, answer = self.ask(harness, "SELECT (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } }")
        self.assertEqual(status, 200)
        expected = world._read_current(self.store)
        result = answer["result"]
        self.assertEqual((result["snapshot"], result["projection"], result["media_type"]),
                         (expected.snapshot, self.version, "application/sparql-results+json"))
        [row] = result["data"]["results"]["bindings"]
        self.assertEqual(row["n"]["datatype"], "http://www.w3.org/2001/XMLSchema#integer")
        self.assertGreater(int(row["n"]["value"]), 0)
        self.assertEqual(answer["archive"]["projections"], [self.version])

    def test_construct_answers_n_triples(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        status, answer = self.ask(harness, "CONSTRUCT { ?s ?p ?o } WHERE { GRAPH ?g { ?s ?p ?o } } LIMIT 3")
        self.assertEqual((status, answer["result"]["media_type"]), (200, "application/n-triples"))
        self.assertEqual(len(answer["result"]["data"].strip().splitlines()), 3)

    def test_construct_answers_the_format_asked_for(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        text = "CONSTRUCT { ?s ?p ?o } WHERE { GRAPH ?g { ?s ?p ?o } } ORDER BY ?s ?p ?o LIMIT 3"
        _, baseline = self.ask(harness, text)
        expected = set(parse(baseline["result"]["data"].encode(), format=RdfFormat.N_TRIPLES))
        self.assertEqual(len(expected), 3)
        for media_type, rdf_format in (("text/turtle", RdfFormat.TURTLE), ("application/ld+json", RdfFormat.JSON_LD)):
            with self.subTest(media_type):
                status, answer = self.ask(harness, text, rdf_format=media_type)
                self.assertEqual((status, answer["result"]["media_type"]), (200, media_type))
                data = answer["result"]["data"]
                data = data if isinstance(data, str) else json.dumps(data)
                self.assertEqual(set(parse(data.encode(), format=rdf_format)), expected)
        status, answer = self.ask(harness, text, rdf_format="application/rdf+xml")
        self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))

    def test_the_projection_is_required_and_must_be_served(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        status, _, answer = harness.call("POST", "/world/query", {"query": "ASK {}"})
        self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))
        status, _, answer = harness.call("POST", "/world/query", {"query": "ASK {}", "projection": "6"})
        self.assertEqual((status, answer["error"]["code"]), (400, "request_malformed"))
        status, answer = self.ask(harness, "ASK {}", projection=self.version - 1)
        self.assertEqual((status, answer["error"]["code"]), (404, "projection_not_served"))

    def test_updates_and_federation_cannot_run(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        status, answer = self.ask(harness, "INSERT DATA { <urn:x> <urn:y> <urn:z> }")
        self.assertEqual((status, answer["error"]["code"]), (400, "query_invalid"))
        status, answer = self.ask(harness, "SELECT * WHERE { SERVICE <http://192.0.2.1/> { ?s ?p ?o } }")
        self.assertEqual((status, answer["error"]["code"]), (400, "query_refused"))
        status, answer = self.ask(harness, "ASK { <urn:x> <urn:y> <urn:z> }")
        self.assertEqual((status, answer["result"]["data"]), (200, {"head": {}, "boolean": False}))

    def test_an_overrunning_query_is_stopped_and_the_next_one_runs(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store, query_timeout_seconds=1e-6,
                               query_workers=1)
        status, answer = self.ask(harness, "ASK {}")
        self.assertEqual((status, answer["error"]["code"]), (504, "query_timeout"))
        [worker] = harness.relay.queries.workers
        self.assertIsNone(worker.process)
        worker.timeout = 30
        self.assertEqual(self.ask(harness, "ASK {}")[0], 200)

    def test_row_limit(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store, max_rows=1)
        status, answer = self.ask(harness, "SELECT ?s WHERE { GRAPH ?g { ?s ?p ?o } }")
        self.assertEqual((status, answer["error"]["code"]), (422, "query_too_many_rows"))

    def test_a_missing_store_is_unavailable_not_empty(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.tmp / "absent")
        status, answer = self.ask(harness, "ASK {}")
        self.assertEqual((status, answer["error"]["code"]), (503, "world_unavailable"))


@needs_door
class DoorChecks(Fixture):
    """The relay's staged proposals are accepted by the real Door service."""

    def setUp(self) -> None:
        super().setUp()
        self.root = self.tmp / "archive"
        for variable, program in (("ARCHIVE_GIT_EXECUTABLE", "git"), ("ARCHIVE_GIT_ANNEX_EXECUTABLE", "git-annex")):
            found = shutil.which(program)
            self.assertIsNotNone(found, f"Door tests need {program} on PATH")
            os.environ.setdefault(variable, os.path.realpath(found))
        # An uninstalled build reads its specification from this source tree.
        os.environ.setdefault("archive_datadir", str(ROOT))
        initialized = subprocess.run([ARCHIVE, "init", "--operator", "alice", str(self.root)],
                                     capture_output=True, text=True)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        self.archive_id = json.loads(initialized.stdout)["archive_id"]
        # Door refuses a record whose spec selects a context the archive
        # does not hold, so drafts follow the archive's own specification.
        self.spec = json.loads((self.root / "archive.json").read_text())["spec"]
        self.socket = private(self.tmp / "door") / "door.sock"
        self.door = subprocess.Popen([DOOR, "serve", "--socket", str(self.socket)], cwd=self.root,
                                     stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop_door)
        for _ in range(200):
            if self.socket.exists():
                break
            time.sleep(0.05)
        self.assertTrue(self.socket.exists(), "door serve did not start")
        self.store = self.tmp / "world-store"

    def stop_door(self) -> None:
        self.door.terminate()
        self.door.wait(timeout=30)

    def head(self) -> str:
        return subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()

    def harness(self, **options) -> RelayHarness:
        return super().harness(archive_root=self.root, door_socket=self.socket, world_store=self.store,
                               archive_command=ARCHIVE, **options)

    def test_health_is_healthy_when_door_and_world_answer(self) -> None:
        world.refresh_served(self.root, self.store, archive_command=ARCHIVE)
        status, _, answer = self.harness().call("GET", "/health")
        self.assertEqual((status, answer["ok"], answer["result"]["healthy"]), (200, True, True))
        self.assertEqual((answer["archive"]["archive_id"], answer["archive"]["role"]), (self.archive_id, "shadow"))

    def test_a_dry_run_is_predicted_and_writes_nothing(self) -> None:
        harness = self.harness()
        before = self.head()
        status, _, answer = harness.call("POST", "/door/admit-dry-run", entity_proposal(self.archive_id, "dry", spec=self.spec))
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["result"]["door"]["status"], "predicted")
        self.assertEqual(len(answer["result"]["door"]["revision_ids"]), 1)
        self.assertEqual(self.head(), before)
        self.assertEqual(list(harness.config.staging.iterdir()), [])
        status, _, _ = harness.call("POST", "/door/admit", entity_proposal(self.archive_id, "dry", spec=self.spec))
        self.assertEqual(status, 403)
        self.assertEqual(self.head(), before)

    def test_doors_refusal_codes_are_passed_on(self) -> None:
        harness = self.harness()
        proposal = entity_proposal(self.archive_id, "refused", spec=self.spec)
        proposal["manifest"]["identities"][0]["name"] = "not-the-allocated-name"
        status, _, answer = harness.call("POST", "/door/admit-dry-run", proposal)
        self.assertEqual((status, answer["error"]["code"]), (422, "proposal_refused"))
        validate_service({"ok": False, "error": answer["error"]})

    def test_a_stale_expected_head_is_a_conflict(self) -> None:
        harness = self.harness(writes="commit", role="scratch")
        first = entity_proposal(self.archive_id, "renamed", spec=self.spec)
        status, _, committed = harness.call("POST", "/door/admit", first)
        self.assertEqual(status, 200, committed)
        [revision] = committed["result"]["door"]["revision_ids"]
        draft = dict(first["records"]["records/entity.json"])
        draft.update(payload={"kind": "person", "label": "renamed again"},
                     supersedes=[{"role": "supersedes", "id": draft["object_id"], "revision_id": revision}])
        def revise(expected: str) -> dict:
            return {"manifest": {"protocol": "archive-admission/1", "records": ["records/entity.json"],
                                 "identities": [], "contents": [],
                                 "expected_heads": [{"object_id": draft["object_id"], "revision_id": expected}]},
                    "records": {"records/entity.json": draft}}
        status, _, answer = harness.call("POST", "/door/admit-dry-run", revise("sha256:" + "0" * 64))
        self.assertEqual((status, answer["error"]["code"]), (409, "expected_head_stale"))
        # Anchor: the same proposal with the current head is accepted.
        self.assertEqual(harness.call("POST", "/door/admit-dry-run", revise(revision))[0], 200)

    def test_a_commit_is_read_back_through_world(self) -> None:
        harness = self.harness(writes="commit", role="scratch")
        before = self.head()
        proposal = entity_proposal(self.archive_id, "committed", spec=self.spec)
        predicted = harness.call("POST", "/door/admit-dry-run", proposal)[2]["result"]["door"]["revision_ids"]
        status, _, answer = harness.call("POST", "/door/admit", proposal)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["result"]["door"]["status"], "committed")
        self.assertEqual(answer["result"]["door"]["revision_ids"], predicted)
        after = self.head()
        self.assertNotEqual(after, before)
        self.assertEqual((answer["result"]["world"]["status"], answer["result"]["world"]["snapshot"]), ("refreshed", after))
        revision = f"<{self.archive_id}#revision={predicted[0]}>"
        status, _, read = harness.call("POST", "/world/query", {"query": f"ASK {{ GRAPH ?g {{ {revision} ?p ?o }} }}",
                                                                "projection": world.PROJECTION_VERSION})
        self.assertEqual((status, read["result"]["snapshot"], read["result"]["data"]["boolean"]), (200, after, True))
        # A retry of the identical proposal is Door's retry, not a second write.
        status, _, again = harness.call("POST", "/door/admit", proposal)
        self.assertEqual((status, again["result"]["door"]["retry"], self.head()), (200, True, after))

    def test_a_claim_world_cannot_read_is_said_after_a_save_and_in_health(self) -> None:
        """ADR 0142: the save stands, and World goes on without the claim."""
        harness = self.harness(writes="commit", role="scratch")
        with patch.object(world, "unread_claims", return_value=2):
            _, _, answer = harness.call("POST", "/door/admit", entity_proposal(self.archive_id, "unread", spec=self.spec))
            _, _, health = harness.call("GET", "/health")
        self.assertEqual((answer["result"]["world"]["status"], answer["result"]["world"]["unread"]), ("refreshed", 2))
        self.assertEqual((health["result"]["world"]["status"], health["result"]["world"]["unread"]), ("ok", 2))
        _, _, health = harness.call("GET", "/health")
        self.assertNotIn("unread", health["result"]["world"])

    def test_a_failed_refresh_after_a_commit_is_reported_stale(self) -> None:
        harness = self.harness(writes="commit", role="scratch")
        with patch.object(world, "refresh_served", side_effect=world.ProjectionError("store is broken")):
            status, _, answer = harness.call("POST", "/door/admit", entity_proposal(self.archive_id, "stale", spec=self.spec))
        self.assertEqual((status, answer["result"]["door"]["status"]), (200, "committed"))
        self.assertEqual(answer["result"]["world"], {"status": "stale", "detail": "ProjectionError: store is broken"})


def writable(path: Path) -> None:
    """Make a tree removable: git-annex leaves its object directories read-only."""
    for directory, _, _ in os.walk(path):
        os.chmod(directory, 0o700)


# The fixture's lyric document with its second line edited; every line, word
# and character offset the fixture's lyric claims name is still there.
EDITED_LYRICS = "Fixture line one\nFixture line two, edited\n".encode()
SAVED_AT = "2026-10-20T12:00:00Z"
LYRIC_CLAIMS = {("archive.claim/timed_lyrics", "1"), ("archive.claim/underlay", "1")}
STALE_LYRIC_LINKS = {"view": "archive.view/stale_lyric_links", "version": "1", "subject": {}}


@needs_door
class CoherentSaveChecks(Fixture):
    """One save is one admission (ADR 0113, "One coherent save"). On the
    published fixture archive, built through the real Door, the operator
    edits a line of the words and a note and saves everything that changed
    at once: the staged document and its source claim, a notes correction,
    the lyric claims re-asserted against both, a melody, an underlay, and
    the lead sheet's next revision, each pinned by the revision identifier
    the batch gives it. A save made from a stale read lands nothing, and an
    identical retry writes nothing."""

    @classmethod
    def setUpClass(cls) -> None:
        """Build the fixture archive once: it takes most of a test's time.
        Each test saves to a copy of its own."""
        super().setUpClass()
        built_in = Path(tempfile.mkdtemp(prefix="relay-built-"))
        cls.addClassCleanup(shutil.rmtree, built_in, ignore_errors=True)
        cls.addClassCleanup(writable, built_in)
        for variable, program in (("ARCHIVE_GIT_EXECUTABLE", "git"), ("ARCHIVE_GIT_ANNEX_EXECUTABLE", "git-annex")):
            os.environ.setdefault(variable, os.path.realpath(shutil.which(program)))
        os.environ.setdefault("archive_datadir", str(ROOT))
        cls.built = built_in / "archive"
        built = subprocess.run([sys.executable, str(ROOT / "fixture/build.py"), str(cls.built),
                                "--door", DOOR, "--archive", ARCHIVE], capture_output=True, text=True)
        if built.returncode != 0:
            raise RuntimeError(f"fixture builder failed: {built.stderr}")
        cls.manifest = built.stdout

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(writable, self.tmp)
        self.root = self.tmp / "archive"
        shutil.copytree(self.built, self.root, symlinks=True)
        manifest = json.loads(self.manifest)
        self.archive_id, self.operator, self.objects = manifest["archive_id"], manifest["operator_id"], manifest["objects"]
        self.spec = json.loads((self.root / "archive.json").read_text())["spec"]
        self.installed = {}
        for path in (self.root / "contracts").glob("sha256-*.json"):
            bundle = json.loads(path.read_bytes())
            self.installed[(bundle["id"], bundle["version"])] = "sha256:" + path.stem.removeprefix("sha256-")
        self.socket = private(self.tmp / "door") / "door.sock"
        door = subprocess.Popen([DOOR, "serve", "--socket", str(self.socket)], cwd=self.root, stderr=subprocess.DEVNULL)
        self.addCleanup(door.wait, 30)
        self.addCleanup(door.terminate)
        for _ in range(200):
            if self.socket.exists():
                break
            time.sleep(0.05)
        self.assertTrue(self.socket.exists(), "door serve did not start")
        self.store = self.tmp / "world-store"
        world.refresh_served(self.root, self.store, archive_command=ARCHIVE)
        self.relay = self.harness(archive_root=self.root, door_socket=self.socket, world_store=self.store,
                                  archive_command=ARCHIVE, writes="commit", role="scratch",
                                  callers={LOGIN: self.operator})

    def head(self) -> str:
        return subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()

    def records(self) -> list[dict]:
        """Every record revision of World's selected generation, as views read them."""
        return list(relay.access.load(self.store, world.PROJECTION_VERSION, self.operator, None,
                                      date.today()).by_revision.values())

    def test_a_new_review_claim_is_atomic_against_a_referenced_selection_head(self) -> None:
        selection = next(r for r in self.records() if r["head"] and any(
            c["id"] == "archive.claim/audio_selection" and c["version"] == "2"
            for c in r.get("contracts", [])))
        target, revision = selection["object_id"], selection["revision_id"]

        def title(name: str) -> dict:
            object_id = allocated(self.archive_id, "archive.claim/selection_title", name)
            return {"manifest": {"protocol": "archive-admission/1", "records": ["records/title.json"],
                    "identities": [{"object_id": object_id, "namespace": "archive.claim/selection_title", "name": name}],
                    "contents": [], "expected_heads": [{"object_id": object_id, "revision_id": None}],
                    "expected_reference_heads": [{"object_id": target, "revision_id": revision}]},
                    "records": {"records/title.json": self.draft(object_id, "claim", {"title": name},
                        [{"role": "selection", "id": target, "revision_id": revision}],
                        ("archive.claim/selection_title", "1"))}}

        saved, pending = title("guard-saved"), title("guard-pending")
        status, _, predicted = self.relay.call("POST", "/door/admit-dry-run", saved)
        self.assertEqual(status, 200, predicted)
        status, _, committed = self.relay.call("POST", "/door/admit", saved)
        self.assertEqual(status, 200, committed)
        self.assertEqual(committed["result"]["door"]["revision_ids"], predicted["result"]["door"]["revision_ids"])
        self.assertEqual(self.relay.call("POST", "/door/admit-dry-run", pending)[0], 200)

        payload = json.loads(json.dumps(selection["payload"]))
        payload["tracks"][0]["pieces"][0]["start_sample"] += 1
        edit = self.draft(target, "claim", payload, selection["refs"],
                          ("archive.claim/audio_selection", "2"), supersedes=revision)
        edit["by"] = "pkg:generic/another-review-writer@0"
        competing = {"manifest": {"protocol": "archive-admission/1", "records": ["records/edit.json"],
                     "identities": [], "contents": [],
                     "expected_heads": [{"object_id": target, "revision_id": revision}]},
                     "records": {"records/edit.json": edit}}
        status, _, changed = self.relay.call("POST", "/door/admit", competing)
        self.assertEqual(status, 200, changed)
        before = self.head(), len(self.records())
        annex_before = subprocess.run(["git", "-C", str(self.root), "rev-parse", "refs/heads/git-annex"],
                                      capture_output=True, text=True, check=True).stdout
        for route in ("/door/admit-dry-run", "/door/admit"):
            status, _, refused = self.relay.call("POST", route, pending)
            self.assertEqual((status, refused["error"]["code"]), (409, "expected_head_stale"), refused)
            self.assertNotIn(changed["result"]["door"]["revision_ids"][0], refused["error"]["message"])
            self.assertEqual((self.head(), len(self.records())), before)
        status, _, retried = self.relay.call("POST", "/door/admit", saved)
        self.assertEqual(status, 200, retried)
        self.assertTrue(retried["result"]["door"]["retry"])
        self.assertEqual(retried["result"]["door"]["revision_ids"], committed["result"]["door"]["revision_ids"])
        self.assertEqual((self.head(), len(self.records())), before)
        annex_after = subprocess.run(["git", "-C", str(self.root), "rev-parse", "refs/heads/git-annex"],
                                     capture_output=True, text=True, check=True).stdout
        self.assertEqual(annex_after, annex_before)
        # Omitting an optional guard intentionally retains historical-reference behavior.
        del pending["manifest"]["expected_reference_heads"]
        self.assertEqual(self.relay.call("POST", "/door/admit-dry-run", pending)[0], 200)

    def stale(self) -> list[dict]:
        status, _, answer = self.relay.call("POST", "/world/view", STALE_LYRIC_LINKS)
        self.assertEqual(status, 200, answer)
        return answer["result"]["answer"]["stale"]

    def draft(self, object_id: str, shape: str, payload: dict, refs: list[dict],
              contract: tuple[str, str] | None = None, supersedes: str | None = None) -> dict:
        draft = {"spec": self.spec, "object_id": object_id, "shape": shape, "by": "pkg:generic/archive-relay-test@0",
                 "agent": self.operator, "payload": payload, "refs": refs,
                 "supersedes": [] if supersedes is None else
                 [{"role": "supersedes", "id": object_id, "revision_id": supersedes}]}
        if contract is not None:
            draft["contracts"] = [{"id": contract[0], "version": contract[1], "digest": self.installed[contract]}]
        return draft

    def save(self, row: dict) -> tuple[dict, dict[str, str], dict[str, str]]:
        """The editor's save, in ADR 0113's dependency order, from the heads
        World holds now: the proposal, the new revision of the lead sheet
        and the words, and each lyric claim revision it re-asserts with the
        revision that re-asserts it."""
        heads = {r["object_id"]: r for r in self.records() if r["head"]}
        fixture = {key: heads[entry["object_id"]] for key, entry in self.objects.items() if entry["object_id"] in heads}
        drafts, identities, expected = [], [], []
        moved: dict[str, dict[str, str]] = {}  # a pinned revision, and the one the save pins instead

        def pin(draft: dict) -> dict[str, str]:
            return {"id": draft["object_id"], "revision_id": relay.access.revision_of(draft)}

        def new(name: str, namespace: str, shape: str, payload: dict, refs: list[dict],
                contract: tuple[str, str] | None = None) -> dict[str, str]:
            object_id = allocated(self.archive_id, namespace, "relay-save-" + name)
            drafts.append(self.draft(object_id, shape, payload, refs, contract))
            identities.append({"object_id": object_id, "namespace": namespace, "name": "relay-save-" + name})
            expected.append({"object_id": object_id, "revision_id": None})
            return pin(drafts[-1])

        def ref(role: str, target: dict) -> dict:
            return {"role": role, "id": target.get("id", target.get("object_id")), "revision_id": target["revision_id"]}

        def revise(old: dict, payload: dict | None = None) -> dict[str, str]:
            """The next revision of one of the operator's claims, its pins
            moved to what this save makes (a payload's carried_by too)."""
            text = json.dumps(old["payload"] if payload is None else payload)
            for before, after in moved.items():
                text = text.replace(before, after["revision_id"])
            refs = [ref(r["role"], moved.get(r["revision_id"], r)) for r in old["refs"]]
            drafts.append(self.draft(old["object_id"], "claim", json.loads(text), refs, tuple(old["contract"]),
                                     supersedes=old["revision_id"]))
            expected.append({"object_id": old["object_id"], "revision_id": old["revision_id"]})
            return pin(drafts[-1])

        work, old_lyrics, sung = fixture["work-a"], fixture["lyrics"], fixture["notes-sung"]
        # 1. The edited words, staged, and what they are.
        document = new("lyrics", "archive.core/artifact", "artifact",
                       {"content": {"digest": row["digest"], "size": row["size"]}}, [])
        new("lyrics-source", "archive.claim/document_source", "claim",
            {"media_type": "text/plain", "kinds": ["lyrics"], "filename": "lyrics.txt", "retrieved_at": SAVED_AT},
            [ref("document", document), ref("work", work), ref("derived_from", old_lyrics)],
            ("archive.claim/document_source", "1"))
        moved[old_lyrics["revision_id"]] = document
        # 2. The music: a correction of the sung notes (a pitch, its onsets
        # kept), and the tune measured again, on the open form's bars.
        notes = dict(sung["payload"], notes=[dict(note) for note in sung["payload"]["notes"]])
        notes["notes"][1]["pitch"] = 60
        corrected = new("notes", "archive.claim/notes", "claim", notes,
                        [ref(r["role"], r) for r in sung["refs"]] + [ref("corrects", sung)], ("archive.claim/notes", "1"))
        moved[sung["revision_id"]] = corrected
        measured = fixture["melody-measured"]
        tune = dict(measured["payload"], notes=[dict(note) for note in measured["payload"]["notes"]])
        tune["notes"][0]["pitch"] = 65
        melody = new("melody", "archive.claim/melody", "claim", tune, [ref(r["role"], r) for r in measured["refs"]],
                     ("archive.claim/melody", "2"))
        # 3. Every lyric link to the old words or notes, re-asserted.
        reasserted = {}
        for old in sorted(heads.values(), key=lambda r: r["revision_id"]):
            if tuple(old.get("contract") or ()) in LYRIC_CLAIMS and any(r["revision_id"] in moved for r in old["refs"]):
                reasserted[old["revision_id"]] = revise(old)["revision_id"]
        underlay = new("underlay", "archive.claim/underlay", "claim", {
            "label": "Verse 1", "lines": [{"line": 1, "words": [{"word": 1, "items": [0]}, {"word": 2, "items": [1, 2]}]},
                                          {"line": 2, "words": [{"word": 1, "items": [3]}]}]},
            [ref("melody", melody), ref("document", document)], ("archive.claim/underlay", "1"))
        # 4. The lead sheet's next revision, showing the new tune and words.
        sheet = fixture["lead-sheet-v2"]
        moved.update({fixture["melody-measured"]["revision_id"]: melody, fixture["underlay-verse"]["revision_id"]: underlay})
        saved = revise(sheet, dict(sheet["payload"], label="Fixture chart, words edited"))
        paths = [f"records/{index:02d}.json" for index in range(len(drafts))]
        proposal = {"manifest": {"protocol": "archive-admission/1", "records": paths, "identities": identities,
                                 "contents": [row], "expected_heads": expected},
                    "records": dict(zip(paths, drafts))}
        return proposal, {"lead-sheet-v2": saved["revision_id"], "lyrics": document["revision_id"]}, reasserted

    def test_a_save_lands_whole_once_and_never_from_a_stale_read(self) -> None:
        records = self.records()
        sheet = next(r for r in records if r["object_id"] == self.objects["lead-sheet-v2"]["object_id"] and r["head"])
        # Anchor: the fixture leaves no lyric link behind.
        self.assertEqual(self.stale(), [])
        status, _, staged = self.relay.call("POST", "/documents/stage", {
            "media_type": "text/plain", "content": base64.b64encode(EDITED_LYRICS).decode(), "filename": "lyrics.txt"})
        self.assertEqual(status, 200, staged)
        row = {key: staged["result"][key] for key in ("digest", "size", "annex_key", "staging_remote")}
        proposal, saved, reasserted = self.save(row)
        # The timed lyrics, the syllables on the sung notes, and both underlays.
        self.assertEqual(len(reasserted), 4)
        before = self.head()
        status, _, answer = self.relay.call("POST", "/door/admit", proposal)
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["result"]["door"]["status"], answer["result"]["world"]["status"]),
                         ("committed", "refreshed"))
        after = self.head()
        self.assertNotEqual(after, before)
        self.assertEqual(len(answer["result"]["door"]["revision_ids"]), len(proposal["records"]))
        records = self.records()
        heads = {r["revision_id"] for r in records if r["head"]}
        self.assertIn(saved["lead-sheet-v2"], heads)
        self.assertFalse(heads & set(reasserted))
        # World reads the save back with nothing left behind ...
        self.assertEqual(self.stale(), [])
        # ... and would have listed the words left on the old document had
        # the save not re-asserted them.
        left = documents.stale_lyric_links([r for r in records if r["revision_id"] not in reasserted.values()])
        self.assertEqual({entry["claim"] for entry in left}, set(reasserted))
        self.assertEqual({entry["superseded_by"] for entry in left if entry["role"] == "document"}, {saved["lyrics"]})

        # A save made from the read before the first: the lead sheet it
        # revises has moved on, so nothing of it lands.
        draft = dict(proposal["records"][proposal["manifest"]["records"][-1]])
        draft.update(payload=dict(sheet["payload"], label="Fixture chart, edited elsewhere"),
                     refs=[{"role": r["role"], "id": r["id"], "revision_id": r["revision_id"]} for r in sheet["refs"]],
                     supersedes=[{"role": "supersedes", "id": sheet["object_id"], "revision_id": sheet["revision_id"]}])
        stale = {"manifest": {"protocol": "archive-admission/1", "records": ["records/00.json"], "identities": [],
                              "contents": [], "expected_heads": [{"object_id": sheet["object_id"],
                                                                  "revision_id": sheet["revision_id"]}]},
                 "records": {"records/00.json": draft}}
        status, _, refused = self.relay.call("POST", "/door/admit", stale)
        self.assertEqual((status, refused["error"]["code"]), (409, "expected_head_stale"))
        self.assertEqual(self.head(), after)
        self.assertEqual(self.records(), records)
        # An identical retry of the first save is Door's retry: nothing is written.
        status, _, again = self.relay.call("POST", "/door/admit", proposal)
        self.assertEqual(status, 200, again)
        self.assertEqual((again["result"]["door"]["retry"], again["result"]["door"]["revision_ids"], self.head()),
                         (True, answer["result"]["door"]["revision_ids"], after))



SLOW = ("SELECT (COUNT(*) AS ?n) WHERE { " + " ".join(
    f"VALUES ?{name} {{ {' '.join(map(str, range(90)))} }}" for name in "abcd") + " }")


class FastReadChecks(QueryChecks):
    """Reads at interactive speed (ADR 0063): cached answers, reads side by
    side, and gzip. Where cost is the point, the tests assert the cost."""

    def setUp(self) -> None:
        super().setUp()
        world.rebuild_store(self.archive_root, self.store, export_file=CHAIN_CUT_EXPORT)

    def bomb(self, harness: RelayHarness) -> None:
        def refuse(*args, **kwargs):
            raise AssertionError("this answer should have come from the cache")
        harness.relay.queries.query = refuse

    def test_a_cached_answer_never_reaches_a_worker(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        text = "SELECT ?s ?p WHERE { GRAPH ?g { ?s ?p ?o } } ORDER BY ?s ?p"
        first = self.ask(harness, text)
        self.assertEqual(first[0], 200)
        self.bomb(harness)
        self.assertEqual(self.ask(harness, text), first)
        # Anchor: the bomb is live, so the second answer above did not pass it.
        self.assertEqual(self.ask(harness, text + " LIMIT 1")[0], 500)
        self.assertEqual(self.ask(harness, text, rdf_format="text/turtle")[0], 500)

    def test_a_new_generation_is_answered_again_and_warmed_ahead_of_its_reader(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        text = "SELECT (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } }"
        harness.relay.warm()  # the warmer's first look only records the generation
        before = self.ask(harness, text)[1]["result"]
        generation = world.selected_generation(self.store, self.version)
        # Anyone's refresh, not only this relay's commit, moves the generation.
        world.rebuild_store(self.archive_root, self.store, export_file=CHAIN_EXPORT)
        moved = world.selected_generation(self.store, self.version)
        self.assertNotEqual(moved, generation)
        self.assertEqual(harness.relay.warm(), 1)
        self.bomb(harness)
        after = self.ask(harness, text)[1]["result"]
        self.assertNotEqual(after["snapshot"], before["snapshot"])
        self.assertNotEqual(after["data"], before["data"])
        # The old generation's answers are dropped, not kept beside the new.
        self.assertEqual({key[1] for key in harness.relay.cache.entries}, {moved})

    def test_the_warmer_notices_a_refresh_by_itself(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        text = "ASK { GRAPH ?g { ?s ?p ?o } }"
        time.sleep(relay.WARM_POLL_SECONDS * 2)
        self.ask(harness, text)
        world.rebuild_store(self.archive_root, self.store, export_file=CHAIN_EXPORT)
        moved = world.selected_generation(self.store, self.version)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not any(key[1] == moved for key in harness.relay.cache.entries):
            time.sleep(0.1)
        self.bomb(harness)
        self.assertEqual(self.ask(harness, text)[0], 200)

    def test_a_question_refused_on_the_new_generation_does_not_stop_warming(self) -> None:
        bootstrap_rows = len(self.ask(self.harness(archive_root=self.archive_root, world_store=self.store),
                                      "SELECT ?s WHERE { GRAPH ?g { ?s ?p ?o } }")[1]["result"]["data"]["results"]["bindings"])
        harness = self.harness(archive_root=self.archive_root, world_store=self.store, max_rows=bootstrap_rows)
        harness.relay.warm()
        growing = "SELECT ?s WHERE { GRAPH ?g { ?s ?p ?o } }"
        steady = "ASK { GRAPH ?g { ?s ?p ?o } }"
        self.assertEqual(self.ask(harness, growing)[0], 200)
        self.assertEqual(self.ask(harness, steady)[0], 200)
        world.rebuild_store(self.archive_root, self.store, export_file=CHAIN_EXPORT)
        # The growing question now has too many rows: warming it is refused,
        # and the steady one is warmed all the same.
        self.assertEqual(harness.relay.warm(), 1)
        self.assertEqual(self.ask(harness, growing)[1]["error"]["code"], "query_too_many_rows")
        self.bomb(harness)
        self.assertEqual(self.ask(harness, steady)[0], 200)

    def small_while_big(self, workers: int) -> tuple[float, float]:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store, query_workers=workers)
        self.ask(harness, "ASK {}")  # start a worker before timing
        big: dict[str, float] = {}

        def ask_big() -> None:
            started = time.monotonic()
            self.assertEqual(self.ask(harness, SLOW)[0], 200)
            big["seconds"] = time.monotonic() - started

        thread = threading.Thread(target=ask_big)
        thread.start()
        time.sleep(0.3)
        started = time.monotonic()
        self.assertEqual(self.ask(harness, "ASK { GRAPH ?g { ?s ?p ?o } }")[0], 200)
        small = time.monotonic() - started
        thread.join()
        return small, big["seconds"]

    def test_a_small_query_is_not_held_up_by_a_big_one(self) -> None:
        small, big = self.small_while_big(workers=3)
        self.assertGreater(big, 1.0)  # anchor: the big query is big
        self.assertLess(small, 0.5)
        # Anchor: with one worker the small query does wait, so the test can tell.
        waited, _ = self.small_while_big(workers=1)
        self.assertGreater(waited, 0.5)

    def test_gzip_when_asked_and_cached_once(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        body = {"query": "SELECT ?s ?p ?o WHERE { GRAPH ?g { ?s ?p ?o } }", "projection": self.version}
        status, plain_headers, plain = harness.call("POST", "/world/query", body)
        self.assertNotIn("Content-Encoding", plain_headers)
        status, headers, packed = harness.call("POST", "/world/query", body, accept_encoding="br, gzip;q=0.8")
        self.assertEqual((status, headers.get("Content-Encoding")), (200, "gzip"))
        self.assertIn("Accept-Encoding", headers.get("Vary", ""))
        self.assertEqual(packed, plain)
        with patch.object(relay.gzip, "compress", side_effect=AssertionError("compressed twice")):
            status, headers, again = harness.call("POST", "/world/query", body, accept_encoding="gzip")
        self.assertEqual((status, headers.get("Content-Encoding"), again), (200, "gzip", plain))
        _, refused_headers, _ = harness.call("POST", "/world/query", body, accept_encoding="gzip;q=0")
        self.assertNotIn("Content-Encoding", refused_headers)

    def test_identical_questions_asked_together_are_answered_once(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        asked: list[str] = []
        real = harness.relay.queries.query

        def counting(sparql, *args):
            asked.append(sparql)
            return real(sparql, *args)

        harness.relay.queries.query = counting
        threads = [threading.Thread(target=self.ask, args=(harness, SLOW)) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(asked, [SLOW])

    def test_a_failed_warming_is_logged_and_the_warmer_goes_on(self) -> None:
        harness = self.harness(archive_root=self.archive_root, world_store=self.store)
        calls = []

        def failing_once() -> int:
            calls.append(time.monotonic())
            if len(calls) == 1:
                raise RuntimeError("store vanished")
            return 0

        with patch.object(harness.relay, "warm", side_effect=failing_once), \
                patch.object(relay.sys, "stderr", new_callable=io.StringIO) as log:
            deadline = time.monotonic() + 10
            while len(calls) < 2 and time.monotonic() < deadline:
                harness.relay.warm_now.set()
                time.sleep(0.05)
        self.assertGreaterEqual(len(calls), 2)
        self.assertTrue(harness.relay.warmer.is_alive())
        self.assertIn("relay: warming failed: RuntimeError: store vanished", log.getvalue())

    def test_accept_encoding_is_read_as_rfc_9110_says(self) -> None:
        cases = {"gzip": True, "GZIP": True, "deflate, gzip;q=0.5": True, "*": True, "gzip;q=0": False,
                 "*;q=0": False, "identity": False, "": False, None: False, "gzip;q=x": False,
                 "*, gzip;q=0": False}
        for header, expected in cases.items():
            with self.subTest(header):
                self.assertEqual(relay.accepts_gzip(header), expected)


class WriteOrderChecks(Fixture):
    """Door sees one request at a time however many arrive (ADR 0056)."""

    def test_door_requests_never_overlap(self) -> None:
        path = private(self.tmp / "slow-door") / "door.sock"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(path))
        listener.listen(8)
        self.addCleanup(listener.close)
        active, most = [0], [0]
        lock = threading.Lock()

        def handle(connection: socket.socket) -> None:
            with connection:
                connection.recv(65536)
                with lock:
                    active[0] += 1
                    most[0] = max(most[0], active[0])
                time.sleep(0.2)
                with lock:
                    active[0] -= 1
                connection.sendall(json.dumps({"ok": False, "error": {
                    "code": "proposal_refused", "message": "refused after a pause"}}).encode() + b"\n")

        def serve() -> None:
            while True:
                try:
                    connection, _ = listener.accept()
                except OSError:
                    return
                threading.Thread(target=handle, args=(connection,), daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        harness = self.harness(door_socket=path)
        statuses: list[int] = []

        def send(n: int) -> None:
            statuses.append(harness.call("POST", "/door/admit-dry-run", entity_proposal(ARCHIVE_ID, f"order-{n}"))[0])

        threads = [threading.Thread(target=send, args=(n,)) for n in range(4)]
        started = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(statuses, [422] * 4)
        self.assertEqual(most[0], 1)
        # Anchor: they were sent together, so taking four turns shows they queued.
        self.assertGreater(time.monotonic() - started, 0.75)


if __name__ == "__main__":
    unittest.main()
