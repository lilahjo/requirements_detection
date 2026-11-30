"""Tests for Task-2 comparator functions."""

import pytest
import yaml

import comparator as cmp

V1 = {
    "element1": {"name": "user privileges",
                 "requirements": ["Ensure a user for the container has been created"]},
    "element2": {"name": "logging", "requirements": ["Ensure auditing is configured"]},
}
V2 = {
    "element1": {"name": "user privileges",
                 "requirements": ["Ensure a user for the container has been created",
                                  "Ensure containers run as non-root"]},
    "element2": {"name": "networking", "requirements": ["Restrict inter-container traffic"]},
}


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_text(yaml.safe_dump(data))
    return str(p)


def test_load_kde_yamls(tmp_path):
    a = _write(tmp_path, "a.yaml", V1)
    b = _write(tmp_path, "b.yaml", V2)
    d1, d2 = cmp.load_kde_yamls(a, b)
    assert d1 == V1 and d2 == V2
    with pytest.raises(FileNotFoundError):
        cmp.load_kde_yamls(a, str(tmp_path / "missing.yaml"))


def test_compare_element_names(tmp_path):
    out = tmp_path / "names.txt"
    assert cmp.compare_element_names(V1, V2, str(out)) == ["logging", "networking"]
    assert out.read_text().splitlines() == ["logging", "networking"]

    cmp.compare_element_names(V1, V1, str(out))
    assert out.read_text().strip() == cmp.NO_NAME_DIFF


def test_compare_requirements(tmp_path):
    out = tmp_path / "reqs.txt"
    tuples = cmp.compare_requirements(V1, V2, str(out))
    assert ("user privileges", "Ensure containers run as non-root") in tuples
    assert ("logging", "Ensure auditing is configured") in tuples
    assert ("networking", "Restrict inter-container traffic") in tuples
    assert "user privileges,Ensure containers run as non-root" in out.read_text()

    cmp.compare_requirements(V2, V2, str(out))
    assert out.read_text().strip() == cmp.NO_REQ_DIFF
