"""Run the whole pipeline: python main.py <doc1.pdf> <doc2.pdf> [options]"""
from executor import run_executor, _locate_dockerfiles
import argparse
import os

from prompts import validate_inputs, build_zero_shot, build_few_shot, build_cot
from extractor import load_generator, run_extraction, write_llm_log
from comparator import load_kde_yamls, compare_element_names, compare_requirements
from executor import run_executor

BUILDERS = {
    "zero-shot": build_zero_shot,
    "few-shot": build_few_shot,
    "chain-of-thought": build_cot,
}


def main(argv=None):
    p = argparse.ArgumentParser(description="CIS requirements change detector")
    p.add_argument("pdf1")
    p.add_argument("pdf2")
    p.add_argument("--dockerfiles", default=None)
    p.add_argument("--out", default="outputs")
    p.add_argument("--compare-with", choices=list(BUILDERS), default="few-shot",
                   help="prompt type whose YAMLs feed the comparator")
    
    args = p.parse_args(argv)
    dockerfiles = _locate_dockerfiles(args.dockerfiles)   # fail now, before the slow Gemma step

    doc1, doc2 = validate_inputs(args.pdf1, args.pdf2)
    os.makedirs(args.out, exist_ok=True)
    generate = load_generator()

    cache, records = {}, []          # cache: (path, type) -> (yaml_path, records)
    yamls = {}                       # (doc index, type) -> yaml path
    for idx, doc in enumerate((doc1, doc2)):
        for ptype, builder in BUILDERS.items():
            key = (doc["path"], ptype)
            if key not in cache:     # identical inputs are extracted only once
                out_dir = os.path.join(args.out, ptype)
                y, _, recs = run_extraction(doc["path"], builder, ptype,
                                            generate, out_dir)
                cache[key] = (y, recs)
                records.extend(recs)
            yamls[(idx, ptype)] = cache[key][0]

    write_llm_log(records, os.path.join(args.out, "llm_outputs.txt"))

    t = args.compare_with
    d1, d2 = load_kde_yamls(yamls[(0, t)], yamls[(1, t)])
    names_txt = os.path.join(args.out, "element_name_differences.txt")
    reqs_txt = os.path.join(args.out, "element_requirement_differences.txt")
    compare_element_names(d1, d2, names_txt)
    compare_requirements(d1, d2, reqs_txt)

    csv_path = run_executor(names_txt, reqs_txt, dockerfiles,
                        rules_out=os.path.join(args.out, "task3-rules.txt"),
                        csv_out=os.path.join(args.out, "task3-results.csv"))
    print(f"Done. CSV written to {csv_path}")


if __name__ == "__main__":
    main()
