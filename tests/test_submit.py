"""A submission from the deployment's repo: checked whole, nothing removed unseen, and committed."""

import io
import subprocess
import tarfile
from pathlib import Path

from harness import config
from harness.submit import submit

ROOT = Path(__file__).resolve().parent.parent
POLICIES = ROOT / "policies"
EXAMPLE = ROOT / "tests" / "fixtures" / "config"


def tar_of(files: dict[str, str], extra=None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(path)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        if extra:
            archive.addfile(extra)
    return buffer.getvalue()


def example() -> dict[str, str]:
    return {p.relative_to(EXAMPLE).as_posix(): p.read_text() for p in EXAMPLE.rglob("*.yaml")}


def log(folder: Path) -> list[str]:
    return subprocess.run(["git", "-C", str(folder), "log", "--format=%s"], capture_output=True, text=True).stdout.splitlines()


def test_a_submission_becomes_the_config_and_is_committed(tmp_path):
    code, said = submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=False)
    assert code == 0, said
    assert config.load(tmp_path, POLICIES).agent("demo", "assistant")
    assert len(log(tmp_path)) == 1
    # The same again changes nothing, and commits nothing.
    code, said = submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=False)
    assert code == 0 and "already has" in said[0] and len(log(tmp_path)) == 1


def test_without_apply_nothing_changes(tmp_path):
    code, said = submit(tar_of(example()), tmp_path, POLICIES, do_apply=False, remove=False)
    assert code == 0 and any(line.startswith("+ sets/demo/agents/assistant.yaml") for line in said)
    assert not (tmp_path / "sets").exists()


def test_a_wrong_submission_changes_nothing(tmp_path):
    submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=False)
    before = (tmp_path / "sets" / "demo" / "agents" / "assistant.yaml").read_text()
    broken = {**example(), "sets/demo/agents/assistant.yaml": "model: local/m\ninstructions: x\n"}
    code, said = submit(tar_of(broken), tmp_path, POLICIES, do_apply=True, remove=False)
    assert code == 1 and "leave out model" in said[0]
    assert (tmp_path / "sets" / "demo" / "agents" / "assistant.yaml").read_text() == before
    for stray in ({**example(), "providers.yaml": "x"}, {**example(), "sets/demo/notes.txt": "x"}, {**example(), "sets/../x.yaml": "x"}):
        assert submit(tar_of(stray), tmp_path, POLICIES, do_apply=True, remove=False)[0] == 1
    link = tarfile.TarInfo("sets/demo/agents/linked.yaml")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    assert submit(tar_of(example(), link), tmp_path, POLICIES, do_apply=True, remove=False)[0] == 1


def test_nothing_is_removed_unless_the_submission_says_so(tmp_path):
    two = {**example(), "sets/demo/agents/second.yaml": "instructions: x\ntools: [demo]\nrecord_to: demo.record\n"}
    submit(tar_of(two), tmp_path, POLICIES, do_apply=True, remove=False)
    code, said = submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=False)
    assert code == 2 and "- sets/demo/agents/second.yaml" in said
    assert (tmp_path / "sets" / "demo" / "agents" / "second.yaml").exists()
    code, said = submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=True)
    assert code == 0 and not (tmp_path / "sets" / "demo" / "agents" / "second.yaml").exists()


def test_an_old_providers_file_goes_without_asking(tmp_path):
    submit(tar_of(example()), tmp_path, POLICIES, do_apply=True, remove=False)
    (tmp_path / "providers.yaml").write_text("providers: {}\n")
    changed = {**example(), "sets/demo/set.yaml": example()["sets/demo/set.yaml"] + "\n"}
    code, said = submit(tar_of(changed), tmp_path, POLICIES, do_apply=True, remove=False)
    assert code == 0 and "- providers.yaml (not part of a submission)" in said
    assert not (tmp_path / "providers.yaml").exists()
