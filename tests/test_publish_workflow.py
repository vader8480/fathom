"""The Publish workflow (.github/workflows/publish.yml) keeps its triggers, platforms and permissions.

The workflow itself only runs on GitHub, so these are text checks on the file. They pin
the BuildKit cache setup in particular: `workflow_run` jobs get a read-only Actions cache,
and a `cache-to: type=gha` export there fails the whole build ("cache write denied: token
has no writable scopes") after the image is built, so nothing is pushed. They also pin
how the image job pulls its Docker Hub images: anonymous pulls from the runners get
throttled, so each pull has a second source and Docker Hub is used logged in when the
optional DOCKERHUB_USERNAME / DOCKERHUB_TOKEN secrets exist.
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

    def test_registry_pulls_use_a_mirror_and_retry_from_another_source(self):
        image = self.jobs["image"]
        self.assertRegex(
            image,
            r"- id: qemu\n\s+continue-on-error: true\n\s+uses: docker/setup-qemu-action@v4\n"
            r"\s+with:\n\s+image: mirror\.gcr\.io/tonistiigi/binfmt:latest\n",
        )
        self.assertRegex(
            image,
            r"- if: steps\.qemu\.outcome == 'failure'\n\s+uses: docker/setup-qemu-action@v4\n"
            r"\s+with:\n\s+platforms: arm64,arm\n",
        )
        self.assertRegex(
            image,
            r"- id: buildx\n\s+continue-on-error: true\n\s+uses: docker/setup-buildx-action@v4\n"
            r"\s+with:\n\s+driver-opts: image=mirror\.gcr\.io/moby/buildkit:buildx-stable-1\n",
        )
        self.assertRegex(image, r"- if: steps\.buildx\.outcome == 'failure'\n\s+uses: docker/setup-buildx-action@v4\n")
        for step in ("qemu", "buildx", "build"):
            self.assertRegex(image, r"- if: steps\.%s\.outcome == 'failure'\n\s+run: sleep \d+\n" % step)

        dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
        default = re.search(r"^ARG PYTHON_IMAGE=(\S+)$", dockerfile, re.M).group(1)
        self.assertNotIn("/", default, "the Dockerfile default is expected to be a Docker Hub library image")
        hub = "'docker.io/library/%s'" % default
        ecr = "'public.ecr.aws/docker/library/%s'" % default
        gcr = "'mirror.gcr.io/library/%s'" % default
        first = "${{ env.HAS_DOCKERHUB == 'true' && %s || %s }}" % (hub, ecr)
        retry = "${{ env.HAS_DOCKERHUB == 'true' && %s || %s }}" % (ecr, gcr)
        self.assertRegex(
            image,
            r"id: build\n\s+continue-on-error: true\n\s+uses: docker/build-push-action@v7\n\s+env:\n"
            r"\s+PYTHON_IMAGE: %s\n\s+with: &build\n" % re.escape(first),
        )
        self.assertRegex(
            image,
            r"if: steps\.build\.outcome == 'failure'\n\s+uses: docker/build-push-action@v7\n\s+env:\n"
            r"\s+PYTHON_IMAGE: %s\n\s+with: \*build\n" % re.escape(retry),
        )
        self.assertIn("PYTHON_IMAGE=${{ env.PYTHON_IMAGE }}\n", image)
        self.assertEqual(image.count("uses: docker/build-push-action@v7"), 2)

    def test_optional_docker_hub_login_comes_first_and_keeps_the_token_in_one_step(self):
        image = self.jobs["image"]
        self.assertIn(
            "    env:\n      HAS_DOCKERHUB: ${{ secrets.DOCKERHUB_USERNAME != '' && secrets.DOCKERHUB_TOKEN != '' }}\n",
            image,
        )
        login = image.index("- name: Log in to Docker Hub\n        if: env.HAS_DOCKERHUB == 'true'\n")
        self.assertLess(login, image.index("- id: qemu"))
        self.assertEqual(image.count("secrets.DOCKERHUB_TOKEN"), 2)
        self.assertIn("password: ${{ secrets.DOCKERHUB_TOKEN }}", image)

    def test_release_and_main_plan(self):
        plan = self.jobs["plan"]
        self.assertIn('tags="${image}:${DEFAULT_BRANCH},${image}:sha-${short}"', plan)
        self.assertIn('tags="${tags},${image}:latest"', plan)
        self.assertIn('docker buildx imagetools inspect "${image}:sha-${short}"', plan)
        self.assertIn("github.event.workflow_run.event == 'pull_request'", plan)
        self.assertIn("if: needs.plan.outputs.release == 'true'", self.jobs["chart"])


if __name__ == "__main__":
    unittest.main()
