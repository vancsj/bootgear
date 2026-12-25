"""Read action identifiers from public coordinated work."""


def assignment_actions(assignment):
    rows = []
    work = assignment["work"]
    for coordinate in work["coordinates"]:
        for kind, index in coordinate["actions"].items():
            value = {"at": index, "action": kind,
                     **{key: item for key, item in coordinate.items() if key != "actions"}}
            if kind == "no-refutation":
                item = next(item for item in work["items"] if item.get("id") == value.get("claim")
                            and item.get("batch") == value.get("batch"))
                value["checks"] = [{"angle": angle} for angle in item.get("angles", []) or [""]]
            if kind == "cut":
                keys = work.get("templates", {}).get(kind, {}).get("evidence_keys", [])
                value["evidence"] = dict.fromkeys(keys, "")
            rows.append({"input": value})
    return rows
