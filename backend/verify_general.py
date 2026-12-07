import numpy as np
import polars as pl

from profiling.column_semantics import decide_column_roles
from profiling.profiler import profile_dataset
from profiling.quality_checks import build_quality_report

rng = np.random.default_rng(7)
n = 400

adjectives = ["Silent", "Hidden", "Golden", "Last", "Broken", "Distant", "Burning", "Quiet"]
nouns = ["River", "Garden", "Empire", "Letter", "Mountain", "Voyage", "Archive", "Harbor"]
suffixes = ["of Dawn", "of Stone", "in Winter", "at Sea", "Reborn", "Unbound"]

isbn = [f"978{int(rng.integers(0, 10**10)):010d}" for _ in range(n)]
isbn[5], isbn[9], isbn[13] = isbn[0], isbn[1], isbn[2]          # 3 repeated ISBNs = 6 rows share a value

pages = rng.integers(80, 1200, n)
pages[17] = -300                                                  # one impossible value, 'pages' is in no keyword list
copies_sold = rng.integers(0, 5000, n)
copies_sold[33] = -12                                             # same for 'copies_sold'

data = {
    "isbn": isbn,
    "title": [f"The {rng.choice(adjectives)} {rng.choice(nouns)} {rng.choice(suffixes)}" for _ in range(n)],
    "shelf_code": [f"{rng.choice(list('ABCDEF'))}-{int(rng.integers(1, 60))}" for _ in range(n)],
    "pages": pages.tolist(),
    "copies_sold": copies_sold.tolist(),
    "profit": rng.normal(50, 200, n).round(2).tolist(),            # ~40% negative: negatives are normal here
    "publication_year": rng.integers(1990, 2026, n).tolist(),
}

df_polars = pl.DataFrame(data)
profile = profile_dataset(df_polars)
df = df_polars.to_pandas()
roles = decide_column_roles(df, profile)

print(f"{'column':<18}{'key':<7}{'identifier':<12}{'non-negative':<14}format")
for name, role in roles.items():
    print(f"{name:<18}{str(role['is_key']):<7}{str(role['is_identifier']):<12}{str(role['non_negative']):<14}{role['format'] or ''}")
print()

expectations = [
    ("isbn is a key (no keyword in its name)", roles["isbn"]["is_key"] is True),
    ("shelf_code is a code, not a key", roles["shelf_code"]["is_identifier"] and not roles["shelf_code"]["is_key"]),
    ("title is not an identifier", not roles["title"]["is_identifier"]),
    ("pages: rare negatives are suspected", roles["pages"]["non_negative"] == "suspected"),
    ("copies_sold: rare negatives are suspected", roles["copies_sold"]["non_negative"] == "suspected"),
    ("profit: negatives are normal, no rule", roles["profit"]["non_negative"] is None),
    ("publication_year: no rule", roles["publication_year"]["non_negative"] is None),
]
failed = 0
for label, ok in expectations:
    failed += 0 if ok else 1
    print(("PASS  " if ok else "FAIL  ") + label)

report = build_quality_report(df, profile)
print(f"\nScore: {report['score']} ({report['rating']})")
for issue in report["issues"]:
    print(f"[{issue['severity']:<6}] {issue['title']}")

raise SystemExit(1 if failed else 0)