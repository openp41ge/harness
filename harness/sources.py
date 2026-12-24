"""Sets kept in a business's own repo, pulled in at a pinned commit.

A business's agents, tool servers and their images belong with that business, not the deployment
(the user's view, 2026-12-24), so a deployment can take sets from other repos: its sources file
(HARNESS_SOURCES in its settings) has one line for each,

    <repo> <commit> <folder> <set> [<set> ...]

where repo is anything git can fetch (a path or a URL), commit is a full commit id (so nothing a
business merges reaches the host until the deployment moves it on), folder is where in that repo its
harness folder is, and the sets are the ones it provides, all of them and no others. A harness
folder holds

    sets/<set>/                the set, as submission takes it (set.yaml, tools/, agents/)
    images/<name>.image        an image to build on the host, one per tool server image:
        IMAGE=<set>-<name>:<tag>     its name, which starts with one of the source's sets
        PATHS=<path> [<path> ...]    what of the repo it's built from, from the repo's root
        DOCKERFILE=<path>            from the repo's root
        TEST=<command>               optional: run in the image with no network; must pass

Run on the deploying computer, with nothing but Python and git:

    python3 -I harness/sources.py config <sources file> <own config folder or -> <out folder>
    python3 -I harness/sources.py build <sources file> <ssh host> <harness home>

config writes out/sets/: the deployment's own sets and every source's, refusing two of a name.
build builds each source's images on the host from its committed files, and runs their tests.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
IMAGE_KEYS = {"IMAGE", "PATHS", "DOCKERFILE", "TEST"}


class SourceError(Exception):
    pass


@dataclass
class Source:
    repo: str
    commit: str
    folder: str
    sets: list[str]
    line: int = 0


@dataclass
class Image:
    source: Source
    file: str
    name: str
    paths: list[str]
    dockerfile: str
    test: str = ""


def _relative(path: str, what: str) -> str:
    """A path inside a repo: no leading slash, no '..', nothing hidden."""
    parts = path.strip("/").split("/") if path else []
    if not path or path.startswith("/") or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise SourceError(f"{what}: {path!r} must be a path inside the repo.")
    return "/".join(parts)


def parse_sources(text: str) -> list[Source]:
    sources, seen = [], set()
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        words = line.split()
        if len(words) < 4:
            raise SourceError(f"Sources, line {number}: give <repo> <commit> <folder> and the sets it provides.")
        repo, commit, folder, *sets = words
        if not COMMIT.match(commit):
            raise SourceError(f"Sources, line {number}: {commit!r} must be a full commit id, so what runs is pinned.")
        folder = _relative(folder, f"Sources, line {number}")
        for name in sets:
            if not NAME.match(name):
                raise SourceError(f"Sources, line {number}: {name!r} isn't a set name.")
            if name in seen:
                raise SourceError(f"Sources, line {number}: set {name} is named by two sources.")
            seen.add(name)
        sources.append(Source(repo, commit, folder, sets, number))
    return sources


def parse_image(source: Source, file: str, text: str) -> Image:
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in IMAGE_KEYS:
            raise SourceError(f"{file}, line {number}: expected one of {', '.join(sorted(IMAGE_KEYS))}=<value>.")
        if key in values:
            raise SourceError(f"{file}, line {number}: {key} is given twice.")
        values[key] = value.strip()
    for key in ("IMAGE", "PATHS", "DOCKERFILE"):
        if not values.get(key):
            raise SourceError(f"{file}: {key} is missing.")
    name = values["IMAGE"]
    if not re.match(r"^[a-z0-9][a-z0-9._-]*(:[\w.-]+)?$", name) or not any(
        name.split(":")[0].startswith(f"{s}-") for s in source.sets
    ):
        raise SourceError(f"{file}: image {name!r} must be named <set>-<name>, for one of {', '.join(source.sets)}.")
    paths = [_relative(p, f"{file}: PATHS") for p in values["PATHS"].split()]
    dockerfile = _relative(values["DOCKERFILE"], f"{file}: DOCKERFILE")
    return Image(source, file, name, paths, dockerfile, values.get("TEST", ""))


def _git(*args: str, cwd: Path | None = None, binary: bool = False):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=not binary)
    if result.returncode:
        err = result.stderr if not binary else result.stderr.decode(errors="replace")
        raise SourceError(f"git {' '.join(args[:2])}: {err.strip()}")
    return result.stdout


def _cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return Path(base) / "openp41ge-harness" / "sources"


def fetch(source: Source, cache: Path | None = None) -> Path:
    """A bare copy of the source's repo holding its commit, kept between deploys."""
    cache = cache or _cache()
    repo = source.repo if "://" in source.repo or ":" in source.repo.split("/")[0] else os.path.abspath(os.path.expanduser(source.repo))
    path = cache / (hashlib.sha256(repo.encode()).hexdigest()[:16] + ".git")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _git("init", "-q", "--bare", str(path))
    has = subprocess.run(["git", "cat-file", "-e", f"{source.commit}^{{commit}}"], cwd=path, capture_output=True)
    if has.returncode:
        _git("fetch", "-q", "--no-tags", repo, "+refs/heads/*:refs/source/heads/*", "+refs/tags/*:refs/source/tags/*", cwd=path)
        has = subprocess.run(["git", "cat-file", "-e", f"{source.commit}^{{commit}}"], cwd=path, capture_output=True)
        if has.returncode:
            raise SourceError(f"Sources, line {source.line}: commit {source.commit[:12]} isn't on any branch or tag of {source.repo}.")
    return path


def archive(repo: Path, commit: str, paths: list[str]) -> bytes:
    return _git("archive", "--format=tar", commit, "--", *paths, cwd=repo, binary=True)


def _extract(data: bytes, into: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(into, filter="data")


def _copy_set(src: Path, dest: Path) -> None:
    def ignore(_dir, names):
        return [n for n in names if n.startswith(".")]

    shutil.copytree(src, dest, ignore=ignore, symlinks=True)


def assemble(sources: list[Source], own: Path | None, out: Path, cache: Path | None = None) -> list[str]:
    """Writes out/sets/ from the deployment's own sets and each source's. Returns what it took."""
    taken: dict[str, str] = {}
    (out / "sets").mkdir(parents=True, exist_ok=False)
    if own is not None and (own / "sets").is_dir():
        for folder in sorted((own / "sets").iterdir()):
            if folder.is_dir() and not folder.name.startswith("."):
                _copy_set(folder, out / "sets" / folder.name)
                taken[folder.name] = "the deployment's own config"
    report = []
    for source in sources:
        repo = fetch(source, cache)
        with tempfile.TemporaryDirectory() as tmp:
            _extract(archive(repo, source.commit, [f"{source.folder}/sets"]), Path(tmp))
            sets = Path(tmp) / source.folder / "sets"
            found = sorted(f.name for f in sets.iterdir() if f.is_dir() and not f.name.startswith(".")) if sets.is_dir() else []
            for name in found:
                if name not in source.sets:
                    raise SourceError(f"Sources, line {source.line}: {source.repo} has set {name}, which its line doesn't name.")
                if name in taken:
                    raise SourceError(f"Sources, line {source.line}: set {name} is in {taken[name]} too.")
                _copy_set(sets / name, out / "sets" / name)
                taken[name] = source.repo
            for name in source.sets:
                if name not in found:
                    raise SourceError(f"Sources, line {source.line}: {source.repo} at {source.commit[:12]} has no set {name} in {source.folder}/sets.")
        report.append(f"{', '.join(source.sets)} from {source.repo} at {source.commit[:12]}")
    return report


def images(sources: list[Source], cache: Path | None = None) -> list[tuple[Path, Image]]:
    found, names = [], {}
    for source in sources:
        repo = fetch(source, cache)
        listing = _git("ls-tree", "--name-only", source.commit, f"{source.folder}/images/", cwd=repo)
        for file in sorted(listing.split()):
            if not file.endswith(".image"):
                continue
            text = _git("show", f"{source.commit}:{file}", cwd=repo)
            image = parse_image(source, file, text)
            if image.name in names:
                raise SourceError(f"{file}: image {image.name} is also built by {names[image.name]}.")
            names[image.name] = file
            found.append((repo, image))
    return found


def remote_build(image: Image, home: str) -> str:
    """The script the host runs to build one image from the archive it's sent."""
    dir_ = f"{home}/toolservers/{image.name.split(':')[0]}"
    lines = [
        "set -eu",
        f"rm -rf {shlex.quote(dir_)} && mkdir -p {shlex.quote(dir_)}",
        f"tar -x -C {shlex.quote(dir_)}",
        f"cd {shlex.quote(dir_)}",
        f"docker build -q -f {shlex.quote(image.dockerfile)} -t {shlex.quote(image.name)} . >/dev/null",
    ]
    if image.test:
        lines.append(f"docker run --rm --network none {shlex.quote(image.name)} sh -c {shlex.quote(image.test)}")
    return "\n".join(lines)


def build(sources: list[Source], host: str, home: str, cache: Path | None = None) -> None:
    for repo, image in images(sources, cache):
        data = archive(repo, image.source.commit, image.paths)
        result = subprocess.run(["ssh", host, remote_build(image, home)], input=data, capture_output=True)
        if result.returncode:
            sys.stderr.write(result.stdout.decode(errors="replace") + result.stderr.decode(errors="replace"))
            raise SourceError(f"{image.file}: building {image.name} failed{' or its tests did' if image.test else ''}.")
        tested = ", its tests pass" if image.test else ""
        print(f"Built {image.name} from {image.source.repo} at {image.source.commit[:12]}{tested}.")


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 4 and argv[0] == "config":
            sources = parse_sources(Path(argv[1]).read_text())
            own = None if argv[2] == "-" else Path(argv[2])
            for line in assemble(sources, own, Path(argv[3])):
                print(f"Sets {line}.", file=sys.stderr)
            return 0
        if len(argv) == 4 and argv[0] == "build":
            build(parse_sources(Path(argv[1]).read_text()), argv[2], argv[3])
            return 0
    except (SourceError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(__doc__.split("Run on")[1].strip(), file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
