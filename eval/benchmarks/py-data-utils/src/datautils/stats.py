def median(values):
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 0:
        return (ordered[mid - 1] + ordered[mid]) / 2
    return ordered[mid]


def percent_change(old, new):
    return (new - old) / old * 100


def moving_average(values, window):
    out = []
    for i in range(len(values) - window + 1):
        out.append(sum(values[i:i + window]) / window)
    return out


def top_n(scores, n):
    return sorted(scores.items(), key=lambda kv: kv[1])[:n]
