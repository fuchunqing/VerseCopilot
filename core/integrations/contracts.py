"""Compare plugin interfaces independently of product version and packaging."""
def compare(expected, observed):
    old, new = set(expected), set(observed)
    added = sorted(new - old)
    removed = sorted(old - new)
    changed = sorted(k for k in old & new if expected[k] != observed[k])
    return dict(added=added, removed=removed, changed=changed,
                state="review" if changed or removed else "extend" if added else "same")
