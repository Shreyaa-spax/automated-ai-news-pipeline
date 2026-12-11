"""Scan current tracked files without printing matched secret values."""

import argparse
import re
import subprocess
from pathlib import Path

PATTERNS = {
    "machine-specific home path": re.compile(rb"(?:[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9_-]+|/home/[A-Za-z0-9_-]+|/Users/[A-Za-z0-9_-]+)", re.I),
    "private key block": re.compile(rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    "provider token": re.compile(rb"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{35,}|gsk_[A-Za-z0-9]{35,}|AIza[A-Za-z0-9_-]{35})\b"),
    "PostgreSQL credential URL": re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^\s:/@'\"<>]+:([^\s@/'\"<>]+)@[^\s'\"<>]+"),
}
PLACEHOLDERS={b"password",b"pass",b"test_secret",b"p",b"fixture",b"offline_secret",b"offline%40secret",
              b"test_password",b"${pgtestpassword}",b"opaque",b"test-secret",b"example",b"placeholder"}


def scan(path, content):
    for label, pattern in PATTERNS.items():
        for match in pattern.finditer(content):
            if label=="PostgreSQL credential URL" and (
                match[1].lower() in PLACEHOLDERS or b".invalid" in match[0]
            ):
                continue
            yield str(path),content.count(b"\n",0,match.start())+1,label


PUBLIC_ROOTS = {
    "src": {".py", ".md"}, "config": {".json"},
    "docs": {".md"}, "scripts": {".py"}, "tests": {".py"},
    "alembic": {".py", ".mako", ".gitkeep", ""},
    ".github": {".yml", ".yaml"},
}
PUBLIC_FILES = {".env.example", ".gitignore", "README.md", "requirements.txt", "alembic.ini", "pytest.ini"}


def candidate(entry):
    path = Path(entry)
    return entry in PUBLIC_FILES or (
        len(path.parts) > 1
        and path.suffix in PUBLIC_ROOTS.get(path.parts[0], set())
        and not any(part in {"__pycache__", ".pytest_cache", "venv", ".env"} for part in path.parts)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate",action="store_true")
    parser.add_argument("--manifest",type=Path)
    args=parser.parse_args()
    if args.manifest and not args.candidate:
        parser.error("--manifest requires --candidate")
    command=["git","ls-files","-z"]
    if args.candidate:
        command.extend(("--cached","--others","--exclude-standard"))
    raw=subprocess.check_output(command)
    selected=[]
    findings=[]
    files=0
    for entry in raw.decode("utf-8",errors="surrogateescape").split("\0"):
        if not entry or (args.candidate and not candidate(entry)):
            continue
        path=Path(entry)
        if path.name==".env":
            findings.append((entry,1,"tracked .env"))
        if path.is_symlink():
            findings.append((entry,1,"symlink requires manual review"))
            continue
        if not path.is_file():
            continue
        data=path.read_bytes()
        if b"\0" in data:
            if args.candidate:
                findings.append((entry,1,"binary file requires manual review"))
            continue
        selected.append(entry)
        files+=1
        findings.extend(scan(path,data))
    for path,line,kind in findings:
        print(f"{path}:{line}: {kind}")
    print(f"Scanned {files} {'candidate' if args.candidate else 'tracked'} text files; {len(findings)} potential findings.")
    if args.manifest and not findings:
        with args.manifest.open("x",encoding="utf-8") as file:
            file.write("".join(f"{entry}\n" for entry in sorted(set(selected))))
    return bool(findings)


if __name__=="__main__":
    raise SystemExit(main())
