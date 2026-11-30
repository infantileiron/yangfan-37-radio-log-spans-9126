FEATURES = ("raw", "clear", "overlap", "spill", "reels")
HISTORY = ("训练", "校准", "留出")
PENDING = "待处理"
# When one program's records disagree, keep the most conservative destination so
# a record previously held out for evaluation can never fall back into training.
PRIORITY = {"训练": 0, "校准": 1, "留出": 2}


def program_of(row):
    value = row.get("program_id")
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def prepare(rows):
    _validate(rows)
    pending = sorted((row for row in rows if row["split"] == PENDING), key=lambda row: row["sample_id"])
    history = [row for row in rows if row["split"] in HISTORY]
    eligible, excluded = [], []
    for row in history:
        (eligible if program_of(row) else excluded).append(row)

    groups = {}
    for row in eligible:
        groups.setdefault(program_of(row), []).append(row)

    # One destination per original program. Ties resolve by priority, and the
    # program ids are processed in sorted order, so the grouping does not depend
    # on CSV row order and reruns of the same log version agree.
    assignments = {}
    for program in sorted(groups):
        labels = {row["split"] for row in groups[program]}
        assignments[program] = max(labels, key=PRIORITY.__getitem__)

    grouped = {
        split: [
            row
            for program in sorted(groups)
            if assignments[program] == split
            for row in sorted(groups[program], key=lambda item: item["sample_id"])
        ]
        for split in HISTORY
    }
    if not pending:
        raise ValueError("需要至少一档待处理节目用于估算。")
    short = [split for split in HISTORY if len({program_of(row) for row in grouped[split]}) < 15]
    if short:
        suffix = f"另有 {len(excluded)} 条历史记录缺少原节目编号，已排除。" if excluded else ""
        raise ValueError(f"需要{'、'.join(short)}各至少 15 个有原节目编号的节目。{suffix}")

    destinations = [
        {
            "program_id": program,
            "split": assignments[program],
            "sample_ids": sorted(row["sample_id"] for row in groups[program]),
        }
        for program in sorted(groups)
    ]
    skipped = [
        {"sample_id": row["sample_id"], "split": row["split"]}
        for row in sorted(excluded, key=lambda item: item["sample_id"])
    ]
    return grouped["训练"], grouped["校准"], grouped["留出"], pending, destinations, skipped


def _validate(rows):
    for row in rows:
        if row.get("split") not in (*HISTORY, PENDING):
            raise ValueError("用途应为训练、校准、留出或待处理。")
        if not 0 <= row["overlap"] <= row["clear"] <= row["raw"] or not float(row["reels"]).is_integer():
            raise ValueError("须满足重复分钟 ≤ 可辨分钟 ≤ 原始分钟，录音盘数为整数。")
        known = row["split"] != PENDING
        if known and (row["usable"] is None or row["usable"] > row["clear"]):
            raise ValueError("历史可归档分钟必填且不可超过可辨分钟。")
        if not known and row["usable"] is not None:
            raise ValueError("待处理节目应留空实测归档分钟。")


def matrix(rows):
    return [[row[key] for key in FEATURES] for row in rows]
