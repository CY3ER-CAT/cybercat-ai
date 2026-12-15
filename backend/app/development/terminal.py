"""Terminal access: argv only (no shell), classified by risk, confined by the macOS sandbox."""
import asyncio
import os
import shlex
import shutil
import signal
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from app.core.config import IS_MAC, IS_WINDOWS, data_dir
from app.security import paths
from app.security.gateway import Assessment, Context, Tool, gateway

READ_GIT = {"status", "diff", "log", "show"}
TESTS = [["pytest"], ["python", "-m", "pytest"], ["python3", "-m", "pytest"], ["uv", "run", "pytest"],
         ["npm", "test"], ["npm", "run", "test"], ["npm", "run", "lint"], ["npm", "run", "build"],
         ["cargo", "test"], ["cargo", "check"], ["ruff", "check"], ["npx", "tsc", "--noEmit"]]
VERSIONED = {"python", "python3", "node", "npm", "git", "uv", "cargo", "rustc", "java", "docker", "ollama", "gh"}
INSTALLERS = {("npm", "install"), ("npm", "ci"), ("npm", "create"), ("pip", "install"), ("pip3", "install"),
              ("uv", "add"), ("uv", "sync"), ("uv", "init"), ("uv", "pip"), ("cargo", "add"), ("cargo", "build"),
              ("cargo", "fetch"), ("git", "clone"), ("git", "fetch"), ("git", "pull")}
EXTERNAL = {"gh", "ssh", "scp", "rsync", "curl", "wget", "nc", "sftp", "ftp", "mail", "sendmail", "twine",
            "vercel", "netlify", "aws", "gcloud", "az", "kubectl", "terraform", "docker"}
DANGEROUS = {"sudo", "su", "doas", "rm", "rmdir", "dd", "mkfs", "diskutil", "shutdown", "reboot", "halt", "kill",
             "killall", "pkill", "chown", "launchctl", "csrutil", "spctl", "tccutil", "defaults", "security",
             "osascript", "nvram", "systemsetup", "networksetup", "crontab", "reg", "sc", "bcdedit", "format",
             "diskpart", "netsh", "schtasks", "icacls", "takeown"}
SHELLS = {"sh", "bash", "zsh", "fish", "cmd", "powershell", "pwsh", "env", "xargs", "nohup", "eval"}


class CommandArgs(BaseModel):
    command: list[str] = Field(min_length=1, description='Program and arguments, e.g. ["npm", "test"]. No shell syntax.')
    cwd: str = Field(description="Folder to run in")


def classify(argv: list[str]) -> tuple[int, bool]:
    """Return (risk level, needs network). Unknown programs are level 3."""
    name = Path(argv[0]).name.lower().removesuffix(".exe")
    rest = argv[1:]
    sub = rest[0] if rest else ""
    if name != argv[0].lower().removesuffix(".exe"):  # ./script or /abs/path is project code, not a known tool
        return (5 if name in DANGEROUS | SHELLS else 3), False
    if name in DANGEROUS or name in SHELLS:
        return 5, False
    if rest in (["--version"], ["-v"], ["version"]) and name in VERSIONED:
        return 2, False
    if name in EXTERNAL:
        return 4, True
    if name == "git":
        if sub in READ_GIT and not any(a.startswith(("--output", "--ext-diff", "--textconv")) for a in rest):
            return 2, False
        if sub == "push":
            return 4, True
        if sub in {"clean", "filter-branch"} or (sub == "reset" and "--hard" in rest):
            return 5, False
    if sub in {"publish", "login", "adduser", "unpublish"}:
        return 4, True
    if any(argv[:len(t)] == t for t in TESTS):
        return 2, False
    return 3, (name, sub) in INSTALLERS or name == "npx"


def _quote(path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_profile(cwd: Path, temp: Path, network: bool, credentials: bool = False) -> str:
    home = Path.home().resolve()
    caches = [home / p for p in (".npm", ".cache", "Library/Caches", ".cargo/registry", ".cargo/git", ".local/share/uv")]
    hidden = [data_dir(), *(home / p for p in (
        ".ssh", ".aws", ".gnupg", ".kube", ".docker", ".netrc", ".config", "Library/Keychains", "Library/Messages",
        "Library/Mail", "Library/Cookies", "Library/Safari", "Library/Application Support/Google",
        "Library/Application Support/Firefox", "Monero"))]
    if credentials:  # an approved external command such as `gh` or `git push` needs its own login
        hidden = [data_dir(), home / "Monero"]
    lines = ["(version 1)", "(allow default)", "(deny file-write*)",
             "(allow file-write* " + " ".join(f"(subpath {_quote(p)})" for p in [cwd, temp, *caches])
             + ' (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/fd/"))',
             "(deny file-write* " + f"(subpath {_quote(paths.APP_ROOT)}))",
             "(deny file-read* file-write* " + " ".join(f"(subpath {_quote(p)})" for p in hidden) + ")",
             "(deny appleevent-send)"]
    if not credentials:
        lines.append('(deny mach-lookup (global-name "com.apple.SecurityServer") '
                     '(global-name "com.apple.securityd.xpc"))')
    if network:  # packages yes, local services (including our own API) no
        lines.append('(deny network-outbound (remote ip "localhost:*"))')
    else:
        lines.append("(deny network*)")
    return "\n".join(lines)


def assess(args: CommandArgs, _ctx: Context) -> Assessment:
    cwd, trusted = paths.check(args.cwd)
    level, network = classify(args.command)
    if IS_WINDOWS or not IS_MAC:  # no sandbox there, so running project code always needs a decision
        trusted, level = False, max(level, 3)
    runs_project_code = any(args.command[:len(t)] == t for t in TESTS)
    if level == 2 and runs_project_code and not trusted:
        level = 3
    text = shlex.join(args.command)
    return Assessment(level, f"Run {text}", str(cwd), commands=[text], trusted=trusted,
                      expected=f"Runs in {cwd}; network {'allowed' if network else 'blocked'}")


async def run(args: CommandArgs, _ctx: Context) -> str:
    cwd, _ = paths.check(args.cwd)
    level, network = classify(args.command)
    if not cwd.is_dir():
        raise ValueError(f"{cwd} is not a folder")
    program = shutil.which(args.command[0], path=f"{cwd}{os.pathsep}{os.environ.get('PATH', '')}"
                           if "/" in args.command[0] else None) or args.command[0]
    temp = Path(tempfile.mkdtemp(prefix="cy3er-")).resolve()
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "SystemRoot", "USERPROFILE", "APPDATA") if k in os.environ}
    env |= {"TMPDIR": str(temp), "CI": "1", "NO_COLOR": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"}
    argv = [program, *args.command[1:]]
    if IS_MAC:
        argv = ["/usr/bin/sandbox-exec", "-p", sandbox_profile(cwd, temp, network, level == 4), *argv]
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=not IS_WINDOWS)
        try:
            out, _ = await proc.communicate()
        except asyncio.CancelledError:  # STOP or timeout: take the whole process group down
            if IS_WINDOWS:
                proc.kill()
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
            raise
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    text = out.decode(errors="replace")
    if len(text) > 12_000:
        text = text[:4000] + "\n... output trimmed ...\n" + text[-8000:]
    return f"exit code {proc.returncode}\n{text}"


def register() -> None:
    gateway.register(Tool("run_command", "Run one program in an approved folder and return its output",
                          CommandArgs, assess, run, timeout=900))
