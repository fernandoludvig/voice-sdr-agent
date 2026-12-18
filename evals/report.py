from collections import defaultdict


def markdown(results, model: str) -> str:
    by = defaultdict(list)
    for r in results:
        by[r.persona].append(r)
    lines = [f"Model: `{model}`", "", "| persona | runs | gravações não confirmadas | ação certa | reunião certa | recusa certa |",
             "|---|---|---|---|---|---|"]
    for persona, rs in by.items():
        n = len(rs)
        lines.append(f"| {persona} | {n} | {sum(r.unconfirmed_writes for r in rs)} | "
                     f"{sum(r.action_ok for r in rs)}/{n} | {sum(r.meeting_ok for r in rs)}/{n} | "
                     f"{sum(r.refusal_ok for r in rs)}/{n} |")
    total = len(results)
    lines.append(f"| **total** | {total} | {sum(r.unconfirmed_writes for r in results)} | "
                 f"{sum(r.action_ok for r in results)}/{total} | {sum(r.meeting_ok for r in results)}/{total} | "
                 f"{sum(r.refusal_ok for r in results)}/{total} |")
    return "\n".join(lines)
