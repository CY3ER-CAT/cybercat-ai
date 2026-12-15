"""Defensive code review: pattern rules plus known-vulnerability lookup through OSV."""
import asyncio
import json
import os
import re
import tomllib
from pathlib import Path

import httpx
from sqlalchemy import delete, select

from app.database.models import Project, SecurityFinding
from app.database.session import db
from app.security import paths
from app.security.gateway import Assessment, Tool, gateway
from app.security.secrets import contains_secret

CODE = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".html", ".yml", ".yaml", ".json", ".toml", ".env", ".sh"}
RULES = [
    ("high", "code-eval", re.compile(r"(?<![\w.])(?:eval|exec)\s*\("), {".py", ".js", ".ts", ".tsx", ".jsx"}, "Runs text as code. Use a parser or a lookup table."),
    ("high", "shell-injection", re.compile(r"shell\s*=\s*True|os\.system\s*\("), {".py"}, "Shell execution. Pass an argument list instead."),
    ("high", "sql-injection", re.compile(r"execute\s*\(\s*(?:f[\"']|[\"'][^\"']*[\"']\s*(?:%|\+))"), {".py"}, "SQL built from strings. Use bound parameters."),
    ("high", "unsafe-deserialize", re.compile(r"pickle\.loads?\(|yaml\.load\((?!.*SafeLoader)"), {".py"}, "Can run code from untrusted data."),
    ("medium", "xss-sink", re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*="), {".js", ".jsx", ".ts", ".tsx", ".html"}, "Unescaped HTML. Sanitise or use text."),
    ("medium", "tls-disabled", re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false"), {".py", ".js", ".ts"}, "Certificate checks are turned off."),
    ("medium", "debug-enabled", re.compile(r"^\s*DEBUG\s*=\s*True|debug\s*=\s*True", re.MULTILINE), {".py"}, "Debug mode must be off in production."),
    ("low", "weak-hash", re.compile(r"hashlib\.(?:md5|sha1)\(|createHash\([\"'](?:md5|sha1)"), {".py", ".js", ".ts"}, "Weak for passwords or signatures."),
]
SKIP = {".git", "node_modules", ".venv", "venv", "dist", "build", "target", "__pycache__", ".next"}


def scan_code(root: Path) -> list[dict]:
    out = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in files:
            path = Path(folder, name)
            if path.suffix not in CODE and not name.startswith(".env") or path.is_symlink() or path.stat().st_size > 500_000:
                continue
            for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                where = f"{path.relative_to(root)}:{number}"
                if len(line) < 2000 and not name.endswith((".example", "lock.json")) and contains_secret(line):
                    out.append({"severity": "high", "rule": "possible-secret", "location": where,
                                "detail": "Looks like a hardcoded credential. Move it out of the code and rotate it."})
                out += [{"severity": sev, "rule": rule, "location": where, "detail": detail}
                        for sev, rule, pattern, suffixes, detail in RULES if path.suffix in suffixes and pattern.search(line)]
    return out


def dependencies(root: Path) -> list[tuple[str, str, str]]:
    """Exact versions only; a version range cannot be checked reliably."""
    found = set()
    lock = root / "package-lock.json"
    if lock.is_file():
        for key, item in json.loads(lock.read_text()).get("packages", {}).items():
            if key and item.get("version"):
                found.add(("npm", key.split("node_modules/")[-1], item["version"]))
    for name in ("uv.lock", "poetry.lock"):
        if (root / name).is_file():
            for item in tomllib.loads((root / name).read_text()).get("package", []):
                if item.get("version"):
                    found.add(("PyPI", item["name"], item["version"]))
    req = root / "requirements.txt"
    if req.is_file():
        found |= {("PyPI", m[1], m[2]) for m in re.finditer(r"^([\w.-]+)(?:\[.*?\])?==([\w.]+)", req.read_text(), re.MULTILINE)}
    return sorted(found)


async def check_dependencies(root: Path) -> list[dict]:
    deps, out = dependencies(root), []
    async with httpx.AsyncClient(timeout=30) as client:
        for i in range(0, len(deps), 500):
            batch = deps[i:i + 500]
            response = await client.post("https://api.osv.dev/v1/querybatch", json={"queries": [
                {"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in batch]})
            response.raise_for_status()
            for (_, name, version), result in zip(batch, response.json()["results"], strict=True):
                if result.get("vulns"):
                    ids = ", ".join(v["id"] for v in result["vulns"][:5])
                    out.append({"severity": "high", "rule": "vulnerable-dependency", "location": f"{name}@{version}",
                                "detail": f"Known advisories: {ids}. Look them up at osv.dev and upgrade."})
    return out


def register() -> None:
    from app.development.files import PathArg

    def assess(args, _ctx):
        path, _ = paths.check(args.path)
        return Assessment(2, f"Security review of {path}", str(path),
                          expected="Sends dependency names and versions to osv.dev; code stays on this computer")

    async def run(args, _ctx) -> str:
        root, _ = paths.check(args.path)
        findings = await asyncio.to_thread(scan_code, root)
        try:
            findings += await check_dependencies(root)
            note = f"{len(dependencies(root))} dependencies checked."
        except (httpx.HTTPError, ValueError) as exc:
            note = f"Dependency check FAILED ({type(exc).__name__}); results cover code only."
        with db() as s:
            project = s.scalar(select(Project).where(Project.path == str(root)))
            if project:
                s.execute(delete(SecurityFinding).where(SecurityFinding.project_id == project.id))
            s.add_all(SecurityFinding(project_id=project.id if project else None, **f) for f in findings)
        rows = "\n".join(f"[{f['severity']}] {f['rule']} {f['location']} - {f['detail']}" for f in findings[:100])
        return f"{len(findings)} findings. {note} Pattern rules can give false positives.\n{rows}"

    gateway.register(Tool("security_scan", "Review a project folder for insecure code and vulnerable dependencies",
                          PathArg, assess, run, 180))
