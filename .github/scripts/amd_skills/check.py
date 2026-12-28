import json
import pathlib
import sys

out = pathlib.Path(sys.argv[1])
bad = []
RAN = "Everyone's share: 70.00"
SPLIT = "Split our trip costs"
for arm in ("1-published", "2-fix-same-volume", "3-fix-empty-volume"):
    rows = json.loads((out / arm / "rows.json").read_text())
    split = [r for r in rows if r["ask"] == SPLIT]
    ran = sum(RAN in (r["result"] or "") for r in split)
    missing = sum("No such file or directory" in (r["result"] or "") for r in split)
    asked = sum(r["asked"] for r in split)
    print(f"{arm}: the skill's script ran {ran} of {len(split)}, file not found {missing}, questions {asked}")
    want = (0, 3, 0) if arm == "1-published" else (3, 0, 0)
    if len(split) != 3 or (ran, missing, asked) != want:
        bad.append(f"{arm}: script")
    for r in rows:
        if r["ask"] == SPLIT:
            continue
        expected = 0 if r["ask"] == "Make a small table" else 1
        print(f"  {r['ask']}: {'asked' if r['asked'] else 'no question'}")
        if r["asked"] != expected:
            bad.append(f"{arm}: {r['ask']}")
print("FAILED: " + "; ".join(bad) if bad else "PASSED: fails as published, works with the fix, everything else still asks")
sys.exit(bool(bad))
