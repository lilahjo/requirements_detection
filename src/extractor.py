"""
Task-1, functions 5-6

Function 5  run_extraction()  - runs Gemma-3-1B on one CIS PDF with one prompt
                                 type and writes the KDE YAML file.
Function 6  write_llm_log()   - writes the TEXT log of every LLM call
                                 (LLM Name / Prompt Used / Prompt Type / LLM Output).

The model is passed in as a plain callable `generate(prompt) -> str`, so the
tests (and the GitHub Action) can use a fake model without downloading Gemma.
"""

import os
import re

import yaml

LLM_NAME = "google/gemma-3-1b-it"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def load_generator(model_id=LLM_NAME, max_new_tokens=512):
    """Load Gemma-3-1B once and return a callable prompt -> text.

    Uses greedy decoding (do_sample=False) so the same PDF always gives the
    same YAML. That is what makes the v1+v1 and v2+v2 runs report
    'NO DIFFERENCES'.
    """
    from transformers import pipeline  # imported here so tests don't need it

    pipe = pipeline("text-generation", model=model_id, device_map="auto")

    def generate(prompt):
        messages = [{"role": "user", "content": prompt}]
        out = pipe(messages, max_new_tokens=max_new_tokens, do_sample=False)
        return out[0]["generated_text"][-1]["content"]

    return generate


def extract_pdf_text(pdf_path):
    """Return all text from a PDF as one string."""
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def chunk_text(text, max_chars=6000):
    """Split text into chunks on paragraph boundaries (Gemma-1B does better on short input)."""
    chunks, current = [], ""
    for para in text.split("\n"):
        if len(current) + len(para) + 1 > max_chars and current:
            chunks.append(current)
            current = ""
        current += para + "\n"
    if current.strip():
        chunks.append(current)
    return chunks


def _clean(s):
    return re.sub(r"\s+", " ", str(s)).strip().strip("\"'*`").strip()


def parse_llm_output(raw):
    """Turn messy model output into {element_name: [requirements]}.

    Accepts the formats a 1B model tends to produce:
      1. YAML in our contract shape (element1: {name:, requirements: [...]})
      2. YAML of the form  name: [req, req]
      3. Lines like 'name :: requirement', 'name: requirement' or 'name | requirement'
    """
    result = {}

    def add(name, req):
        name, req = _clean(name).lower(), _clean(req)
        if name and req:
            result.setdefault(name, [])
            if req not in result[name]:
                result[name].append(req)

    # Chain-of-thought answers put the YAML after "FINAL YAML:" (see prompts.py)
    if "FINAL YAML:" in raw:
        raw = raw.split("FINAL YAML:")[-1]
    # Strip ```yaml fences if present
    body = re.sub(r"```(?:yaml)?", "", raw)

    data = None
    if "::" not in body:  # '::' means the line format, which YAML would misread
        try:
            data = yaml.safe_load(body)
        except yaml.YAMLError:
            data = None

    if isinstance(data, dict):
        for key, val in data.items():
            if isinstance(val, dict) and "name" in val:
                for r in val.get("requirements") or []:
                    add(val["name"], r)
            elif isinstance(val, list):
                for r in val:
                    add(key, r)
            elif isinstance(val, str):
                add(key, val)
        if result:
            return result

    for line in body.splitlines():
        line = line.strip().lstrip("-*0123456789. ").strip()
        for sep in ("::", "|", ":"):
            if sep in line:
                name, req = line.split(sep, 1)
                add(name, req)
                break
    return result


def kdes_to_yaml_dict(kdes):
    """{name: [reqs]} -> the agreed contract shape {element1: {name, requirements}}."""
    return {
        f"element{i}": {"name": name, "requirements": reqs}
        for i, (name, reqs) in enumerate(sorted(kdes.items()), start=1)
    }


def yaml_name_for(pdf_path, out_dir="."):
    """docker-cis-v1.pdf -> <out_dir>/docker-cis-v1-kdes.yaml"""
    base = os.path.splitext(os.path.basename(pdf_path))[0]
    return os.path.join(out_dir, f"{base}-kdes.yaml")


# --------------------------------------------------------------------------
# Function 5
# --------------------------------------------------------------------------
def run_extraction(pdf_path, prompt_builder, prompt_type, generate, out_dir="."):
    """Run the LLM over one PDF and write its KDE YAML file.

    pdf_path       path to a CIS PDF
    prompt_builder prompts.build_zero_shot / build_few_shot / build_cot
    prompt_type    'zero-shot', 'few-shot' or 'chain-of-thought' (for the log)
    generate       callable prompt -> model output (see load_generator)

    Returns (yaml_path, kdes, log_records).
    """
    text = extract_pdf_text(pdf_path)
    kdes, records = {}, []

    for chunk in chunk_text(text):
        prompt = prompt_builder(chunk)
        output = generate(prompt)
        records.append({
            "llm": LLM_NAME,
            "prompt": prompt,
            "prompt_type": prompt_type,
            "output": output,
        })
        for name, reqs in parse_llm_output(output).items():
            kdes.setdefault(name, [])
            for r in reqs:
                if r not in kdes[name]:
                    kdes[name].append(r)

    os.makedirs(out_dir, exist_ok=True)
    yaml_path = yaml_name_for(pdf_path, out_dir)
    with open(yaml_path, "w") as f:
        yaml.safe_dump(kdes_to_yaml_dict(kdes), f, sort_keys=False, allow_unicode=True)

    return yaml_path, kdes, records


# --------------------------------------------------------------------------
# Function 6
# --------------------------------------------------------------------------
def write_llm_log(records, log_path="llm_outputs.txt"):
    """Write every LLM call to a TEXT file in the required four-heading format."""
    with open(log_path, "w") as f:
        for i, r in enumerate(records, start=1):
            f.write(f"===== Run {i} =====\n")
            f.write(f"*LLM Name*\n{r['llm']}\n\n")
            f.write(f"*Prompt Used*\n{r['prompt']}\n\n")
            f.write(f"*Prompt Type*\n{r['prompt_type']}\n\n")
            f.write(f"*LLM Output*\n{r['output']}\n\n")
    return log_path
