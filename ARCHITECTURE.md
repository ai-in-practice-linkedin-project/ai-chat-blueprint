# Architecture

## Design principles
- **Independent repositories:** the projects directory only groups folders. Each delivered or generated project has its own Git history and remote.
- **Model independent:** rules in `AGENTS.md` and agent definitions in `agents/` name no model, vendor or vendor tool.
- **Text is the product:** versions are frozen folders; deliverables are copies of approved versions.
- **Fail fast:** the secret scan runs before the structure check in CI.

## Directory blueprint

```text
ai-chat-blueprint/
|-- agents/                github-agent.md, project-generator-agent.md (template only)
|-- .gemini/               settings.json: points Gemini CLI to AGENTS.md
|-- .github/               workflows/ci.yml, PULL_REQUEST_TEMPLATE.md
|-- docs/adr/              decision records
|-- templates/             SPEC_TEMPLATE.md, VERSION_NOTES.md
|-- sources/ drafts/ versions/ deliverables/ examples/
|-- scripts/               bootstrap_project.py and test_bootstrap_ci.py (template only), check-structure.ps1
|-- release/               local ZIP archive storage, created after successful ZIP installation; ignored by Git
|-- bootstrap.ps1          generator entry point (template only)
|-- ARCHITECTURE.md        this file (template only)
|-- AGENTS.md  orchestrator.lock  CLAUDE.md  README.md  CHANGELOG.md  SOURCES.md  LICENSE  TEMPLATE_VERSION  .env.example  .gitignore
```

## Flows
- **Install a delivered ZIP:** follow `AGENTS.md`, read from the archive before extraction. Install beside the ZIP, verify, then move the unchanged ZIP to `release/`.
- **New project:** preflight and one authorization, then `bootstrap.ps1`: copy, structure check, local commit and, with `-Push`, repository creation or validation, history scan, push and CI watch.
- **Save a copy to GitHub:** branch, checks, commit, secret scan, push, pull request, CI, squash merge when green, CI on `main`.
- **CI:** on push and pull request to `main`: Gitleaks history scan, then structure check and, in the template, generator tests.
