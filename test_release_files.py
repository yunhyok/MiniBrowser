"""The version is named in app_version.py. Documents, build scripts and the release workflow must agree with it."""
import re
import unittest
from pathlib import Path

import agy_client
import codex_client
import mini_browser as mb
from app_version import APP_VERSION

ROOT = Path(__file__).parent


def text(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


class ReleaseFiles(unittest.TestCase):
    def test_application_and_documents_name_the_same_version(self):
        self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+$")
        for module in (mb, agy_client, codex_client):
            self.assertIs(module.APP_VERSION, APP_VERSION, module.__name__)
        self.assertEqual(mb.APP_DISPLAY_NAME, f"MiniBrowser {APP_VERSION}")
        readme = text("README.md")
        self.assertTrue(readme.startswith(f"# MiniBrowser {APP_VERSION}\n"))
        self.assertEqual(set(re.findall(r"MiniBrowser-(\d+\.\d+\.\d+)-portable", readme)), {APP_VERSION})
        for name in ("browser-ko.md", "codex-ko.md", "antigravity-ko.md"):
            self.assertIn(f"MiniBrowser {APP_VERSION} ", text("docs", name).splitlines()[0], name)

    def test_release_notes_for_this_version_give_a_title_and_the_published_files(self):
        notes = text("docs", "release-notes", f"v{APP_VERSION}.md").splitlines()
        # The release workflow uses the first line as the title and the rest as the description.
        self.assertTrue(notes[0].startswith(f"# MiniBrowser v{APP_VERSION} "), notes[0])
        body = "\n".join(notes[1:])
        for expected in ("MiniBrowserSetup.exe", f"MiniBrowser-{APP_VERSION}-portable.zip", "SHA256SUMS.txt", "{{run_url}}"):
            self.assertIn(expected, body)
        self.assertEqual(set(re.findall(r"/blob/([^/]+)/", body)), {f"v{APP_VERSION}"})
        for linked in re.findall(r"/blob/[^/]+/([^)\s#]+)", body):
            self.assertTrue(ROOT.joinpath(linked).is_file(), linked)

    def test_build_scripts_and_release_workflow_read_the_version_from_one_place(self):
        self.assertEqual(len(re.findall(r'^APP_VERSION = "[^"]+"$', text("app_version.py"), re.MULTILINE)), 1)
        for parts in (("build_installer.ps1",), ("tools", "verify_installer.ps1"), ("scripts", "test-packaged-start.ps1"),
                      (".github", "workflows", "installer-release.yml")):
            source = text(*parts)
            self.assertIn("app_version.py", source, parts)
            self.assertNotRegex(source, r"MiniBrowser-\d|v\d+\.\d+\.\d+", parts)

    def test_build_packages_every_logo_that_a_launcher_button_shows(self):
        logos = sorted(path.name for path in ROOT.joinpath("assets", "logos").glob("*.png"))
        self.assertEqual(logos, ["antigravity.png", "chatgpt.png", "claude.png", "codex.png"])
        for name in logos:
            data = ROOT.joinpath("assets", "logos", name).read_bytes()
            # A PNG file of 96 by 96 pixels with an alpha channel.
            self.assertEqual((data[:8], data[12:16], data[16:24], data[25]),
                             (b"\x89PNG\r\n\x1a\n", b"IHDR", (96).to_bytes(4, "big") * 2, 6), name)
        self.assertIn(r"('assets\\logos\\*.png', 'assets\\logos')", text("MiniBrowser.spec"))
        self.assertIn('throw "The app was built without the logo', text("build_installer.ps1"))
        notice = text("assets", "logos", "NOTICE.md")
        for name in logos:
            self.assertIn(f"`{name}`", notice)
        self.assertIn("MIT License", notice)
        self.assertIn("trademarks", notice)

    def test_release_workflow_starts_the_packaged_program_before_it_publishes(self):
        workflow = text(".github", "workflows", "installer-release.yml")
        steps = re.findall(r"^      - name: (.+)$", workflow, re.MULTILINE)
        order = [steps.index(name) for name in ("Build installer", "Start the packaged program", "Publish new release")]
        self.assertEqual(order, sorted(order), steps)
        self.assertIn("run: ./scripts/test-packaged-start.ps1 -App dist/MiniBrowser/MiniBrowser.exe\n", workflow)
        self.assertTrue(ROOT.joinpath("scripts", "test-packaged-start.ps1").is_file())


if __name__ == "__main__":
    unittest.main()
