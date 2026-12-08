import json, re, sys
for prof in ("cmd_isolated", "cmd_fallback"):
    m = json.load(open(f"main_{prof}.json")); f = json.load(open(f"fix_{prof}.json"))
    norm = lambda s: re.sub(r"\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}\s*[AP]M|\d+ bytes free|\d+ Dir\(s\)\s+[\d,]+ bytes free|[A-Za-z0-9]{4}-[A-Za-z0-9]{4}", "<V>", s)
    for c in m:
        a, b = m[c], f[c]
        if a["hang"] and b["refused"]: tag = "FIXED"
        elif a["hang"] and not b["refused"]: tag = "STILL_HANGS" if b["hang"] else "MAIN_HANG_ONLY"
        elif b["refused"]: tag = "FALSE_POSITIVE"
        elif norm(a["out"]) == norm(b["out"]): tag = "SAME"
        else: tag = "DIFF"
        print(f"{prof:12} {tag:14} {c!r}")
        if tag == "DIFF":
            print("   main:", a["out"][:300].replace("\n", " | ")); print("   fix :", b["out"][:300].replace("\n", " | "))
