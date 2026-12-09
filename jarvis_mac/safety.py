"""Safety rules. Hard blocks can never be turned off. Destructive actions ask first.

Inspired by the safe-mode idea in atticus-mac (MIT), written from scratch.
"""
import os
import re
import shlex
from dataclasses import dataclass

HOME = os.path.expanduser("~")


@dataclass
class Decision:
    kind: str  # "ok", "confirm" or "block"
    reason: str = ""


OK = Decision("ok")

_BLOCKED_ROOTS = {
    "/", "/system", "/library", "/usr", "/bin", "/sbin", "/etc", "/var", "/private", "/applications",
    "/users", "/volumes", "/opt", "/cores", "/dev",
}
_HOME_TOP = {"documents", "desktop", "downloads", "library", "pictures", "music", "movies", "public", "applications"}
_ALWAYS_BLOCK_CMDS = {
    "sudo", "su", "doas", "shutdown", "reboot", "halt", "mkfs", "newfs", "newfs_hfs", "newfs_apfs",
    "csrutil", "nvram", "fdisk", "gpt", "hdiutil_erase", "srm",
}
_BLOCK_PATTERNS = [
    (re.compile(r"\bdiskutil\s+(erase|partition|reformat|apfs\s+delete|secure)", re.I), "disk erase"),
    (re.compile(r"\bdd\b[^|;&]*\bof=/dev/", re.I), "dd to a device"),
    (re.compile(r"(curl|wget)\b[^|;&]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", re.I), "pipe from the internet into a shell"),
    (re.compile(r">\s*/dev/(r?disk|sd)", re.I), "write to a disk device"),
    (re.compile(r":\(\)\s*\{"), "fork bomb"),
    (re.compile(r"\bchmod\s+-R\s+[0-7]*\s+/(\s|$)"), "recursive chmod on /"),
    (re.compile(r"\bsystemsetup\b.*-(setremotelogin|restart)", re.I), "system setup change"),
    (re.compile(r"\bdscl\b", re.I), "directory service edit"),
    (re.compile(r"\bsecurity\s+(delete-|dump-keychain|find-generic-password.*\s-w|find-internet-password.*\s-w)", re.I),
     "keychain access"),
]
_DESTRUCTIVE_CMDS = {
    "rm", "rmdir", "unlink", "trash", "shred", "truncate", "kill", "killall", "pkill", "chown", "chmod",
    "launchctl", "mv", "dd", "tee",
}
_DESTRUCTIVE_PATTERNS = [
    (re.compile(r"\bfind\b.*-delete"), "find -delete"),
    (re.compile(r"\bgit\s+(reset\s+--hard|clean|push\b.*(--force|-f\b)|checkout\s+--\s)"), "destructive git command"),
    (re.compile(r"\b(brew|pip3?|npm)\s+(uninstall|remove)"), "uninstall"),
    (re.compile(r"\bdefaults\s+(delete|write)"), "changing app settings"),
    (re.compile(r"\b(osascript)\b"), "nested AppleScript"),
    (re.compile(r"(^|[^>])>[^>&]"), "overwrites a file with >"),
]


def _norm_path(p: str) -> str:
    p = os.path.expanduser(os.path.expandvars(p.strip()))
    return os.path.normpath(p) if p else p


def _path_blocked(p: str) -> str:
    raw = p.strip()
    if raw in ("*", "/*", "~/*", "$HOME/*", ".*") or raw.endswith("/*") and _norm_path(raw[:-2]) in (HOME, "/"):
        return "wildcard on a top-level folder"
    q = _norm_path(raw).rstrip("/") or "/"
    low = q.lower()
    if low in _BLOCKED_ROOTS or any(low.startswith(r + "/") for r in _BLOCKED_ROOTS - {"/", "/users"}):
        if not low.startswith("/private/tmp") and not low.startswith("/private/var/folders") and not low.startswith("/var/folders"):
            return f"system path {q}"
    if q == HOME or q == os.path.dirname(HOME):
        return "your home folder"
    if q.startswith(HOME + "/"):
        rest = q[len(HOME) + 1:].split("/")
        if len(rest) == 1 and rest[0].lower() in _HOME_TOP:
            return f"your {rest[0]} folder"
        if rest[0].lower() == "library" and len(rest) <= 2:
            return "your Library folder"
    return ""


def _split_commands(cmd: str):
    parts = re.split(r"\n|;|&&|\|\||\|(?!\|)|&(?!&)", cmd)
    for part in parts:
        part = part.strip()
        if part:
            yield part


def check_shell(cmd: str, _depth: int = 0) -> Decision:
    if not cmd or not cmd.strip():
        return Decision("block", "empty command")
    for rx, why in _BLOCK_PATTERNS:
        if rx.search(cmd):
            return Decision("block", why)
    confirm = ""
    for sub in _split_commands(cmd):
        try:
            toks = shlex.split(sub, posix=True)
        except ValueError:
            toks = sub.split()
        # skip env assignments and wrappers
        while toks and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]) or toks[0] in ("command", "exec", "nohup", "time", "env", "xargs", "builtin")):
            toks = toks[1:]
        if not toks:
            continue
        name = os.path.basename(toks[0])
        if name in _ALWAYS_BLOCK_CMDS or name.startswith(("mkfs", "newfs")):
            return Decision("block", f"{name} is blocked")
        if name in ("bash", "sh", "zsh") and "-c" in toks:
            i = toks.index("-c")
            if i + 1 < len(toks) and _depth < 3:
                inner = check_shell(toks[i + 1], _depth + 1)
                if inner.kind != "ok":
                    return inner
        if name == "eval" and _depth < 3:
            inner = check_shell(" ".join(toks[1:]), _depth + 1)
            if inner.kind != "ok":
                return inner
        if name in ("rm", "rmdir", "unlink", "shred", "trash", "mv", "chmod", "chown", "find"):
            for a in toks[1:]:
                if a.startswith("-") and name != "find":
                    continue
                if name == "find" and not a.startswith("/") and not a.startswith("~"):
                    continue
                why = _path_blocked(a) if (a.startswith(("/", "~", "$")) or a in ("*", ".*", ".", "..")) else ""
                if name in ("rm", "rmdir", "unlink", "shred") and a in (".", "..", "./", "../"):
                    why = "the current folder"
                if why and name != "find":
                    return Decision("block", f"{name} on {why}")
                if why and name == "find" and "-delete" in toks:
                    return Decision("block", f"find -delete on {why}")
        if name in _DESTRUCTIVE_CMDS and not confirm:
            confirm = f"{name} changes or removes things"
    for rx, why in _DESTRUCTIVE_PATTERNS:
        if rx.search(cmd) and not confirm:
            confirm = why
    if confirm:
        return Decision("confirm", confirm)
    return OK


_AS_SHELL = re.compile(r'do\s+shell\s+script\s+("(?:[^"\\]|\\.)*"|[^\n]+)', re.I)
_AS_DESTRUCTIVE = [
    (re.compile(r"\bdelete\b", re.I), "deletes something"),
    (re.compile(r"\bempty\s+(the\s+)?trash\b", re.I), "empties the Trash"),
    (re.compile(r"\bsend\b", re.I), "sends something"),
    (re.compile(r"\b(log out|shut down|restart|sleep)\b", re.I), "changes power or session"),
    (re.compile(r"\bmove\b.*\bto\b", re.I), "moves something"),
    (re.compile(r"\bwith administrator privileges\b", re.I), "asks for admin rights"),
]


def check_applescript(script: str) -> Decision:
    if "with administrator privileges" in script.lower():
        return Decision("block", "AppleScript asking for admin rights")
    for m in _AS_SHELL.finditer(script):
        inner = m.group(1).strip()
        if inner.startswith('"'):
            inner = inner[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        d = check_shell(inner)
        if d.kind != "ok":
            return d
    for rx, why in _AS_DESTRUCTIVE:
        if rx.search(script):
            return Decision("confirm", why)
    return OK


def check_path_delete(path: str) -> Decision:
    why = _path_blocked(path)
    if why:
        return Decision("block", f"will not remove {why}")
    return Decision("confirm", f"moves {path} to the Trash")
