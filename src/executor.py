"""Task 3: Executor.

Input: Output text files from the Comparator (Task 2)
Expected output: A CSV file with the headers FilePath, DefaultSeverity, RULEID, COUNT

Pipeline position
-----------------
Task 1 (Extractor)  -> two YAML files of key data elements (KDEs)
Task 2 (Comparator) -> two TEXT files describing differences between the YAMLs
Task 3 (this file)  -> turns those differences into Hadolint rules, runs
                       Hadolint on dockerfiles.zip, and writes a CSV report

The four graded functions, in the order the pipeline calls them:
    1. read_diff_files   - load the two TEXT files produced by Task 2
    2. determine_rules   - decide "any differences?" and map them to Hadolint rules
    3. run_hadolint      - run Hadolint (all rules, or only the mapped rules)
    4. write_csv         - summarise findings as FilePath,DefaultSeverity,RULEID,COUNT
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pandas as pd

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

# Exact sentences the Task 2 Comparator writes when nothing differs.
NO_DIFF_NAMES = "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
NO_DIFF_REQS = "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"

# Exact sentence this task writes (and later reads back) when nothing differs.
NO_DIFF_FOUND = "NO DIFFERENCES FOUND"

# Keyword -> Hadolint rule IDs. A keyword is matched against the words of a
# Task 2 line, e.g. the line
#     user privileges,Ensure a user for the container has been created
# contains the word "user", so it maps to DL3002 (last USER should not be root).
# This is a starting point; check each ID against the Hadolint rule list
# (github.com/hadolint/hadolint, "Rules" section) and extend it using the
# real differences your Comparator produces.
RULE_KEYWORDS = {
    "user":       ["DL3002"],                    # last USER should not be root
    "root":       ["DL3002"],
    "sudo":       ["DL3004"],                    # do not use sudo
    "latest":     ["DL3007"],                    # using latest is prone to errors
    "tag":        ["DL3006"],                    # always tag the image version
    "tags":       ["DL3006"],
    "apt-get":    ["DL3008", "DL3009", "DL3015"],  # pin versions / clean lists / no recommends
    "update":     ["DL3009"],                    # weak match: apt lists left behind
    "upgrade":    ["DL3005"],                    # do not use apt-get upgrade
    "add":        ["DL3020"],                    # use COPY instead of ADD
    "workdir":    ["DL3000", "DL3003"],          # absolute WORKDIR / use WORKDIR
    "cmd":        ["DL3025"],                    # JSON notation for CMD/ENTRYPOINT
    "entrypoint": ["DL3025"],
    "port":       ["DL3011"],                    # valid UNIX port range
    "ports":      ["DL3011"],
    "pip":        ["DL3013"],                    # pin versions in pip install
    "maintainer": ["DL4000"],                    # MAINTAINER is deprecated
}

# Used only when differences exist but no keyword matched, so the rules file
# is never empty. Change or remove this if your group prefers another behaviour.
DEFAULT_RULES = ["DL3002", "DL3006", "DL3007", "DL3008", "DL3020"]

# A rule ID looks like DL3002 (Hadolint) or SC2086 (ShellCheck, run inside Hadolint).
RULE_ID_PATTERN = re.compile(r"^(DL|SC)\d{4}$")

# The Dockerfile dataset is NOT stored in the repo, so the program has to find
# it at run time. This is the file name it looks for (see _locate_dockerfiles).
DATASET_NAME = "dockerfiles.zip"

# Column layouts. The DataFrame keeps extra detail (line, message); the CSV
# keeps only the four headers the assignment requires.
DF_COLUMNS = ["FilePath", "DefaultSeverity", "RULEID", "Line", "Message"]
CSV_HEADERS = ["FilePath", "DefaultSeverity", "RULEID", "COUNT"]


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _read_clean_lines(path):
    """Return the non-empty, whitespace-stripped lines of a text file."""
    with open(path, "r", encoding="utf-8") as handle:
        return [line.strip() for line in handle if line.strip()]


def _has_differences(lines, no_diff_sentence):
    """True if the file holds anything other than its 'no differences' sentence."""
    # An empty file (no lines) is treated as "no differences".
    return any(line.upper() != no_diff_sentence for line in lines)


def _map_lines_to_rules(lines):
    """Map Task 2 lines to a sorted list of unique Hadolint rule IDs."""
    rules = set()
    for line in lines:
        # Skip the two 'no differences' sentences if they appear mixed in.
        if line.upper() in (NO_DIFF_NAMES, NO_DIFF_REQS):
            continue
        # Lowercase words; the pattern keeps hyphens so "apt-get" stays one word.
        words = set(re.findall(r"[a-z0-9\-]+", line.lower()))
        for keyword, rule_ids in RULE_KEYWORDS.items():
            if keyword in words:
                rules.update(rule_ids)
    return sorted(rules)


def _ensure_parent_folder(path):
    """Create the folder an output file will live in (e.g. outputs/)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)


def _read_rule_filter(rules_path):
    """Read the Task 3 rules TEXT file.

    Returns None when every Hadolint rule should be kept, otherwise a set of
    rule IDs to keep.
    """
    lines = _read_clean_lines(rules_path)
    if not lines or lines[0].upper() == NO_DIFF_FOUND:
        return None
    wanted = {line.upper() for line in lines if RULE_ID_PATTERN.match(line.upper())}
    # A file with text but no valid rule IDs would silently hide every finding,
    # so fail loudly instead.
    if not wanted:
        raise ValueError(f"No valid Hadolint rule IDs found in {rules_path}")
    return wanted


def _safe_extract(zip_path, destination):
    """Extract a zip, refusing entries that would land outside destination."""
    destination = Path(destination).resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            target = (destination / member).resolve()
            # "../../x" style names would escape the folder (zip-slip).
            if target != destination and destination not in target.parents:
                raise ValueError(f"Unsafe path in zip: {member}")
        archive.extractall(destination)


def _find_dockerfiles(root):
    """Return Dockerfiles under root, as paths relative to root, sorted."""
    found = []
    for path in Path(root).rglob("*"):
        if not path.is_file() or "__MACOSX" in path.parts:
            continue
        name = path.name.lower()
        if name.startswith("dockerfile") or name.endswith(".dockerfile"):
            found.append(path.relative_to(root).as_posix())
    return sorted(found)


def _hadolint_command(root, relative_path):
    """Build the command that lints one file.

    Prefers a real `hadolint` on PATH (GitHub runners, TA machines); falls back
    to the hadolint/hadolint Docker image (Windows laptops).
    """
    if shutil.which("hadolint"):
        return ["hadolint", "--format", "json", relative_path]
    if shutil.which("docker"):
        # Share the folder with the container so Hadolint reports the same
        # relative path we passed in.
        return ["docker", "run", "--rm", "-v", f"{root}:/work", "-w", "/work",
                "hadolint/hadolint", "hadolint", "--format", "json", relative_path]
    raise RuntimeError("Neither 'hadolint' nor 'docker' was found on PATH. "
                       "Install Hadolint, or start Docker Desktop.")


def _locate_dockerfiles(explicit_path=None):
    """Find the Dockerfile dataset (a .zip or a folder) and return its path.

    The dataset is not in the repo, so when no path is given the search
    covers the places a user or the TA is most likely to have put it:
        1. dockerfiles.zip in the folder the program is run from
        2. data/dockerfiles.zip in that folder
        3. dockerfiles.zip next to the PyInstaller binary (or next to this file)
    A path given explicitly is never second-guessed: if it is missing, fail.
    """
    if explicit_path:
        if not os.path.exists(explicit_path):
            raise FileNotFoundError(
                f"Dockerfile dataset not found at '{explicit_path}'. "
                "Check the path passed to --dockerfiles.")
        return str(explicit_path)

    # sys.frozen is set inside a PyInstaller binary, where __file__ points at a
    # temporary unpack folder, so the binary's own folder is the useful one.
    if getattr(sys, "frozen", False):
        program_folder = Path(sys.executable).resolve().parent
    else:
        program_folder = Path(__file__).resolve().parent

    candidates = [
        Path.cwd() / DATASET_NAME,
        Path.cwd() / "data" / DATASET_NAME,
        program_folder / DATASET_NAME,
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    searched = "\n  ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"Dockerfile dataset ({DATASET_NAME}) not found. Pass its location "
        f"with --dockerfiles, or place it in one of:\n  {searched}")


# --------------------------------------------------------------------------
# Function 1: read the two TEXT files from Task 2
# --------------------------------------------------------------------------

def read_diff_files(names_path, reqs_path):
    """Load the Task 2 element-name file and element-requirement file.

    Returns (names_lines, reqs_lines): two lists of stripped, non-empty lines.
    Raises FileNotFoundError if either file is missing.
    """
    names_lines = _read_clean_lines(names_path)
    reqs_lines = _read_clean_lines(reqs_path)
    return names_lines, reqs_lines


# --------------------------------------------------------------------------
# Function 2: decide whether anything differs and map it to Hadolint rules
# --------------------------------------------------------------------------

def determine_rules(names_lines, reqs_lines, out_path):
    """Write the rules TEXT file and return its path.

    The file holds one of two things:
        * the single line NO DIFFERENCES FOUND, or
        * one Hadolint rule ID per line (e.g. DL3002).
    """
    differences = (_has_differences(names_lines, NO_DIFF_NAMES)
                   or _has_differences(reqs_lines, NO_DIFF_REQS))

    if not differences:
        output_lines = [NO_DIFF_FOUND]
    else:
        # Map both files together: a changed name and a changed requirement
        # can point at the same rule, and the set removes duplicates.
        output_lines = _map_lines_to_rules(names_lines + reqs_lines)
        if not output_lines:
            output_lines = list(DEFAULT_RULES)

    _ensure_parent_folder(out_path)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(output_lines) + "\n")
    return out_path


# --------------------------------------------------------------------------
# Function 3: run Hadolint and return a pandas DataFrame
# --------------------------------------------------------------------------

def run_hadolint(dockerfiles_path, rules_path):
    """Run Hadolint over every Dockerfile in a .zip (or folder).

    If the rules file says NO DIFFERENCES FOUND, every finding is kept;
    otherwise only findings whose rule ID appears in the file are kept.
    Returns a DataFrame with columns FilePath, DefaultSeverity, RULEID,
    Line, Message.
    """
    # A wrong path would otherwise look like an empty folder and silently
    # produce a header-only CSV, which reads as a clean scan.
    if not os.path.exists(dockerfiles_path):
        raise FileNotFoundError(f"Dockerfile dataset not found: {dockerfiles_path}")

    wanted_rules = _read_rule_filter(rules_path)
    rows = []

    # The temporary folder holds the unzipped files and is deleted afterwards.
    with tempfile.TemporaryDirectory() as temp_dir:
        if zipfile.is_zipfile(dockerfiles_path):
            _safe_extract(dockerfiles_path, temp_dir)
            root = Path(temp_dir).resolve()
        else:
            root = Path(dockerfiles_path).resolve()

        for relative_path in _find_dockerfiles(root):
            command = _hadolint_command(root, relative_path)
            result = subprocess.run(command, cwd=str(root),
                                    capture_output=True, text=True)

            # Hadolint exits 1 when it has findings, so that is not a failure.
            # No JSON plus a bad exit code (Docker not running, bad flag)
            # is a real failure.
            if not result.stdout.strip():
                if result.returncode not in (0, 1):
                    raise RuntimeError(
                        f"Hadolint failed on {relative_path} "
                        f"(exit {result.returncode}): {result.stderr.strip()}")
                continue

            for finding in json.loads(result.stdout):
                rule_id = finding.get("code", "")
                if wanted_rules is not None and rule_id not in wanted_rules:
                    continue
                rows.append({
                    "FilePath": relative_path,
                    "DefaultSeverity": finding.get("level", ""),
                    "RULEID": rule_id,
                    "Line": finding.get("line"),
                    "Message": finding.get("message", ""),
                })

    return pd.DataFrame(rows, columns=DF_COLUMNS)


# --------------------------------------------------------------------------
# Function 4: write the CSV report
# --------------------------------------------------------------------------

def write_csv(df, out_path):
    """Write FilePath,DefaultSeverity,RULEID,COUNT to out_path; return the path."""
    if df.empty:
        # Header-only CSV, so a clean scan still produces a valid file.
        summary = pd.DataFrame(columns=CSV_HEADERS)
    else:
        # One row per (file, severity, rule), with COUNT = how many times it fired.
        summary = (df.groupby(["FilePath", "DefaultSeverity", "RULEID"])
                     .size()
                     .reset_index(name="COUNT"))

    _ensure_parent_folder(out_path)
    summary.to_csv(out_path, index=False)
    return out_path


# --------------------------------------------------------------------------
# Glue for main.py / the PyInstaller binary (not one of the four graded functions)
# --------------------------------------------------------------------------

def run_executor(names_path, reqs_path, dockerfiles=None,
                 rules_out="outputs/task3-rules.txt",
                 csv_out="outputs/task3-results.csv"):
    """Run Task 3 end to end and return the CSV path.

    `dockerfiles` is optional: leave it as None to let _locate_dockerfiles
    search the usual places, or pass the location of the zip (or folder).
    """
    # Locate the dataset first so a missing file fails immediately and clearly,
    # before any output files are written.
    dataset = _locate_dockerfiles(dockerfiles)
    names_lines, reqs_lines = read_diff_files(names_path, reqs_path)
    rules_path = determine_rules(names_lines, reqs_lines, rules_out)
    df = run_hadolint(dataset, rules_path)
    return write_csv(df, csv_out)
