"""Release the current allowlisted application through the authenticated Vercel MCP."""
import argparse
import json
import subprocess
import time
from contextlib import contextmanager

from package_deploy import ROOT, manifest


class CodexSession:
    def __init__(self, process):
        self.process = process
        self.sequence = 0
        self.thread = None

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.sequence += 1
        self.send({"id": self.sequence, "method": method, "params": params})
        for line in self.process.stdout:
            message = json.loads(line)
            if message.get("id") != self.sequence:
                continue
            if "error" in message:
                raise RuntimeError(f"{method} failed: {message['error'].get('message', 'RPC error')}")
            return message["result"]
        raise RuntimeError("Codex app-server closed the connection.")

    def vercel(self, tool, arguments):
        response = self.request("mcpServer/tool/call", {
            "threadId": self.thread, "server": "vercel", "tool": tool, "arguments": arguments,
        })
        payload = json.loads(response["content"][0]["text"])
        if response.get("isError") or "result" not in payload:
            raise RuntimeError(f"Vercel {tool} failed. Check the authenticated team and project.")
        return payload["result"]["deployment"]


@contextmanager
def authenticated_mcp():
    args = ["codex", "-c", "mcp_servers.vercel.startup_timeout_sec=100", "app-server", "--listen", "stdio://"]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        try:
            session = CodexSession(process)
            session.request("initialize", {"clientInfo": {"name": "harbor-release", "version": "1.0"},
                                            "capabilities": {"experimentalApi": True}})
            session.send({"method": "initialized"})
            session.thread = session.request("thread/start", {"ephemeral": True, "cwd": str(ROOT)})["thread"]["id"]
            yield session
        finally:
            process.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--target", required=True, choices=["preview", "production"])
    args = parser.parse_args()
    release = manifest(args.team, args.project)
    if args.target == "preview":
        del release["requestBody"]["target"]
    with authenticated_mcp() as session:
        deployment = session.vercel("create_deployment", release)
        identifier = deployment["id"]
        print(f"Submitted {args.target} deployment {identifier}", flush=True)
        deadline = time.monotonic() + 600
        while deployment["readyState"] not in {"READY", "ERROR", "CANCELED"}:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Deployment {identifier} is still building. Check its Vercel status.")
            time.sleep(5)
            deployment = session.vercel("get_deployment", {"idOrUrl": identifier, "teamId": args.team})
        if deployment["readyState"] != "READY":
            raise SystemExit(f"Deployment {identifier} ended in {deployment['readyState']}.")
        print(f"READY https://{deployment['url']}", flush=True)
        for alias in deployment.get("alias", []):
            print(f"https://{alias}")


if __name__ == "__main__":
    main()
