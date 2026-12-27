"""Manifests as the config's files."""
from harness import manifests


def test_long_values_are_written_unfolded():
    from harness.manager import unfolded
    long = "A description long enough that YAML would fold it at eighty characters, which the panel showed broken."
    files = manifests.to_files([{"kind": "Set", "metadata": {"name": "shop"}, "spec": {"description": long}}])
    assert files["set.yaml"].decode() == f"description: {long}\n"
    folded = "description: A description long enough that YAML would fold it at eighty\n  characters.\n"
    assert unfolded(folded) == "description: A description long enough that YAML would fold it at eighty characters.\n"
    assert unfolded("# kept\n" + folded) == "# kept\n" + folded
