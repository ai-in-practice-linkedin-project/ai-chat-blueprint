"""Windows-friendly project generator, local CI gate runner, and GitHub pusher.

Every run except --help ends with one line starting with "RESULT:". Exit codes: 0 success, 1 failed,
2 invalid arguments, 3 pushed but the first CI run is red, 4 pushed but CI could not be
verified, 130 interrupted.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import NoReturn, TextIO, cast

README_STUB = """# @SLUG@

## Project overview

@DESC@

Created from AI Chat Blueprint @VERSION@.

## Target LLM compatibility

This project depends on no particular model or vendor. If your AI assistant does not load
`AGENTS.md` automatically, ask it to read that file first. No model is tested yet: record tested
models in each `VERSION_NOTES.md` and summarize them here.

## Usage guide

1. Add raw inputs to `sources/` and index them in `SOURCES.md`.
2. Draft in `drafts/`, starting from `templates/SPEC_TEMPLATE.md`.
3. After your approval, freeze the version in `versions/`, update `CHANGELOG.md` and copy the
   documents to `deliverables/`.

## Supported assistants

The rules are in `AGENTS.md`. Codex reads it directly; `CLAUDE.md` imports it for Claude Code and
`.gemini/settings.json` points Gemini CLI to it. With any other assistant, ask it to read `AGENTS.md` first.

## Install a delivered ZIP

Ask an AI assistant with local filesystem and terminal access to follow the ZIP installation
section of `AGENTS.md` directly from the archive, before extraction, acting as the agent delivered
inside the ZIP. The project is installed
beside the ZIP; after successful verification the original ZIP is moved to the local `release/`
directory. Each project has its own Git repository. The mandatory Environment and GitHub
preflight in `deliverables/git-github.md` covers missing tools, authentication and the mandatory
Gitleaks CLI history scan before any push. The scanner requires no license key.

## Save a copy to GitHub

Ask the AI assistant to **save a copy to GitHub**. It follows `AGENTS.md` and merges into `main` when
CI is green, unless you ask to review first. The project needs a GitHub remote first.

## Development

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check-structure.ps1
```

See `AGENTS.md` for the rules AI assistants follow in this repository.

## Directory map

```text
agents/           github-agent
.gemini/          points Gemini CLI to AGENTS.md
.github/          CI (secret scan, checks) and pull request template
docs/adr/         decision records
templates/        SPEC_TEMPLATE.md, VERSION_NOTES.md
sources/          raw inputs, never edited
drafts/           working drafts of the next version
versions/         frozen vX.Y snapshots with notes
deliverables/     current approved documents
examples/         verified outputs
scripts/          check-structure.ps1
AGENTS.md  CLAUDE.md  README.md  CHANGELOG.md  SOURCES.md  LICENSE  TEMPLATE_VERSION
```
"""

CHANGELOG_STUB = """# Changelog

## Unreleased

### Version delta
Project created from AI Chat Blueprint @VERSION@.

### Architectural rationale

### Resolved issues
"""

SOURCES_STUB = """# Sources

Every source fed to the LLM, whether it is a file in `sources/` or an external reference.

## Source index

| ID | source | location | used in |
|---|---|---|---|
"""

# Folders whose content belongs to one project: only their README.md is copied.
CONTENT_FOLDERS = ("sources", "drafts", "versions", "deliverables", "examples")

# Files inside content folders that every generated project receives (shared, pinned by orchestrator.lock).
SHARED_CONTENT_FILES = {"deliverables/git-github.md"}

# Top-level entries of the template. A template without .git (an unpacked zip) copies only these,
# so stray files in its folder (a log, Thumbs.db, notes) never reach a generated project.
TEMPLATE_ENTRIES = {
    ".gemini", "CLAUDE.md",
    "agents", ".env.example", ".gitignore", ".github", "ARCHITECTURE.md", "CHANGELOG.md",
    "AGENTS.md", "LICENSE", "README.md", "SOURCES.md", "TEMPLATE_VERSION", "bootstrap.ps1",
    "docs", "scripts", "templates", "orchestrator.lock", *CONTENT_FOLDERS,
}  # fmt: skip

# Files a usable template must contain; a template missing one of them is refused up front.
REQUIRED_TEMPLATE_FILES = (
    "CLAUDE.md", ".gemini/settings.json",
    ".gitignore", "AGENTS.md", "README.md", "TEMPLATE_VERSION", "LICENSE",
    "agents/github-agent.md", ".github/workflows/ci.yml", "scripts/check-structure.ps1",
    "deliverables/git-github.md", "orchestrator.lock", "scripts/sync-orchestrator.ps1",
    "templates/SPEC_TEMPLATE.md", *(f"{name}/README.md" for name in CONTENT_FOLDERS),
)  # fmt: skip

# Files that belong to the generator only and are not copied into generated projects.
GENERATOR_ONLY = {
    "bootstrap.ps1",
    "scripts/bootstrap_project.py",
    "scripts/test_bootstrap_ci.py",
    "ARCHITECTURE.md",
    "agents/project-generator-agent.md",
}
SKIP_DIRS = {".git", "__pycache__", ".vscode", ".idea"}
RESERVED_WINDOWS_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}  # fmt: skip

MAX_NAME_LENGTH = 46


@dataclass(frozen=True)
class CiResult:
    """Outcome of watching the first CI run: state is "green", "red" or "unknown"."""

    state: str
    run_id: str = ""


# CI waiting limits: how long to wait for GitHub to list the first run after the push, and how long
# to follow that run. When a limit is reached the script stops waiting and says so (exit code 4).
CI_APPEAR_SECONDS = 60
CI_FINISH_SECONDS = 30 * 60


class QuietStream:
    """Text stream that survives a reader that went away (a closed pipe such as `| head`).

    Without it the first failed write aborts the run half-way: no cleanup, no RESULT line.
    """

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def _to_devnull(self) -> None:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, self._stream.fileno())
            os.close(devnull)
            self._stream.flush()
        except (OSError, ValueError):
            pass

    def write(self, text: str) -> int:
        try:
            return self._stream.write(text)
        except OSError:
            self._to_devnull()
            return len(text)

    def flush(self) -> None:
        try:
            self._stream.flush()
        except OSError:
            self._to_devnull()

    def __getattr__(self, name: str) -> object:
        return getattr(self._stream, name)


class RESULTParser(argparse.ArgumentParser):
    """ArgumentParser whose usage errors also end with the final RESULT line."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"[ERROR] {message}", file=sys.stderr, flush=True)
        result(2, "invalid arguments; nothing was changed.")
        raise SystemExit(2)


def result(code: int, text: str) -> int:
    """Print the final machine-readable status line and return the exit code."""
    label = "success" if code == 0 else "partial" if code in (3, 4) else "failed"
    print(f"RESULT: {label} - {text}", flush=True)
    return code


def has_commit(target_dir: Path) -> bool:
    found = subprocess.run(
        ["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=str(target_dir), capture_output=True
    )
    return found.returncode == 0


def run_cmd(
    cmd: list[str], cwd: Path, check: bool = True, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    shown = re.sub(r"://[^/@\s]+@", "://***@", " ".join(cmd))  # hide user:token@ in URLs
    print(f"> {shown}", flush=True)
    return subprocess.run(cmd, cwd=str(cwd), text=True, check=check, timeout=timeout)


def validate_names(project_slug: str) -> str | None:
    """Return a reason why a project or folder name cannot be used, or None if it is fine."""
    if len(project_slug) > MAX_NAME_LENGTH:
        return f"it is longer than {MAX_NAME_LENGTH} characters"
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?", project_slug):
        return "use letters, digits, '-', '_' or '.', starting and ending with a letter or digit"
    if project_slug.split(".")[0].lower() in RESERVED_WINDOWS_NAMES:
        return "it is a reserved Windows device name"
    return None


def check_git_identity() -> str | None:
    """Return an error message if git cannot commit (missing git or identity), else None."""
    if shutil.which("git") is None:
        return "Git is not installed or not on PATH."
    result = subprocess.run(
        ["git", "var", "GIT_COMMITTER_IDENT"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        said = result.stderr.strip()
        if "unable to auto-detect" in said or "empty ident" in said:
            return (
                'Git identity is not set. Run: git config --global user.name "Your Name" '
                'and git config --global user.email "you@example.com"'
            )
        return (
            f"Git cannot determine the committer identity. git said: {said}\n"
            "  If the identity is simply not set, run: git config --global user.name "
            '"Your Name" and git config --global user.email "you@example.com"'
        )
    return None


def check_target(template_root: Path, target_dir: Path) -> None:
    """Raise if the target cannot be used; nothing is written here."""
    if target_dir.is_relative_to(template_root):
        raise RuntimeError(f"Target must be outside the template directory: {target_dir}")
    if target_dir.exists() and not target_dir.is_dir():
        raise RuntimeError(f"Target exists and is not a folder: {target_dir}")
    if target_dir.exists() and any(target_dir.iterdir()):
        leftover = (target_dir / "TEMPLATE_VERSION").exists() and not has_commit(target_dir)
        how = (
            f'It looks like a leftover of an interrupted run (git -C "{target_dir}" log shows no '
            "commit): delete that folder and re-run, or choose another --target "
            "(-Target in bootstrap.ps1)."
            if leftover
            else "Choose another --target (-Target in bootstrap.ps1)."
        )
        raise RuntimeError(f"Target directory already exists and is not empty: {target_dir}. {how}")


def template_paths(template_root: Path) -> list[Path]:
    """Files to copy: the tracked files when the template is a git repository."""
    if (template_root / ".git").exists():
        listed = subprocess.run(
            ["git", "-C", str(template_root), "ls-files", "-z"], capture_output=True
        )
        if listed.returncode != 0:
            raise RuntimeError(
                "The template folder is a Git repository, but 'git ls-files' failed, so untracked "
                "files (for example a local .env) cannot be left out of the copy. Repair the "
                "template's Git repository or use a copy of the template without its .git folder. "
                f"git said: {listed.stderr.decode('utf-8', 'replace').strip()}"
            )
        names = [n for n in listed.stdout.decode("utf-8").split("\0") if n]
        return [template_root / n for n in sorted(names) if (template_root / n).exists()]
    return [
        path
        for path in sorted(template_root.rglob("*"))
        if path.relative_to(template_root).parts[0] in TEMPLATE_ENTRIES
        and not (path.name.startswith(".env") and path.name != ".env.example")
        and path.name != "settings.local.json"
    ]


def copy_blueprint(
    template_root: Path,
    target_dir: Path,
    project_slug: str,
    description: str,
    paths: list[Path],
) -> None:
    version = (template_root / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip()
    target_dir.mkdir(parents=True, exist_ok=True)

    for src_path in paths:
        rel = src_path.relative_to(template_root)
        if rel.parts[0] == "release" or any(part in SKIP_DIRS for part in rel.parts):
            continue
        if rel.as_posix() in GENERATOR_ONLY or src_path.is_dir():
            continue
        if (
            rel.parts[0] in CONTENT_FOLDERS
            and rel.as_posix() != f"{rel.parts[0]}/README.md"
            and rel.as_posix() not in SHARED_CONTENT_FILES
        ):
            continue

        dst_path = target_dir / rel
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        stubs = {"README.md": README_STUB, "CHANGELOG.md": CHANGELOG_STUB,
                 "SOURCES.md": SOURCES_STUB}  # fmt: skip
        try:
            text = src_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            shutil.copy2(src_path, dst_path)
            continue
        if rel.as_posix() in stubs:
            text = stubs[rel.as_posix()].replace("@VERSION@", version)
            text = text.replace("@SLUG@", project_slug).replace("@DESC@", description)
        elif rel.as_posix() == "AGENTS.md":
            text = "".join(
                row for row in text.splitlines(keepends=True) if "bootstrap.ps1" not in row
            )
        dst_path.write_text(text, encoding="utf-8", newline="\n")  # LF on Windows too


def check_github_cli() -> str | None:
    """Return a problem with the GitHub CLI, or None. Checked before anything is written."""
    if shutil.which("gh") is None:
        return (
            "GitHub CLI ('gh') not found. Install it (winget install GitHub.cli), open a new "
            "terminal and re-run. Both publication modes require gh."
        )
    auth = subprocess.run(
        ["gh", "auth", "status", "--hostname", "github.com"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if auth.returncode != 0:
        if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
            advice = (
                "GH_TOKEN or GITHUB_TOKEN is set in the environment and gh rejects it. Remove "
                "it (PowerShell: Remove-Item Env:GH_TOKEN), then re-run this script."
            )
        else:
            advice = "Run 'gh auth login', then re-run this script."
        return f"GitHub CLI is not usable for github.com. {advice}"
    return None


def run_local_gates(target_dir: Path) -> None:
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        raise RuntimeError("PowerShell was not found on PATH, so the structure check cannot run.")
    step = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            "scripts/check-structure.ps1"]  # fmt: skip
    try:
        run_cmd(step, cwd=target_dir)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"The structure check failed (exit code {exc.returncode}). The output above shows why."
        ) from exc


def send_step(cmd: list[str], cwd: Path) -> None:
    """Run a step that sends data to GitHub; on failure stop with a plain message."""
    try:
        run_cmd(cmd, cwd=cwd)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"Sending to GitHub failed (exit code {exc.returncode}). "
            "Stopped; no further steps were run."
        ) from exc


def watch_ci(target_dir: Path, gh_repo: str, commit_sha: str) -> CiResult:
    """Wait for the CI push run for the initial commit in the new repository."""
    run_id = ""
    deadline = time.monotonic() + CI_APPEAR_SECONDS
    while True:
        found = subprocess.run(
            ["gh", "run", "list", "--repo", gh_repo, "--workflow", "ci.yml",
             "--branch", "main", "--event", "push", "--commit", commit_sha, "--limit", "1",
             "--json", "databaseId", "--jq", ".[0].databaseId // empty"],
            cwd=str(target_dir), capture_output=True, text=True,
        )  # fmt: skip
        run_id = found.stdout.strip() if found.returncode == 0 else ""  # a failed call gives no id
        if run_id or time.monotonic() >= deadline:
            break
        time.sleep(2)
    if not run_id:
        print(
            f"[WARN] No CI run found within {CI_APPEAR_SECONDS} seconds. "
            f"Check later with: gh run list --repo {gh_repo} --workflow ci.yml "
            f"--branch main --event push --commit {commit_sha}",
            flush=True,
        )
        return CiResult("unknown")
    try:
        watched = run_cmd(
            ["gh", "run", "watch", run_id, "--repo", gh_repo, "--exit-status"],
            cwd=target_dir, check=False, timeout=CI_FINISH_SECONDS,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        print(
            f"[WARN] The first CI run was still going after {CI_FINISH_SECONDS // 60} minutes; "
            f"the script stopped waiting. The run continues on GitHub. Follow it with: "
            f"gh run watch {run_id} --repo {gh_repo}",
            flush=True,
        )
        return CiResult("unknown", run_id)
    if watched.returncode == 0:
        return CiResult("green", run_id)
    return CiResult(run_state(target_dir, gh_repo, run_id), run_id)


def run_state(target_dir: Path, gh_repo: str, run_id: str) -> str:
    """After a failed 'gh run watch': "red" only if GitHub says the run completed and failed."""
    viewed = subprocess.run(
        ["gh", "run", "view", run_id, "--repo", gh_repo, "--json", "status,conclusion"],
        cwd=str(target_dir), capture_output=True, text=True,
    )  # fmt: skip
    try:
        info = json.loads(viewed.stdout)
    except ValueError:
        info = None
    if viewed.returncode != 0 or not isinstance(info, dict) or info.get("status") != "completed":
        print(
            "[WARN] 'gh run watch' failed and the final state of the run could not be read. "
            f"Check it with: gh run view {run_id} --repo {gh_repo}",
            flush=True,
        )
        return "unknown"
    return "green" if info.get("conclusion") == "success" else "red"


def github_repo_name(remote_url: str) -> str:
    """Accept only explicit GitHub.com HTTPS/SSH repository URLs."""
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?",
        remote_url,
    )
    if match is None:
        raise RuntimeError("--remote must be an explicit GitHub.com repository URL.")
    return match.group(1)


def check_gitleaks_cli() -> str | None:
    """Require the same scanner version locally and in CI."""
    try:
        version = subprocess.run(
            ["gitleaks", "version"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "Gitleaks CLI is unavailable; follow the Environment and GitHub preflight."
    if version.stdout.strip().removeprefix("v") != "8.30.1":
        return "Gitleaks CLI 8.30.1 is required; follow the Environment and GitHub preflight."
    return None


def scan_git_history(target_dir: Path) -> None:
    problem = check_gitleaks_cli()
    if problem:
        raise RuntimeError(problem)
    try:
        run_cmd(
            [
                "gitleaks", "git", "--redact=100", "--exit-code=1",
                "--log-opts=--all --full-history -m HEAD", ".",
            ],
            cwd=target_dir,
        )  # fmt: skip
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Gitleaks history scan failed; stopped before push.") from exc


def prepare_remote(target_dir: Path, repo: str, remote_url: str, public: bool) -> None:
    """Verify remote identity, owner type and empty state before initial publication."""
    metadata = subprocess.run(
        ["gh", "api", "--hostname", "github.com", f"repos/{repo}"],
        cwd=target_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(metadata.stdout)
    if data.get("full_name", "").casefold() != repo.casefold():
        raise RuntimeError("GitHub repository identity does not match the authorized repository.")
    owner_type = data.get("owner", {}).get("type")
    if owner_type not in ("User", "Organization"):
        raise RuntimeError("Could not verify GitHub repository owner type; stopped before push.")
    expected_visibility = "public" if public else "private"
    if data.get("visibility") != expected_visibility:
        raise RuntimeError("GitHub repository visibility does not match the authorized scope.")
    refs = subprocess.run(
        ["git", "ls-remote", remote_url],
        cwd=target_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    if refs.stdout.strip():
        raise RuntimeError("The authorized remote is not empty; stopped before push.")


def init_git_and_push(
    target_dir: Path,
    remote_url: str | None,
    gh_repo: str | None,
    public: bool,
    push: bool,
    watch: bool,
    progress: dict[str, bool],
    description: str,
) -> CiResult | None:
    """Initialise git and optionally push. Returns the CI result when --watch is used."""
    if shutil.which("git") is None:
        raise RuntimeError("Git is not installed or not on PATH.")

    run_cmd(["git", "init", "-b", "main"], cwd=target_dir)
    run_cmd(["git", "add", "."], cwd=target_dir)
    skipped = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-from=.gitignore"],
        cwd=str(target_dir), capture_output=True,
    )  # fmt: skip
    if skipped.returncode != 0:
        raise RuntimeError("Could not check that every generated file was added to Git.")
    left_out = [n for n in skipped.stdout.decode("utf-8", "replace").split("\0") if n]
    if left_out:
        raise RuntimeError(
            "These generated files were not added to Git, probably because a global Git ignore "
            "rule matches them (see: git config --get core.excludesFile): "
            f"{', '.join(left_out[:10])}. Nothing was committed or pushed. Remove that rule, "
            "then re-run."
        )
    run_cmd(
        ["git", "commit", "-m", "chore: initialize project from ai-chat-blueprint"],
        cwd=target_dir,
    )

    if not push:
        print(
            "[OK] Local Git repository initialized. To publish it later, follow the "
            "Environment and GitHub preflight in deliverables/git-github.md (do not re-run the generator)."
        )
        return None

    scan_git_history(target_dir)

    if gh_repo:
        visibility = "--public" if public else "--private"
        send_step(
            ["gh", "repo", "create", gh_repo, visibility, f"--description={description}"],
            cwd=target_dir,
        )
        repo = gh_repo
        remote_url = f"https://github.com/{repo}.git"
    elif remote_url:
        repo = github_repo_name(remote_url)
    else:
        raise RuntimeError("Push requested without an authorized GitHub repository.")

    prepare_remote(target_dir, repo, remote_url, public)
    revision = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=target_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    commit_sha = revision.stdout.strip()
    if not commit_sha:
        raise RuntimeError("Could not identify the initial commit; stopped before push.")
    run_cmd(["git", "remote", "add", "origin", remote_url], cwd=target_dir)
    send_step(["git", "push", "-u", "origin", "main"], cwd=target_dir)
    progress["pushed"] = True
    return watch_ci(target_dir, repo, commit_sha) if watch else None


def main() -> int:
    # The generator may run on an older Python than the generated project requires.
    if sys.version_info < (3, 11):  # noqa: UP036
        print("[ERROR] Python 3.11 or newer is required.", file=sys.stderr, flush=True)
        return result(1, "nothing was changed.")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True, errors="backslashreplace")
    sys.stdout = cast(TextIO, QuietStream(sys.stdout))
    sys.stderr = cast(TextIO, QuietStream(sys.stderr))
    parser = RESULTParser(
        description="Bootstrap a text-based LLM project, run the structure check, and push to GitHub."
    )
    parser.add_argument(
        "--target",
        required=True,
        help="Destination directory for the new project (e.g. C:\\projects\\my-ai-project).",
    )
    parser.add_argument(
        "--name",
        default=None,
        help="Project name (defaults to target folder name).",
    )
    parser.add_argument(
        "--description",
        default=None,
        help="One-line project description for README.md (max 300 characters).",
    )
    parser.add_argument(
        "--remote",
        default=None,
        help="Existing empty GitHub repository URL (HTTPS or SSH).",
    )
    parser.add_argument(
        "--gh-repo",
        default=None,
        help="Create a new GitHub repo via 'gh' CLI (e.g. dackard-prot/my-ai-project).",
    )
    parser.add_argument(
        "--public",
        action="store_true",
        help="Create the GitHub repository as public (default is private).",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Push initial commit to GitHub to trigger CI.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Watch GitHub Actions after push (also enabled automatically by --push).",
    )
    parser.add_argument(
        "--skip-local-checks",
        action="store_true",
        help="Deprecated; local verification is mandatory.",
    )
    args = parser.parse_args()
    if args.remote and args.gh_repo:
        parser.error("--remote and --gh-repo are mutually exclusive")
    if args.public and not args.gh_repo:
        parser.error("--public requires --gh-repo")
    if args.watch and not args.push:
        parser.error("--watch requires --push")
    if args.skip_local_checks:
        parser.error("Local quality gates are mandatory; --skip-local-checks is not supported.")
    if (args.remote or args.gh_repo) and not args.push:
        parser.error("--remote and --gh-repo have no effect without --push")
    if args.push and not (args.remote or args.gh_repo):
        parser.error("--push needs --gh-repo or --remote")

    template_root = Path(__file__).resolve().parents[1]
    target_dir = Path(args.target).resolve()
    project_slug = (args.name or target_dir.name).strip()

    def fail(message: str) -> int:
        print(f"[ERROR] {message}", file=sys.stderr, flush=True)
        return result(1, "nothing was changed.")

    def terminate(_signum: int, _frame: FrameType | None) -> NoReturn:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)

    try:
        if not (template_root / "TEMPLATE_VERSION").is_file():
            return fail("bootstrap_project.py must stay inside the template folder.")
        for name in (project_slug, target_dir.name):
            reason = validate_names(name)
            if reason:
                return fail(f"Invalid name '{name}': {reason}.")
        default_description = f"{project_slug}: a text-based LLM project."
        description = (args.description or "").strip() or default_description
        if any(ord(ch) < 32 for ch in description) or len(description) > 300:
            return fail(
                "--description must be one line without control characters and at most 300 "
                "characters."
            )
        problem = check_git_identity()
        if problem:
            return fail(problem)
        if args.push:
            if os.environ.get("GH_HOST", "github.com").lower() != "github.com":
                return fail("GH_HOST must be github.com for initial publication.")
            if args.gh_repo and not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", args.gh_repo):
                return fail("--gh-repo must be the exact owner/repository name.")
            if args.remote:
                github_repo_name(args.remote)
            problem = check_github_cli() or check_gitleaks_cli()
            if problem:
                return fail(problem)
        try:
            paths = template_paths(template_root)
        except RuntimeError as exc:
            return fail(str(exc))
        listed = {p.relative_to(template_root).as_posix() for p in paths}
        absent = [name for name in REQUIRED_TEMPLATE_FILES if name not in listed]
        if absent:
            return fail(
                f"The template is incomplete (missing or not tracked by Git): {', '.join(absent)}."
            )
    except KeyboardInterrupt:
        print("[ERROR] Interrupted by user.", file=sys.stderr, flush=True)
        return result(130, "nothing was changed.")
    except Exception as exc:
        return fail(f"Unexpected error before anything was written: {exc}")
    missing_parents = [p for p in target_dir.parents if not p.exists()]

    generated = False
    progress = {"pushed": False}
    try:
        print(
            f"[1/3] Generating project '{project_slug}' in {target_dir}",
            flush=True,
        )
        check_target(template_root, target_dir)
        generated = True  # from here on we may have written into the target
        copy_blueprint(template_root, target_dir, project_slug, description, paths)

        print("[2/3] Running the structure check", flush=True)
        run_local_gates(target_dir)

        print("[3/3] Initializing Git and triggering remote CI", flush=True)
        ci = init_git_and_push(
            target_dir=target_dir,
            remote_url=args.remote,
            gh_repo=args.gh_repo,
            public=args.public,
            push=args.push,
            watch=args.push,
            progress=progress,
            description=description,
        )
        if ci is not None and ci.state == "red":
            print(
                "[WARN] The project was pushed, but the first CI run did not finish green. "
                f"Inspect it with: gh run view {ci.run_id} --log-failed",
                file=sys.stderr,
                flush=True,
            )
            return result(3, "pushed; the first CI run is not green.")
        if ci is not None and ci.state == "unknown":
            return result(4, "pushed; the first CI run could not be verified (gh run list).")
        if not args.push:
            print("[DONE] Local project ready.", flush=True)
            return result(0, "generated and committed locally; not pushed.")
        if ci is None:
            return result(4, "pushed; CI was not verified.")
        print("[DONE] Project ready.", flush=True)
        return result(0, "pushed; the first CI run is green.")
    except (Exception, KeyboardInterrupt) as exc:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # cleanup and the RESULT line must finish
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        interrupted = isinstance(exc, KeyboardInterrupt)
        code = 130 if interrupted else 1
        print(
            f"[ERROR] {'Interrupted by user.' if interrupted else exc}", file=sys.stderr, flush=True
        )
        if not generated:
            return result(code, "nothing was changed.")
        if progress["pushed"]:
            print(
                f"[INFO] The push to GitHub had already finished. Only the CI check did not "
                f"complete. The project is in {target_dir}. Check CI with: gh run list",
                file=sys.stderr,
                flush=True,
            )
            return result(4, "pushed; the CI check did not complete (see: gh run list).")
        committed = (target_dir / ".git").exists() and has_commit(target_dir)
        if committed:
            if not args.push:
                how = "The local commit exists; nothing was meant to be published."
            else:
                how = (
                    "Check whether the authorized remote was created and whether any refs exist. "
                    "Follow the initial publication procedure in deliverables/git-github.md, including the "
                    "Gitleaks history scan, before attempting any push. Do not recreate or "
                    "overwrite an existing remote."
                )
            print(
                f"[RECOVERY] The project in {target_dir} is intact and committed locally. "
                f"Do not re-run this script (the folder is not empty). {how}",
                file=sys.stderr,
                flush=True,
            )
            return result(code, f"committed locally in {target_dir}; not fully published.")
        shutil.rmtree(target_dir, ignore_errors=True)
        if target_dir.exists():
            print(
                f"[CLEANUP] Could not remove {target_dir}; delete that folder manually "
                "before re-running.",
                file=sys.stderr,
                flush=True,
            )
            return result(code, f"incomplete project left in {target_dir}; delete it manually.")
        for parent in missing_parents:
            try:
                parent.rmdir()
            except OSError:
                break
        print(
            f"[CLEANUP] Removed incomplete target {target_dir} and the empty folders created for "
            "it. Nothing is left behind.",
            flush=True,
        )
        return result(code, "nothing was kept; fix the cause above before re-running.")


if __name__ == "__main__":
    raise SystemExit(main())
