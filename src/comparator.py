"""
Task-2: Comparator

Function 1  load_kde_yamls()         - load and validate the two Task-1 YAML files
Function 2  compare_element_names()  - TEXT file of element names present in only one file
Function 3  compare_requirements()   - TEXT file of NAME,REQU tuples that differ

Output files are what C's Task-3 executor reads.
"""

import os

import yaml

NO_NAME_DIFF = "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
NO_REQ_DIFF = "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"


def _norm(s):
    return " ".join(str(s).split()).lower()


def _to_map(data):
    """Contract YAML -> {normalized name: (display name, {normalized req: display req})}."""
    out = {}
    for elem in (data or {}).values():
        if not isinstance(elem, dict) or "name" not in elem:
            continue
        name = str(elem["name"]).strip()
        entry = out.setdefault(_norm(name), (name, {}))
        for r in elem.get("requirements") or []:
            entry[1].setdefault(_norm(r), str(r).strip())
    return out


# --------------------------------------------------------------------------
# Function 1
# --------------------------------------------------------------------------
def load_kde_yamls(path1, path2):
    """Load both YAML files. Raises FileNotFoundError / ValueError on bad input."""
    loaded = []
    for p in (path1, path2):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"YAML file not found: {p}")
        if not p.lower().endswith((".yaml", ".yml")):
            raise ValueError(f"Not a YAML file: {p}")
        with open(p) as f:
            data = yaml.safe_load(f)
        if data is not None and not isinstance(data, dict):
            raise ValueError(f"Unexpected YAML structure in {p}")
        loaded.append(data or {})
    return loaded[0], loaded[1]


# --------------------------------------------------------------------------
# Function 2
# --------------------------------------------------------------------------
def compare_element_names(data1, data2, out_path="element_name_differences.txt"):
    """Write element names found in one file but not the other. Returns the list."""
    m1, m2 = _to_map(data1), _to_map(data2)
    diff_keys = sorted(set(m1) ^ set(m2))
    names = [(m1.get(k) or m2.get(k))[0] for k in diff_keys]

    with open(out_path, "w") as f:
        f.write("\n".join(names) + "\n" if names else NO_NAME_DIFF + "\n")
    return names


# --------------------------------------------------------------------------
# Function 3
# --------------------------------------------------------------------------
def compare_requirements(data1, data2, out_path="element_requirement_differences.txt"):
    """Write NAME,REQU tuples that differ, one per line. Returns the list of tuples.

    Covers both cases:
      - element present in only one file -> all its requirements are listed
      - element in both files            -> requirements present in only one are listed
    """
    m1, m2 = _to_map(data1), _to_map(data2)
    tuples = []
    for key in sorted(set(m1) | set(m2)):
        name = (m1.get(key) or m2.get(key))[0]
        r1 = m1.get(key, (name, {}))[1]
        r2 = m2.get(key, (name, {}))[1]
        for rk in sorted(set(r1) ^ set(r2)):
            tuples.append((name, r1.get(rk) or r2.get(rk)))

    with open(out_path, "w") as f:
        if tuples:
            f.write("\n".join(f"{n},{r}" for n, r in tuples) + "\n")
        else:
            f.write(NO_REQ_DIFF + "\n")
    return tuples
