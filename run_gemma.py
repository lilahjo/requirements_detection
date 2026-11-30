"""
Run Gemma-3-1B on two CIS PDFs and save the Task-1 outputs into outputs/:
  - <pdf name>-kdes.yaml for each PDF (from the few-shot prompt)
  - llm_outputs.txt, the log of every LLM call (all three prompt types)

Usage (from the repo folder):
  python run_gemma.py data/docker-cis-v1.pdf data/docker-cis-v2.pdf
"""

import sys
import time

sys.path.insert(0, "src")
import extractor  # noqa: E402
import prompts  # noqa: E402

pdfs = sys.argv[1:3] or ["data/docker-cis-v1.pdf", "data/docker-cis-v2.pdf"]
prompts.validate_inputs(pdfs[0], pdfs[1])  # A's input check

print("Loading Gemma (the first time downloads about 2 GB)...")
model = extractor.load_generator()

calls = {"n": 0}
start = time.time()


def gen(prompt):
    calls["n"] += 1
    print(f"  LLM call {calls['n']}  ({time.time() - start:.0f}s so far)", flush=True)
    return model(prompt)


records = []

# 1) A short sample of zero-shot and chain-of-thought for the log (first chunk only)
first_chunk = extractor.chunk_text(extractor.extract_pdf_text(pdfs[0]))[0]
for builder, ptype in [(prompts.build_zero_shot, "zero-shot"),
                       (prompts.build_cot, "chain-of-thought")]:
    print(f"Sample run: {ptype}")
    prompt = builder(first_chunk)
    records.append({"llm": extractor.LLM_NAME, "prompt": prompt,
                    "prompt_type": ptype, "output": gen(prompt)})

# 2) Full few-shot run on each PDF -> YAML files
for pdf in pdfs:
    print(f"Few-shot extraction: {pdf}")
    path, kdes, recs = extractor.run_extraction(
        pdf, prompts.build_few_shot, "few-shot", gen, "outputs")
    records += recs
    print(f"  wrote {path} with {len(kdes)} elements")

log = extractor.write_llm_log(records, "outputs/llm_outputs.txt")
print(f"Wrote {log}. Done in {(time.time() - start) / 60:.1f} minutes.")
