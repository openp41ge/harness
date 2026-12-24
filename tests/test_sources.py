"""Sets pulled in from businesses' own repos, at pinned commits (harness/sources.py)."""

import os
import subprocess

import pytest

from harness import sources
from harness.sources import SourceError

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, env={**os.environ, **GIT_ENV}, check=True,
                          capture_output=True, text=True).stdout.strip()


def business(tmp_path, files):
    """A business's repo, committed, returning it and the commit."""
    repo = tmp_path / "business"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "set")
    return repo, git(repo, "rev-parse", "HEAD")


SET = {
    "Review/harness/sets/shop/set.yaml": "description: A shop.\n",
    "Review/harness/sets/shop/agents/review.yaml": "description: Reviews.\n",
    "Review/harness/images/logs.image": "IMAGE=shop-logs:dev\nPATHS=Review\nDOCKERFILE=Review/Dockerfile\nTEST=node --test\n",
    "Review/Dockerfile": "FROM scratch\n",
}


def test_a_source_names_a_pinned_commit_and_its_sets():
    text = "# Shop's review\n/repos/shop 0123456789abcdef0123456789abcdef01234567 Review/harness shop\n"
    [source] = sources.parse_sources(text)
    assert (source.repo, source.folder, source.sets) == ("/repos/shop", "Review/harness", ["shop"])
    with pytest.raises(SourceError, match="full commit id"):
        sources.parse_sources("/repos/shop main Review/harness shop")
    with pytest.raises(SourceError, match="inside the repo"):
        sources.parse_sources(f"/repos/shop {'0' * 40} ../elsewhere shop")
    with pytest.raises(SourceError, match="two sources"):
        sources.parse_sources(f"/a {'0' * 40} x shop\n/b {'1' * 40} y shop")


def test_sets_are_combined_with_the_deployments_own(tmp_path):
    repo, commit = business(tmp_path, SET)
    own = tmp_path / "own"
    (own / "sets" / "demo").mkdir(parents=True)
    (own / "sets" / "demo" / "set.yaml").write_text("description: Demo.\n")
    out = tmp_path / "out"
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    sources.assemble([source], own, out, cache=tmp_path / "cache")
    assert sorted(p.name for p in (out / "sets").iterdir()) == ["demo", "shop"]
    assert (out / "sets" / "shop" / "agents" / "review.yaml").read_text() == "description: Reviews.\n"


def test_only_what_is_committed_at_that_commit_is_taken(tmp_path):
    repo, commit = business(tmp_path, SET)
    (repo / "Review/harness/sets/shop/agents/review.yaml").write_text("description: Changed.\n")
    git(repo, "commit", "-q", "-am", "later")
    out = tmp_path / "out"
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    sources.assemble([source], None, out, cache=tmp_path / "cache")
    assert (out / "sets" / "shop" / "agents" / "review.yaml").read_text() == "description: Reviews.\n"


def test_a_source_provides_exactly_the_sets_its_line_names(tmp_path):
    repo, commit = business(tmp_path, {**SET, "Review/harness/sets/other/set.yaml": "description: x\n"})
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    with pytest.raises(SourceError, match="set other, which its line doesn't name"):
        sources.assemble([source], None, tmp_path / "out", cache=tmp_path / "cache")
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop other missing")
    with pytest.raises(SourceError, match="no set missing"):
        sources.assemble([source], None, tmp_path / "out2", cache=tmp_path / "cache")


def test_a_source_cannot_replace_one_of_the_deployments_sets(tmp_path):
    repo, commit = business(tmp_path, SET)
    own = tmp_path / "own"
    (own / "sets" / "shop").mkdir(parents=True)
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    with pytest.raises(SourceError, match="the deployment's own config too"):
        sources.assemble([source], own, tmp_path / "out", cache=tmp_path / "cache")


def test_an_unknown_commit_is_refused(tmp_path):
    repo, _ = business(tmp_path, SET)
    [source] = sources.parse_sources(f"{repo} {'0' * 40} Review/harness shop")
    with pytest.raises(SourceError, match="isn't on any branch or tag"):
        sources.assemble([source], None, tmp_path / "out", cache=tmp_path / "cache")


def test_images_are_named_for_the_sources_sets(tmp_path):
    repo, commit = business(tmp_path, SET)
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    [(_, image)] = sources.images([source], cache=tmp_path / "cache")
    assert (image.name, image.paths, image.dockerfile, image.test) == ("shop-logs:dev", ["Review"], "Review/Dockerfile", "node --test")
    for text, error in [
        ("IMAGE=harness:dev\nPATHS=x\nDOCKERFILE=x", "must be named <set>-<name>"),
        ("IMAGE=shop-x\nPATHS=../x\nDOCKERFILE=x", "inside the repo"),
        ("IMAGE=shop-x\nPATHS=x", "DOCKERFILE is missing"),
        ("IMAGE=shop-x\nPATHS=x\nDOCKERFILE=x\nRUN=rm -rf /", "expected one of"),
    ]:
        with pytest.raises(SourceError, match=error):
            sources.parse_image(source, "f.image", text)


def test_the_host_builds_from_what_it_is_sent_and_tests_without_a_network(tmp_path):
    repo, commit = business(tmp_path, SET)
    [source] = sources.parse_sources(f"{repo} {commit} Review/harness shop")
    image = sources.parse_image(source, "f.image", "IMAGE=shop-logs:dev\nPATHS=Review\nDOCKERFILE=Review/Dockerfile\nTEST=echo '$(x)'; true")
    script = sources.remote_build(image, "/home/h/harness")
    assert "rm -rf /home/h/harness/toolservers/shop-logs && mkdir -p /home/h/harness/toolservers/shop-logs" in script
    assert "docker run --rm --network none shop-logs:dev sh -c 'echo '\"'\"'$(x)'\"'\"'; true'" in script
