"""Trusted-loopback fixed synthetic fixture. Never prints credentials or state bodies."""
import argparse
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
from pathlib import Path
import ssl

TITLE = "ECS45 synthetic restart fixture"
OP_ID = "345a2664-8f2f-4c1e-97a0-061b09bbc2a1"
PORT = 18767


def probe(mode, credentials, port=PORT):
    context = ssl.create_default_context(cafile=str(credentials / "cert.pem"))
    origin = f"https://127.0.0.1:{port}"
    password = (credentials / "password").read_text(encoding="ascii").strip()
    cookie = csrf = ""

    def api(path, body=None):
        headers = {"Accept": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        if body is not None:
            headers.update({"Origin": origin, "Content-Type": "application/json"})
            if csrf:
                headers["X-CSRF-Token"] = csrf
        conn = HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
        try:
            conn.request("GET" if body is None else "POST", "/api/" + path,
                         None if body is None else json.dumps(body).encode("ascii"), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"probe {path}: HTTP {response.status}")
            raw = response.read(256001)
            if len(raw) > 256000:
                raise ValueError("unexpected response size")
            return json.loads(raw), response.getheader("Set-Cookie", "")
        finally:
            conn.close()

    session, header = api("login", {"password": password, "device_name": "ecs45-synthetic-probe"})
    jar = SimpleCookie()
    jar.load(header)
    item, = jar.values()
    if not item["secure"] or not item["httponly"] or session.get("host_candidate") is not True:
        raise ValueError("not isolated candidate")
    cookie, csrf = item.key + "=" + item.value, session["csrf"]
    try:
        if mode == "write":
            api("agenda", {"op_id": OP_ID, "title": TITLE, "date": "2027-03-23"})
        state, _ = api("state")
        if sum(row.get("title") == TITLE and row.get("date") == "2027-03-23" for row in state["agenda"]) != 1:
            raise ValueError("synthetic fixture not recovered exactly once")
    finally:
        api("logout", {})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("write", "read"))
    mode = parser.parse_args().action
    probe(mode, Path("/etc/amadeus-ecs45"))
    print(json.dumps({"ok": True, "fixture": "ecs45", "action": mode, "verifiedTLS": True}))
