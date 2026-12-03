# Changelog

## Template 0.4.0

### Version delta
Added `CLAUDE.md` (imports `AGENTS.md`) and `.gemini/settings.json` (names `AGENTS.md`), checked by the
structure check and copied into generated projects.

### Architectural rationale
The owner wants Claude, GPT and Gemini based tools to run the project.

### Resolved issues
Some tools or tool versions did not load the rules by themselves.

## Template 0.3.1

### Version delta
The ZIP installation rules name the agent to use, the one delivered inside the ZIP, and make a single request such
as "Install the project from this ZIP" sufficient for a local-only installation. Commits carry no attribution lines.

### Architectural rationale
The owner requires an installation to rely only on what the archive contains.

### Resolved issues
A test installation had to choose the agent on its own.

## Template 0.3.0

### Version delta
Removed every dependency on a particular model or vendor: the rules file is now `AGENTS.md`, agent definitions
moved to `agents/` without vendor tool names, provider-specific keys and ignore rules were removed, and
`docs/adr/0002-model-independence.md` records the decision. Gaps found by a test installation were closed: one
list of checks, also run in CI; Python declared for installation; local-only projects can be developed; the ZIP
steps fix the commit message and layout verification; a save-a-copy request includes the merge after green CI;
the generation test no longer depends on the Git state of the template.

### Architectural rationale
The owner requires the blueprint to be independent of the model.

### Resolved issues
None.

## Template 0.2.0

### Version delta
Matched to `ai-project-blueprint`: `bootstrap.ps1` and `scripts/bootstrap_project.py` with publication options,
generator tests, `LICENSE`, `.env.example`, `docs/adr/`, ignore rules for Python caches. Only the GitHub and project generator agents remain; the
Logic and Audit agents, `governance/`, `logs/` and `requirements.md` were removed.

### Architectural rationale
The owner requires the blueprint to match `ai-project-blueprint`, adapted to the text-project structure.

### Resolved issues
Entries below describe earlier versions, including the removed review loop.

## Template 0.1.2

### Version delta
Added ZIP installation, single authorization, environment and GitHub preflight, initial publication, public release,
development and "save a copy to GitHub" rules from `ai-project-blueprint`, and `ARCHITECTURE.md`.

### Architectural rationale
The owner requires the blueprint to match `ai-project-blueprint`; the Python gates are replaced by the structure check.

### Resolved audit and logic issues
None: the owner asked for this change; it was not reviewed by the Logic or Audit agent.

## Template 0.1.1

### Version delta
Template folder renamed to `ai-chat-blueprint`; the generator now refuses invalid project and folder names.

### Architectural rationale
Follow the naming structure of `ai-project-blueprint`. "AI Chat Blueprint" stays the readable title.

### Resolved audit and logic issues
The owner asked why the project name did not follow the required structure. The Designer proposed the rename and a
check for the generator, which accepted names with spaces; the owner approved both.

## Template 0.1.0

### Version delta
First version of the template.

### Architectural rationale
The product is text, so code tooling is replaced by version folders, a source index and two review gates. GitHub
safety rules follow `ai-project-blueprint`.

### Resolved audit and logic issues
From the Logic Agent's replies on the design step:
- Removed a rule the owner had not confirmed; completed the review flow; made the reset of `sources/` consistent.
- Added role duties and limits, loop rules, required file contents, working-draft location, approval and numbering
  rules, a requirements file, generator and GitHub agent safeguards, and a defined structure check.
- Added the force-push and push-to-main bans to the rules file and a defined `## Source index` section.

From the Logic Agent's replies on the file step:
- Round 1: Audit payload includes the actions under review; the `WAITING` rule limited to the Logic and Audit
  agents; a place for extraction notes; PowerShell 7 marked as untested.
- Round 2: purposes in the generated directory map; refusal of targets inside the template; delivery of the Logic
  reply stated without conflict with `WAITING`; handoff to `github-agent` defined; this missing file-step record
  added.
