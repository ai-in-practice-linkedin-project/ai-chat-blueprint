# ai-chat-blueprint

## Project overview

AI Chat Blueprint: a standardized template for projects whose product is text produced with an LLM, with version
folders, a source index, a structure check and GitHub Actions CI. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Target LLM compatibility

The blueprint depends on no particular model or vendor. Documents are plain Markdown, the rules are in
[AGENTS.md](AGENTS.md) and the agent definitions are in `agents/`. Any AI assistant with file and terminal access
can follow them; if yours does not load `AGENTS.md` automatically, ask it to read that file first. Record the
models actually tested in each `VERSION_NOTES.md`.

## Usage guide

Create a project with the Quickstart below. In it, add inputs to `sources/`, index them in `SOURCES.md`, draft in
`drafts/`, and after your approval freeze the version in `versions/` and copy it to `deliverables/`.

## Supported assistants

The rules are in `AGENTS.md`. Codex reads it directly; `CLAUDE.md` imports it for Claude Code and
`.gemini/settings.json` points Gemini CLI to it. With any other assistant, ask it to read `AGENTS.md` first.

## Install a delivered ZIP

Place the ZIP in your local projects directory (for example `C:\projects\ai-in-practice\`). Saying "Install the project from this ZIP" is enough. Ask an AI assistant with access to that filesystem and a terminal to install the ZIP according to the **Install a delivered project from a ZIP** section of `AGENTS.md`, which it must read directly from the archive before extraction. It acts as the agent delivered inside the ZIP, as that section states. No separate installer is required. This installs the delivered project itself; use the Quickstart below only to generate a different project.

The assistant creates a sibling directory named after the project, without the release version, runs the required checks and initializes the project's own Git repository. The enclosing projects directory must not itself be a Git repository. After successful verification of the authorized scope, it moves the original ZIP into the project's ignored `release/` directory and verifies its SHA-256. Existing destinations and archives are never overwritten. On failure, the assistant stops and reports the actual state; the ZIP is not archived before successful verification. The assistant establishes one explicit authorization for the installation scope at the start, including remote publication only when explicitly requested and authorized for the exact repository and visibility. The assistant executes the mandatory Environment and GitHub preflight in `AGENTS.md`: detect tools, install only missing tools under that authorization, verify authentication, create or validate an empty remote, and run the mandatory Gitleaks CLI history scan before the first push. No repeated approval is requested for covered steps; interactive identity confirmation, unavailable secrets and mandatory platform prompts still require the owner when necessary.

## Save a copy to GitHub

For a project that already has a GitHub remote, ask the AI assistant to **save a copy to GitHub** (in Polish: "Zapisz kopię na GitHub"). This is a plain-language request, not a script. The assistant follows the Git rules in `AGENTS.md`:

1. Update local `main` from GitHub. If there are no changes to save, report that and stop without creating an empty branch or pull request.
2. Create a working branch, run the checks listed in `AGENTS.md` and commit only if all of them pass.
3. Run the Gitleaks history scan, push the branch, open a pull request and wait for CI.
4. When CI is green, squash-merge, delete the working branch, update local `main` and verify CI on `main`. Say that you want to review first if the merge should wait.

If any step fails, the assistant stops and reports the actual state. The command does not assign version numbers, create tags or publish releases.

## Windows Quickstart (One-Command Project + CI Bootstrap)

### 1. Environment and GitHub preflight

The assistant performs the mandatory preflight in `deliverables/git-github.md` before invoking the generator. It checks Python, Git and PowerShell, installs missing tools under the single installation authorization, and verifies the results. For explicitly authorized remote publication it also checks GitHub CLI and Gitleaks CLI 8.30.1, authenticates if necessary and verifies access. The owner participates only for the initial scope authorization, missing permissions or information, interactive authentication, unavailable project-specific secrets or mandatory platform prompts; covered operations do not require repeated approval. No GitHub tools or credentials are required for local-only generation.

### 2. Generate a New Project, Run Local CI Gates & Push to GitHub
Creates a new repository on GitHub (private by default; add `-Public` if desired), runs the structure check, pushes to `main`, and watches the `ci.yml` push run for the exact initial commit in the new repository:

```powershell
.\bootstrap.ps1 -Target C:\projects\ai-in-practice\my-chat-project -GhRepo <owner>/my-chat-project -Push -Watch
```

If PowerShell refuses to run `bootstrap.ps1` (execution policy), the same run with Python directly:
```powershell
py -3 scripts\bootstrap_project.py --target C:\projects\ai-in-practice\my-chat-project --gh-repo <owner>/my-chat-project --push --watch
```

Or using Python directly with an existing empty private GitHub remote URL:
```powershell
py -3 scripts\bootstrap_project.py --target C:\projects\ai-in-practice\my-chat-project --remote https://github.com/<owner>/my-chat-project.git --push
```

Generated projects do not contain the generator scripts, generator agent, generator regression tests or `ARCHITECTURE.md`; they get their own short `README.md` (set the text with `-Description` / `--description`; no double quotes in `-Description`; it is also the GitHub repository description).

Both generator publication modes use the pinned open-source Gitleaks CLI (8.30.1), without a license key, for personal and organization repositories. They enforce a successful history scan, repository identity, owner type, authorized visibility and an empty remote before push. Any scan failure blocks publication and preserves the local commit. CI runs its own mandatory scan before quality gates, downloading the pinned CLI release and verifying its SHA-256. All publication modes verify the CI run for the exact initial commit. For a later private-to-public portfolio release, follow the separate authorization and remote history scan in `AGENTS.md`.

Parameter names, PowerShell form / Python form: `-Target`/`--target`, `-Name`/`--name`, `-Description`/`--description`, `-Remote`/`--remote`, `-GhRepo`/`--gh-repo`, `-Public`/`--public`, `-Push`/`--push`, `-Watch`/`--watch`. Local checks are mandatory; the former skip flag is rejected. `-Watch`/`--watch` is optional because all pushes now watch CI.

A project generated without `-Push` is only committed locally. To publish it later, follow Initial publication in `deliverables/git-github.md` from its folder; do not run the generator again for the same folder. Run it without a pipe: a reader that closes early (`| head`, `| Select-Object -First 5`) hides the final `RESULT:` line.

If a step fails, the generator stops, says what failed and in what state the work was left, and
never prints a success message. Every run except `--help` ends with a `RESULT: ...` line. Exit codes: `0` success,
`1` failed (the message says whether anything was kept), `2` invalid arguments, `3` pushed but the
first CI run is red, `4` pushed but CI could not be verified (also when interrupted after the push), `130` interrupted before the push.

### 3. Manual Local Verification Commands
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check-structure.ps1
```

Before committing the Blueprint itself, also run its generator-only regression tests from the template root (no GitHub access required):

```powershell
py -3 scripts\test_bootstrap_ci.py
```

CI on GitHub runs the secret scan, the structure check and these regression tests.

## Directory map

```text
agents/           github-agent, project-generator-agent
.gemini/          points Gemini CLI to AGENTS.md
.github/          CI (secret scan, checks) and pull request template
docs/adr/         decision records
templates/        SPEC_TEMPLATE.md, VERSION_NOTES.md
sources/          raw inputs, never edited
drafts/           working drafts of the next version
versions/         frozen vX.Y snapshots with notes
deliverables/     current approved documents (plus the shared git-github.md)
examples/         verified outputs
scripts/          bootstrap_project.py, test_bootstrap_ci.py, check-structure.ps1
bootstrap.ps1     Windows entry point of the generator
release/          archive of the installed ZIP, ignored by Git
AGENTS.md  CLAUDE.md  CHANGELOG.md  SOURCES.md  TEMPLATE_VERSION
```
