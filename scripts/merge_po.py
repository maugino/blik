#!/usr/bin/env python3
"""Three-way merge for Django gettext PO catalogues."""

import copy
import sys
import polib


def key(entry):
    return (entry.msgctxt, entry.msgid, entry.msgid_plural)


def value(entry):
    return (
        entry.msgstr,
        tuple(sorted(entry.msgstr_plural.items())),
        tuple(sorted(entry.flags)),
    )


def entries(po):
    return {key(e): e for e in po if not e.obsolete}


def main():
    if len(sys.argv) != 4:
        print("Usage: merge_po.py BASE OURS THEIRS", file=sys.stderr)
        return 2

    base_path, ours_path, theirs_path = sys.argv[1:]

    base = polib.pofile(base_path, check_for_duplicates=True)
    ours = polib.pofile(ours_path, check_for_duplicates=True)
    theirs = polib.pofile(theirs_path, check_for_duplicates=True)

    b = entries(base)
    a = entries(ours)
    c = entries(theirs)

    merged = copy.deepcopy(theirs)
    result = entries(merged)

    conflicts = []

    for k in set(b) | set(a) | set(c):
        old = value(b[k]) if k in b else None
        left = value(a[k]) if k in a else None
        right = value(c[k]) if k in c else None

        if left == right:
            chosen = a.get(k)
        elif left == old:
            chosen = c.get(k)
        elif right == old:
            chosen = a.get(k)
        else:
            conflicts.append(k)
            continue

        if chosen is None:
            if k in result:
                merged.remove(result[k])
                del result[k]
        elif k in result:
            result[k].msgstr = chosen.msgstr
            result[k].msgstr_plural = dict(chosen.msgstr_plural)
            result[k].flags = list(chosen.flags)
        else:
            merged.append(copy.deepcopy(chosen))

    if conflicts:
        print("PO merge requires manual resolution:", file=sys.stderr)
        for k in sorted(conflicts, key=str):
            print(f"  {k[1]}", file=sys.stderr)
        return 1

    # Preserve our catalogue metadata when upstream did not change it.
    if ours.metadata != base.metadata and theirs.metadata == base.metadata:
        merged.metadata = copy.deepcopy(ours.metadata)

    merged.save(ours_path)
    polib.pofile(ours_path, check_for_duplicates=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
