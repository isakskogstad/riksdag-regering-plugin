"""Offline guards for the directory's pre-submission checklist and the plugin's own promises.

Run from the plugin root: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import ast
import json
import fnmatch
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"

# Canonical script -> skills that carry an identical copy. Every skill is self-contained
# because chat and Cowork copy a single skill folder into the sandbox.
BOTH = ["lagstiftningskedja", "samla-underlag", "bevakning", "kom-igang"]
COPIES = {
    SKILLS / "riksdagen" / "scripts" / "riksdagen.py": [
        SKILLS / name / "scripts" / "riksdagen.py" for name in BOTH + ["partiernas-standpunkter", "anforanden"]
    ],
    SKILLS / "regeringen" / "scripts" / "regeringen.py": [
        SKILLS / name / "scripts" / "regeringen.py" for name in BOTH + ["remisser"]
    ],
}

# Hosts the README declares. Each script may only fetch from its own hosts; link hosts appear in results only.
FETCH_HOSTS = {
    "riksdagen.py": {"data.riksdagen.se"},
    "regeringen.py": {"g0v.se", "www.regeringen.se"},
}
LINK_HOSTS = {"www.regeringen.se", "regeringen.se", "www.riksdagen.se", "riksdagen.se"}
ALL_FETCH_HOSTS = set().union(*FETCH_HOSTS.values())
MAX_DESCRIPTION = 1024  # Agent Skills specification

MAX_TEXT_FILE = 256 * 1024
MAX_FILES = 512
BINARY_OK = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ttf", ".otf", ".woff", ".woff2"}
SYSTEM_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__"}
FORBIDDEN_MODULES = {"subprocess", "socket", "ctypes", "pickle", "marshal"}


def ignored_by_git(rel: Path) -> bool:
    """Match the simple name and folder patterns in .gitignore (all this repository uses)."""
    patterns = [
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    for pattern in patterns:
        if pattern.endswith("/"):
            folder = pattern.rstrip("/")
            if folder in rel.parts[:-1] or rel.as_posix().startswith(folder + "/"):
                return True
        elif fnmatch.fnmatch(rel.name, pattern) or fnmatch.fnmatch(rel.as_posix(), pattern):
            return True
    return False


def plugin_files() -> list[Path]:
    """Files a submission would contain: everything on disk that .gitignore does not exclude."""
    files = []
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if path.is_file() and ".git" not in rel.parts and not ignored_by_git(rel):
            files.append(path)
    return files


def scripts() -> list[Path]:
    return sorted(SKILLS.glob("*/scripts/*.py"))


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        return {}
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and re.fullmatch(r"[A-Za-z-]+", key):
            fields[key] = value.strip()
    return fields


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))

    def test_name_pattern(self) -> None:
        name = self.manifest["name"]
        self.assertRegex(name, r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
        self.assertNotIn(name, {"claude", "anthropic", "official", "plugin", "mcp", "test"})

    def test_recommended_fields(self) -> None:
        for field in ("description", "author", "version", "license"):
            self.assertTrue(self.manifest.get(field), field)
        self.assertRegex(self.manifest["version"], r"^\d+\.\d+\.\d+$")

    def test_no_server_components(self) -> None:
        # hooks/hooks.json is loaded automatically, so it must not be listed in the manifest either.
        for key in ("mcpServers", "hooks", "lspServers"):
            self.assertNotIn(key, self.manifest)
        # A top-level bin/ stops chat and Cowork from installing the plugin at all.
        for name in (".mcp.json", "bin", "package.json"):
            self.assertFalse((ROOT / name).exists(), name)

    def test_network_hosts_match_what_the_scripts_fetch(self) -> None:
        self.assertEqual(set(self.manifest["network"]["hosts"]), ALL_FETCH_HOSTS)

    def test_icon_exists(self) -> None:
        self.assertTrue((ROOT / self.manifest["icon"]).is_file())


class ReadmeAndLicenseTest(unittest.TestCase):
    def test_readme_length_and_disclosure(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        prose = re.sub(r"```.*?```", "", text, flags=re.S)
        self.assertGreaterEqual(len(prose.split()), 40)
        for host in ALL_FETCH_HOSTS:
            self.assertIn(host, prose, f"README must disclose {host}")
        self.assertIn("nofficiell", prose)

    def test_license_file(self) -> None:
        self.assertTrue((ROOT / "LICENSE").is_file())


class FilesTest(unittest.TestCase):
    def test_system_files_are_gitignored(self) -> None:
        for name in SYSTEM_FILES:
            self.assertTrue(ignored_by_git(Path(name)), name)

    def test_no_invisible_characters_in_source(self) -> None:
        # Zero-width and soft-hyphen literals read as obfuscation to a security scan; use escapes.
        invisible = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")
        for path in plugin_files():
            if path.suffix in {".py", ".md", ".json", ".sh", ".svg"}:
                self.assertIsNone(invisible.search(path.read_text(encoding="utf-8")), path)

    def test_file_limits(self) -> None:
        files = plugin_files()
        self.assertLessEqual(len(files), MAX_FILES)
        for path in files:
            self.assertNotIn(path.name, SYSTEM_FILES, path)
            self.assertFalse(path.is_symlink(), path)
            self.assertNotRegex(path.name, r"[:]|[. ]$", path)
            if path.suffix.lower() not in BINARY_OK:
                self.assertLess(path.stat().st_size, MAX_TEXT_FILE, path)
                path.read_text(encoding="utf-8")  # must be a text file

    def test_skills_have_valid_frontmatter(self) -> None:
        skill_dirs = sorted(p for p in SKILLS.iterdir() if p.is_dir())
        self.assertEqual(
            [p.name for p in skill_dirs],
            [
                "anforanden",
                "bevakning",
                "kom-igang",
                "lagstiftningskedja",
                "partiernas-standpunkter",
                "regeringen",
                "remisser",
                "riksdagen",
                "samla-underlag",
            ],
        )
        for skill in skill_dirs:
            fields = frontmatter(skill / "SKILL.md")
            # Only fields that uploads outside Claude Code accept (the Agent Skills specification plus
            # allowed-tools); any other key is a hard error there.
            self.assertLessEqual(
                set(fields), {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}, skill.name
            )
            # The grant must cover exactly the bundled scripts, in the same quoted form the body uses.
            bundled = sorted(p.name for p in (skill / "scripts").glob("*.py"))
            granted = sorted(re.findall(r'Bash\(python3 "\$\{CLAUDE_SKILL_DIR\}/scripts/([a-z]+\.py)" \*\)', fields.get("allowed-tools", "")))
            self.assertEqual(granted, bundled, skill.name)
            self.assertEqual(len(re.findall(r"Bash\(", fields.get("allowed-tools", ""))), len(bundled), skill.name)
            self.assertEqual(fields.get("name"), skill.name)
            self.assertGreater(len(fields.get("description", "")), 80, skill.name)
            self.assertLessEqual(len(fields["description"]), MAX_DESCRIPTION, skill.name)
            body = (skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertLess(body.count("\n"), 500, skill.name)
            # "$" followed by a digit or ARGUMENTS is an argument placeholder in Claude Code.
            self.assertNotRegex(body, r"\$(\d|ARGUMENTS)", skill.name)
            # Unquoted paths would not match the allowed-tools rule and would prompt for permission.
            self.assertNotRegex(body, r"python3 \$\{CLAUDE_SKILL_DIR\}", skill.name)

    def test_agents_have_frontmatter(self) -> None:
        agents = sorted((ROOT / "agents").glob("*.md"))
        self.assertEqual([a.stem for a in agents], ["debattanalytiker", "faktagranskare", "partiforskare", "utredare"])
        skill_names = {p.name for p in SKILLS.iterdir() if p.is_dir()}
        for agent in agents:
            fields = frontmatter(agent)
            self.assertEqual(fields.get("name"), agent.stem)
            self.assertTrue(fields.get("description", "").startswith("Use this agent when"), agent.name)
            # Plugin agents ignore these fields; keep them out so nothing looks like a permission change.
            self.assertFalse({"hooks", "mcpServers", "permissionMode"} & set(fields), agent.name)
            # A preloaded skill (the `skills` field) does not carry its allowed-tools into the agent, so every script
            # call would be denied or prompted. Agents load their skills with the Skill tool instead; the directory's
            # validator also rejects the field.
            self.assertNotIn("skills", fields, agent.name)
            self.assertIn("Skill", fields.get("tools", ""), agent.name)
            loaded = set(re.findall(r"`riksdag-regering:([a-z-]+)`", agent.read_text(encoding="utf-8")))
            self.assertTrue(loaded, agent.name)
            self.assertLessEqual(loaded, skill_names, agent.name)
            self.assertIn("med Skill-verktyget, innan du kör något annat", agent.read_text(encoding="utf-8"), agent.name)
            self.assertRegex(fields.get("maxTurns", ""), r"^\d+$", agent.name)

    def test_referenced_files_exist(self) -> None:
        for skill_md in SKILLS.glob("*/SKILL.md"):
            text = skill_md.read_text(encoding="utf-8")
            for rel in set(re.findall(r"\b((?:scripts|references|assets)/[A-Za-z0-9_.-]+\.(?:py|md|json))\b", text)):
                self.assertTrue((skill_md.parent / rel).is_file(), f"{skill_md.parent.name}: {rel}")


class CommandsTest(unittest.TestCase):
    def test_commands_have_description_and_no_placeholders(self) -> None:
        commands = sorted((ROOT / "commands").glob("*.md"))
        self.assertTrue(commands)
        skill_names = {p.name for p in SKILLS.iterdir() if p.is_dir()}
        for command in commands:
            fields = frontmatter(command)
            self.assertGreater(len(fields.get("description", "")), 40, command.name)
            self.assertNotIn(command.stem, skill_names, f"{command.name} collides with a skill")
            # Chat loads commands as skills and does not substitute argument placeholders.
            self.assertNotRegex(command.read_text(encoding="utf-8"), r"\$(\d|ARGUMENTS)", command.name)

    def test_nothing_runs_automatically_on_the_users_machine(self) -> None:
        # Deliberate choice: everything here runs only when Claude is asked to run a skill script.
        # Hooks and local servers do not load in chat, and a top-level bin/ blocks installation there.
        for name in ("hooks", ".mcp.json", ".lsp.json", "bin", "monitors", "workflows"):
            self.assertFalse((ROOT / name).exists(), name)


class ScriptsTest(unittest.TestCase):
    def test_copies_are_identical(self) -> None:
        for source, copies in COPIES.items():
            for copy in copies:
                self.assertEqual(source.read_bytes(), copy.read_bytes(), f"{copy} differs from {source}")

    def test_standard_library_only(self) -> None:
        stdlib = getattr(sys, "stdlib_module_names", None)
        for path in scripts():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    modules = [(node.module or "").split(".")[0]]
                for module in modules:
                    self.assertNotIn(module, FORBIDDEN_MODULES, f"{path.name} imports {module}")
                    if stdlib is not None:
                        self.assertIn(module, stdlib, f"{path.name} imports non-stdlib module {module}")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, FORBIDDEN_CALLS, f"{path.name} calls {node.func.id}")

    def test_only_declared_hosts(self) -> None:
        for path in scripts():
            hosts = {
                host.rstrip(".")
                for host in re.findall(r"https?://([A-Za-z0-9.-]+)", path.read_text(encoding="utf-8"))
            }
            self.assertLessEqual(hosts, FETCH_HOSTS[path.name] | LINK_HOSTS, f"{path.name}: {hosts}")

    def test_no_environment_credentials(self) -> None:
        for path in scripts():
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?i)(api[_-]?key|token|secret|password)\s*=", path.name)


if __name__ == "__main__":
    unittest.main()
