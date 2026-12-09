"""Generator-only regression tests (standard library; no GitHub access)."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap_project as bp  # noqa: E402


def run(*args: str, template: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(template / "scripts" / "bootstrap_project.py"), *args],
        capture_output=True, text=True, errors="replace",
    )  # fmt: skip


class GeneratorTests(unittest.TestCase):
    def test_names(self) -> None:
        self.assertIsNone(bp.validate_names("my-chat-project"))
        for bad in ("My Chat", "x-", "con.docs", "a" * 47):
            self.assertIsNotNone(bp.validate_names(bad), bad)

    def test_remote_url(self) -> None:
        self.assertEqual(bp.github_repo_name("https://github.com/o/r.git"), "o/r")
        with self.assertRaises(RuntimeError):
            bp.github_repo_name("https://example.com/o/r.git")

    def test_argument_errors(self) -> None:
        for extra in (["--push"], ["--watch"], ["--public"], ["--skip-local-checks"],
                      ["--gh-repo", "o/r"]):  # fmt: skip
            done = run("--target", "unused-target", *extra)
            self.assertEqual(done.returncode, 2, extra)
            self.assertIn("RESULT: failed", done.stdout)

    def test_inside_template_is_refused(self) -> None:
        done = run("--target", str(ROOT / "neg-inside"))
        self.assertEqual(done.returncode, 1)
        self.assertFalse((ROOT / "neg-inside").exists())

    def test_local_generation(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            template = Path(folder) / "template"
            skip = shutil.ignore_patterns(".git", "release", "__pycache__")
            shutil.copytree(ROOT, template, ignore=skip)
            target = Path(folder) / "sample-project"
            done = run("--target", str(target), template=template)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("RESULT: success", done.stdout)
            for name in bp.GENERATOR_ONLY:
                self.assertFalse((target / name).exists(), name)
            self.assertNotIn("bootstrap.ps1", (target / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertTrue((target / "agents" / "github-agent.md").is_file())
            self.assertTrue((target / "deliverables" / "git-github.md").is_file())
            self.assertTrue((target / "orchestrator.lock").is_file())
            self.assertTrue((target / "scripts" / "sync-orchestrator.ps1").is_file())
            self.assertEqual((target / "CLAUDE.md").read_text(encoding="utf-8").strip(), "@AGENTS.md")
            self.assertTrue((target / ".gemini" / "settings.json").is_file())


if __name__ == "__main__":
    unittest.main()
