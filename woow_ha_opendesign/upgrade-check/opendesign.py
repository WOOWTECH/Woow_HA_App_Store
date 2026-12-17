"""WOOW Store #138 hooks. Only upgrade-check/ is mounted in the mock Supervisor."""

import hashlib
import http.client
import json
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

PROJECTS = "/api/projects"
FILENAME = "upgrade-check.txt"
LIMIT = 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("upgrade check failed")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value))
    return value


def fingerprint(*values):
    ids = [identifier(value) for value in values]
    return hashlib.sha256(json.dumps(ids).encode()).hexdigest()


def read_record(path):
    require(path.resolve(strict=True) == path and path.is_file())
    with path.open("rb") as source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT)
    return json.loads(data)


def agent_connect(directory, seed):
    # First boot enables the bundled service asynchronously. Allow the same
    # window as container-paseo-e2e.mjs. An upgrade must already have its IDs.
    deadline = time.monotonic() + 420
    while True:
        try:
            record = read_record(directory / "onboarding.json")
            if record.get("initialized") is True:
                installation = read_record(directory / "state.json")["installationId"]
                return installation, identifier(record["projectId"]), identifier(record["conversationId"])
        except FileNotFoundError:
            pass
        require(seed and time.monotonic() < deadline)
        time.sleep(1)


class OpenDesign:
    def __init__(self):
        url = urlsplit(os.environ["ADDON_URL"])
        # This wrapper has ingress only. Also accept the local offline fixture.
        require(url.hostname == os.environ["ADDON_HOST"])
        require(url.geturl() == f"http://{url.hostname}:{url.port}")
        require((url.hostname, url.port) == ("172.30.33.10", 8099) or url.hostname == "127.0.0.1")
        self.host, self.port = url.hostname, url.port

    def request(self, path, body=None):
        # Direct connection only. No environment proxy, redirects or credentials.
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = {"X-Ingress-Path": "/api/hassio_ingress/woow_upgrade_check",
                   "Sec-Fetch-Site": "same-origin"}
        try:
            if body is None:
                conn.request("GET", path, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                conn.request("POST", path, json.dumps(body), headers)
            response = conn.getresponse()
            require(response.status == 200)
            data = response.read(LIMIT + 1)
            require(len(data) <= LIMIT)
            return data
        finally:
            conn.close()

    def conversations(self, project):
        rows = json.loads(self.request(f"{PROJECTS}/{project}/conversations"))["conversations"]
        return [identifier(row["id"]) for row in rows]


def run(hook):
    checks = []
    try:
        reports = Path(os.environ["REPORT_DIR"])
        require(reports.is_absolute())
        # The Store removes the previous report before invoking a hook.
        with (reports / f"{hook}.json").open("x", encoding="utf-8") as report:
            try:
                exercise(hook == "seed", checks)
            finally:
                json.dump({"checks": checks}, report)
    except Exception:
        # Fail closed even if the report directory itself is unavailable.
        return 1
    return 0


def exercise(seed, checks):

    @contextmanager
    def check(name):
        # The Store publishes both reports and hook output. Never echo exceptions,
        # application responses, session data or the contents of the receipt.
        row = {"name": name, "result": "fail", "detail": "Missing, invalid or changed"}
        checks.append(row)
        yield
        row.update(result="pass", detail="Confirmed on Stable" if seed else "Matches Stable")

    with check("Store phase and isolated receipt"):
        require(os.environ["PHASE"] == ("old" if seed else "new"))
        api = OpenDesign()
        directory = Path(os.environ["DATA_DIR_DATA"]) / "opendesign" / "paseo"
        receipt = Path(os.environ["HOOK_STATE_DIR"]) / "receipt.json"
        require(directory.is_dir() and receipt.parent.is_dir())
        if seed:
            require(not receipt.exists())
            project = str(uuid.uuid4())
        else:
            expected = read_record(receipt)
            project = str(uuid.UUID(expected["project"]))

    name = f"Upgrade check {project}"
    route = f"{PROJECTS}/{project}/files"
    content = f"OpenDesign upgrade fixture {project}\n"
    if seed:
        with check("Create synthetic project and file"):
            api.request(PROJECTS, {"id": project, "name": name, "skipDiscoveryBrief": True})
            api.request(route, {"name": FILENAME, "content": content})

    with check("Agent Connect installation and onboarding conversation"):
        installation, initial_project, initial_chat = agent_connect(directory, seed)
        projects = json.loads(api.request(PROJECTS))["projects"]
        marked = [p for p in projects if (p.get("metadata") or {}).get("woowPaseoInstallation")]
        require(len(marked) == 1 and marked[0]["id"] == initial_project)
        require(initial_chat in api.conversations(initial_project))
        identity = fingerprint(installation, initial_project, initial_chat,
                               marked[0]["metadata"]["woowPaseoInstallation"])
        if not seed:
            require(identity == expected["identity"])

    with check("Claude Code and Codex private CLI homes"):
        # The launcher creates both on first boot, even without a login.
        # Check directory metadata only. Never open or seed real CLI credentials.
        for provider in (".claude", ".codex"):
            home = directory.parent / "home" / provider
            require(home.resolve(strict=True) == home)
            info = home.lstat()
            require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700)

    with check("Synthetic project and initial conversation"):
        require([p["name"] for p in projects if p["id"] == project] == [name])
        conversation, = api.conversations(project)
        chat = fingerprint(conversation)
        if not seed:
            require(chat == expected["chat"])

    with check("Synthetic file contents"):
        require(api.request(f"{route}/{FILENAME}") == content.encode())

    if seed:
        with check("Save independent reference"):
            with receipt.open("x", encoding="utf-8") as target:
                json.dump({"project": project, "chat": chat, "identity": identity}, target)
