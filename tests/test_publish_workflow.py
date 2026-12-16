"""The Publish workflow (.github/workflows/publish.yml) keeps its triggers, platforms and permissions.

The workflow itself only runs on GitHub, so these are text checks on the file. They pin
the BuildKit cache setup in particular: `workflow_run` jobs get a read-only Actions cache,
and a `cache-to: type=gha` export there fails the whole build ("cache write denied: token
has no writable scopes") after the image is built, so nothing is pushed. They also pin
the image job's Docker Hub images to mirror.gcr.io, since anonymous Docker Hub pulls from
the runners get refused at times.
"""

from __future__ import annotations

import re
import unittest
from typing import Dict

try:
    from _helpers import REPO
except ImportError:  # pragma: no cover
    from tests._helpers import REPO

WORKFLOW = REPO / ".github" / "workflows" / "publish.yml"


def _jobs(text: str) -> Dict[str, str]:
    body = text[text.index("\njobs:\n"):]
    parts = re.split(r"^  ([a-z][a-z0-9-]*):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def _permissions(block: str) -> Dict[str, str]:
    m = re.search(r"^    permissions:\n((?:      [a-z-]+: [a-z]+\n)+)", block, re.M)
    if not m:
        return {}
    return dict(re.findall(r"^      ([a-z-]+): ([a-z]+)$", m.group(1), re.M))


class PublishWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.jobs = _jobs(cls.text)

    def test_triggers(self):
        on = self.text[self.text.index("\non:\n"):self.text.index("\nconcurrency:")]
        self.assertIn("branches: [main]", on)
        self.assertIn('tags: ["v*"]', on)
        self.assertRegex(on, r"workflow_run:\n\s+workflows: \[CI\]\n\s+types: \[completed\]")
        self.assertIn("workflow_dispatch:", on)

    def test_jobs(self):
        self.assertEqual(sorted(self.jobs), ["chart", "chart-validate", "image", "plan"])

    def test_multi_arch(self):
        self.assertIn("PLATFORMS: linux/amd64,linux/arm64,linux/arm/v7", self.text)
        self.assertIn("platforms: ${{ env.PLATFORMS }}", self.jobs["image"])
        self.assertIn("platforms: arm64,arm", self.jobs["image"])

    def test_least_privilege(self):
        self.assertRegex(self.text, r"\npermissions:\n  contents: read\n\n")
        self.assertEqual(_permissions(self.jobs["plan"]), {"contents": "read", "packages": "read"})
        self.assertEqual(_permissions(self.jobs["chart-validate"]), {})
        self.assertEqual(_permissions(self.jobs["image"]), {"contents": "read", "packages": "write"})
        self.assertEqual(_permissions(self.jobs["chart"]), {"contents": "read", "packages": "write"})
        self.assertNotIn("actions: write", self.text)
        self.assertEqual(self.text.count("persist-credentials: false"), 4)

    def test_cache_is_read_only_for_workflow_run(self):
        image = self.jobs["image"]
        self.assertIn("cache-from: type=gha\n", image)
        cache_to = re.findall(r"^\s+cache-to: (.+)$", image, re.M)
        self.assertEqual(
            cache_to,
            ["${{ github.event_name != 'workflow_run' && 'type=gha,mode=max,ignore-error=true' || '' }}"],
            "workflow_run jobs must not export to the gha cache, and a cache error must not fail a publish",
        )

    def test_docker_hub_images_come_from_the_mirror(self):
        image = self.jobs["image"]
        self.assertIn("image: mirror.gcr.io/tonistiigi/binfmt:latest", image)
        self.assertIn("driver-opts: image=mirror.gcr.io/moby/buildkit:buildx-stable-1", image)
        dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
        default = re.search(r"^ARG PYTHON_IMAGE=(\S+)$", dockerfile, re.M).group(1)
        self.assertNotIn("/", default, "the Dockerfile default is expected to be a Docker Hub library image")
        self.assertIn("PYTHON_IMAGE=mirror.gcr.io/library/%s\n" % default, image)

    def test_release_and_main_plan(self):
        plan = self.jobs["plan"]
        self.assertIn('tags="${image}:${DEFAULT_BRANCH},${image}:sha-${short}"', plan)
        self.assertIn('tags="${tags},${image}:latest"', plan)
        self.assertIn('docker buildx imagetools inspect "${image}:sha-${short}"', plan)
        self.assertIn("github.event.workflow_run.event == 'pull_request'", plan)
        self.assertIn("if: needs.plan.outputs.release == 'true'", self.jobs["chart"])


if __name__ == "__main__":
    unittest.main()
