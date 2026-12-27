"""The compatibility package's shared cases (packages/harness-compat-test-utils/cases), run against
the harness's own checks: the package must agree with them, so a rule changed here and not there
(or there and not here) fails one side's tests until the other matches."""

import json
import tempfile
from pathlib import Path

import pytest
import yaml

from harness import config, manifests
from harness.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "packages" / "harness-compat-test-utils"
POLICIES = ROOT / "policies"
CASES = yaml.safe_load((PACKAGE / "cases" / "manifests.yaml").read_text())["cases"]


def accepted(text: str) -> None:
    """Checked as the config API checks a set's apply (harness/api.py), or raises."""
    try:
        documents = [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError as error:
        raise ConfigError(str(error)) from None
    named = [d.get("metadata", {}) for d in documents if isinstance(d, dict) and isinstance(d.get("metadata"), dict)]
    set_name = next((m.get("set") or m.get("name") for m in named), "shop")
    files = manifests.to_files(manifests.parse(text, set_name))
    with tempfile.TemporaryDirectory() as folder:
        for path, data in files.items():
            target = Path(folder) / "sets" / set_name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        config.load(Path(folder), POLICIES)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_harness_agrees_with_the_shared_case(case):
    if case["valid"]:
        accepted(case["manifests"])
    else:
        with pytest.raises(ConfigError):
            accepted(case["manifests"])


def test_the_package_knows_the_harnesss_policies():
    kept = json.loads((PACKAGE / "schemas" / "v1" / "policies.json").read_text())["policies"]
    assert kept == [{"id": p.id, "base": p.base} for p in config.load_policies(POLICIES).values()]


def test_the_schemas_list_the_settings_the_harness_takes():
    for kind, file in (("Set", "set"), ("Policy", "policy"), ("ToolServer", "toolserver"), ("Agent", "agent")):
        schema = json.loads((PACKAGE / "schemas" / "v1" / f"{file}.schema.json").read_text())
        assert set(schema["properties"]) == manifests.SPEC_KEYS[kind], kind
