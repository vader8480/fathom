"""The macOS desktop client in desktop/ stays in step with the app and out of everything else.

It is an Electron shell around a running server, so there is nothing to import here: these
checks pin the version, the dependency list, what git, the container image and the Python
package pick up, and the Desktop workflow's triggers and secrets. The client's own logic is
tested in tests/js/desktop-core.test.mjs and the built app by the Desktop workflow.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest

try:
    from _helpers import REPO
except ImportError:  # pragma: no cover
    from tests._helpers import REPO

DESKTOP = REPO / "desktop"
WORKFLOW = REPO / ".github" / "workflows" / "desktop.yml"
SIGNING_SECRETS = ("CSC_LINK", "CSC_KEY_PASSWORD", "APPLE_ID", "APPLE_APP_SPECIFIC_PASSWORD", "APPLE_TEAM_ID")
GIT = shutil.which("git")


def _version() -> str:
    text = (REPO / "fathom" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__ = "([^"]+)"$', text, re.M)
    assert m, "fathom/__init__.py has no __version__"
    return m.group(1)


def _package() -> dict:
    return json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))


def _tracked(path: str) -> list:
    out = subprocess.run([GIT, "ls-files", "--", path], cwd=str(REPO), capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line]


class DesktopPackage(unittest.TestCase):
    def test_version_follows_the_app(self):
        version = _version()
        self.assertEqual(_package()["version"], version, "desktop/package.json version must equal fathom.__version__")
        lock = json.loads((DESKTOP / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["version"], version, "desktop/package-lock.json is stale: run `npm install` in desktop/")
        self.assertEqual(lock["packages"][""]["version"], version)

    def test_electron_and_electron_builder_are_the_only_dependencies(self):
        pkg = _package()
        self.assertEqual(sorted(pkg["devDependencies"]), ["electron", "electron-builder"])
        self.assertNotIn("dependencies", pkg, "the app must not ship node_modules")
        lock = json.loads((DESKTOP / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["packages"][""]["devDependencies"], pkg["devDependencies"])

    def test_expected_files(self):
        for rel in ("package.json", "package-lock.json", "electron-builder.config.js", "README.md", "src/main.js", "src/core.js",
                    "src/preload.js", "src/connect.html", "src/connect.js", "src/connect.css", "build/icon.icns", "build/icon.png",
                    "build/entitlements.mac.plist", "scripts/e2e-smoke.mjs", "scripts/make-icon.mjs", "scripts/make-update-feed.mjs"):
            self.assertTrue((DESKTOP / rel).is_file(), "missing desktop/%s" % rel)
        self.assertEqual((DESKTOP / "build" / "icon.icns").read_bytes()[:4], b"icns")

    def test_no_credentials_in_the_tree(self):
        skip = {"node_modules", "dist"}
        for path in DESKTOP.rglob("*"):
            if skip.intersection(path.relative_to(DESKTOP).parts) or not path.is_file():
                continue
            self.assertNotIn(path.suffix.lower(), (".p12", ".pfx", ".pem", ".key", ".cer", ".provisionprofile", ".env"),
                             "desktop/%s looks like signing material" % path.relative_to(DESKTOP))
            if path.suffix in (".js", ".mjs", ".json", ".plist", ".md", ".html"):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"-----BEGIN [A-Z ]*PRIVATE KEY-----", str(path))
                for name in SIGNING_SECRETS:
                    self.assertNotRegex(text, r"%s\s*[:=]\s*['\"][^'\"]+['\"]" % name, "%s sets %s" % (path, name))


class DesktopStaysOutOfTheServer(unittest.TestCase):
    @unittest.skipUnless(GIT and (REPO / ".git").exists(), "needs a git checkout")
    def test_git_ignores_dependencies_and_build_output_but_keeps_build_resources(self):
        def ignored(path: str) -> bool:
            return subprocess.run([GIT, "check-ignore", "-q", path], cwd=str(REPO)).returncode == 0

        self.assertTrue(ignored("desktop/node_modules/electron/index.js"))
        self.assertTrue(ignored("desktop/dist/Fathom-0.0.0-mac-universal.dmg"))
        self.assertFalse(ignored("desktop/build/icon.icns"), "the root .gitignore's build/ must not hide desktop/build/")
        self.assertFalse(ignored("desktop/package-lock.json"))
        self.assertEqual(_tracked("desktop/node_modules"), [])
        self.assertEqual(_tracked("desktop/dist"), [])

    def test_container_image_leaves_the_desktop_client_out(self):
        ignore = (REPO / ".dockerignore").read_text(encoding="utf-8").split()
        self.assertIn("desktop", ignore)
        self.assertIn("**/node_modules", ignore)
        sources = set()
        for line in (REPO / "Dockerfile").read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:COPY|ADD)\s+(?!--from=)(.+)$", line)
            if m:
                sources.update(m.group(1).split()[:-1])
        self.assertEqual(sources, {"pyproject.toml", "README.md", "fathom"}, "the image is built from these paths only")

    def test_python_package_and_chart_leave_it_out(self):
        text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r"^packages = \[(.*)\]$", text, re.M)
        self.assertTrue(m, "pyproject.toml lists its packages explicitly")
        for name in re.findall(r'"([^"]+)"', m.group(1)):
            self.assertTrue(name == "fathom" or name.startswith("fathom."), name)
        self.assertNotIn("desktop", text)
        chart = REPO / "deploy" / "helm" / "fathom"
        for path in chart.rglob("*"):
            self.assertNotIn(path.name, ("node_modules", "package.json"), "%s does not belong in the chart" % path)


class DesktopWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_runs_on_release_tags_and_by_hand_only(self):
        m = re.search(r"^on:\n((?:[ \t]+.*\n|\n)+)", self.text, re.M)
        self.assertTrue(m, "desktop.yml has no on: block")
        triggers = [line.rstrip() for line in m.group(1).splitlines() if line.strip()]
        self.assertEqual(triggers, ["  push:", '    tags: ["v*"]', "  workflow_dispatch:"],
                         "the Desktop workflow adds no check to pull requests and runs on v* tags or by hand")
        self.assertIn("runs-on: macos-", self.text)

    def test_signing_comes_from_secrets_only(self):
        for name in SIGNING_SECRETS:
            uses = re.findall(r"^\s*%s:\s*(.*)$" % name, self.text, re.M)
            self.assertTrue(uses, "%s is not passed to the build" % name)
            for value in uses:
                self.assertEqual(value, "${{ secrets.%s }}" % name)
        known = set(SIGNING_SECRETS) | {"GITHUB_TOKEN"}
        self.assertLessEqual(set(re.findall(r"secrets\.([A-Z0-9_]+)", self.text)), known)

    def test_only_the_release_job_can_write(self):
        self.assertRegex(self.text, r"(?m)^permissions:\n  contents: read$")
        self.assertEqual(len(re.findall(r"contents: write", self.text)), 1)
        release = self.text[self.text.index("\n  release:"):]
        self.assertIn("contents: write", release)
        self.assertIn("if: startsWith(github.ref, 'refs/tags/v')", release)
        build = self.text[:self.text.index("\n  release:")]
        self.assertNotIn("GITHUB_TOKEN", build)
        self.assertIn("persist-credentials: false", build)

    def test_ci_and_publish_do_not_build_the_desktop_app(self):
        for name in ("ci.yml", "publish.yml"):
            text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertNotIn("desktop", text, name)


if __name__ == "__main__":
    unittest.main()
