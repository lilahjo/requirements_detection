"""Tests for Task-1 functions 5-6. Uses a fake model, so no Gemma download is needed in CI."""

import yaml

import extractor as ex


def fake_generate(prompt):
    return "user privileges :: Ensure a user for the container has been created\n" \
           "user privileges :: Ensure containers run as non-root\n" \
           "logging :: Ensure auditing is configured"


def test_run_extraction_writes_yaml(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "extract_pdf_text", lambda p: "some CIS benchmark text")
    yaml_path, kdes, records = ex.run_extraction(
        "docker-cis-v1.pdf", lambda t: f"PROMPT: {t}", "zero-shot", fake_generate, str(tmp_path)
    )

    assert yaml_path.endswith("docker-cis-v1-kdes.yaml")
    data = yaml.safe_load(open(yaml_path))
    names = {e["name"]: e["requirements"] for e in data.values()}
    assert names["user privileges"] == [
        "Ensure a user for the container has been created",
        "Ensure containers run as non-root",
    ]
    assert "logging" in names
    assert len(records) == 1 and records[0]["prompt_type"] == "zero-shot"


def test_write_llm_log(tmp_path):
    records = [{"llm": ex.LLM_NAME, "prompt": "P1", "prompt_type": "few-shot", "output": "O1"}]
    path = ex.write_llm_log(records, str(tmp_path / "log.txt"))
    text = open(path).read()
    for heading in ("*LLM Name*", "*Prompt Used*", "*Prompt Type*", "*LLM Output*"):
        assert heading in text
    assert "few-shot" in text and "O1" in text


def test_parse_cot_output_uses_final_yaml():
    raw = ("Step 1: the document talks about users.\nStep 2: grouping...\n"
           "FINAL YAML:\nelement1:\n  name: \"container user\"\n"
           "  requirements:\n    - \"Ensure a user for the container has been created\"\n")
    assert ex.parse_llm_output(raw) == {
        "container user": ["Ensure a user for the container has been created"]
    }
