"""Build an allowlisted Vercel deployment manifest for release through the official MCP.

Usage: python ops/package_deploy.py TEAM_ID PROJECT_ID MANIFEST_PATH
The normal GitHub workflow uses the same project via the Vercel CLI.
"""
import argparse
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def manifest(team, project):
    files = []
    inputs = [ROOT / name for name in ("manage.py", "queue_worker.py", "pyproject.toml", "uv.lock", ".python-version", "vercel.json",
                                      "harbor_point_data_pack.zip")]
    for folder in ("config","o2c"):
        inputs.extend(sorted(p for p in (ROOT/folder).rglob("*") if p.is_file()
                             and p.suffix in {".py",".html",".css",".js",".svg",".woff2"} and "__pycache__" not in p.parts))
    inputs.append(ROOT / "o2c/console/static/console/public-sans-OFL.txt")
    for p in inputs:
        binary = p.suffix in {".zip", ".woff2"}
        data = base64.b64encode(p.read_bytes()).decode() if binary else p.read_text()
        files.append({"file":p.relative_to(ROOT).as_posix(),"encoding":"base64" if binary else "utf-8","data":data})
    return {"teamId":team, "requestBody":{"name":"harbor-point-o2c","project":project,"files":files,"target":"production"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("team"); parser.add_argument("project"); parser.add_argument("path",type=Path)
    args = parser.parse_args()
    args.path.write_text(json.dumps(manifest(args.team,args.project)))
