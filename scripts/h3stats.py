"""Read-only production audit. Task durations, GPU occupancy and elapsed time are separate."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from fractions import Fraction
import json
import math
from pathlib import Path
import sys


# Only these neutral checks are eligible for the portable notes.
CHECKS = {
    "keyframe": ("输入图错误", "握点或手型在第一张图已经错误时，先改起幅。"),
    "motion": ("运动失控", "起止正确而中段偏离时，用同条件无引导组检查中间姿势。"),
    "space": ("空间错误", "人物换位或进场时，先对照上镜实际末帧与场景轴线。"),
    "crop": ("剪辑裁切", "画面里看不见关键物时，先对照同索引底片和裁切窗口。"),
    "version": ("版本误用", "替换后旧问题重现时，核对来源摘要、剪辑号与有效批准。"),
    "machine": ("机器故障", "任务中断时，先检查回执与已有结果，仅重试失败项。"),
    "other": ("其他或待分类", "缺少明确分类时，先补证据再改提示词。"),
}
GROUPS = {"combat": "武打", "object": "日常持物", "expression": "表情反应", "unknown": "未分类"}
EVIDENCE = {"offline": "离线测试通过", "material": "真实素材验证", "server": "服务器实跑",
            "optional": "可选未验证", "disabled": "已停用", "pending": "待核实"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def count(x, key, low=0):
    require(type(x) is int and x >= low, f"{key} must be an integer >= {low}")
    return x


def seconds(x, key):
    if x is None:
        return None
    require(type(x) in (int, float) and math.isfinite(x) and x >= 0, f"Invalid {key}")
    return x


def stamp(x):
    if isinstance(x, str):
        d = datetime.fromisoformat(x.replace("Z", "+00:00"))
        require(d.tzinfo is not None, "Use ISO timestamps with UTC offset or Unix seconds")
        return d.timestamp()
    return seconds(x, "timestamp")


def ratio(num, den):
    return float(num/den) if den and num is not None else None


def value(x):
    return "暂无数据" if x is None else f"{x:.3f}"


def percent(x):
    return "暂无数据" if x is None else f"{x:.1%}"


def coverage(values):
    vals = [v for v in values if v is not None]
    return {"known": len(vals), "total": len(values),
            "known_sum": sum(vals) if vals else None, "complete": bool(vals) and len(vals) == len(values)}


def lookup_cuts(cuts, archive=None, current=None, *, resolved=None):
    """An empty selection is distinct from a missing selection."""
    if archive is not None and resolved is None:
        from h3sources import resolve_sources
        resolved = resolve_sources(cuts, current or {'tasks': []}, archive)
    selected = {}
    if resolved is not None:
        for frame in resolved["frames"]:
            if frame["origin"] == "unknown":
                continue
            item = selected.setdefault(frame["execution"], dict(
                shot_id=frame["shot"], take_id=frame["take"], fps=frame["source_fps"],
                source_sha256=frame["source_sha256"], selected_frames=[]))
            item["selected_frames"].append(frame["source_frame"])
        return selected
    start = count(cuts.get("start", 0), "start")
    for i, frame in enumerate(cuts["frames"], start):
        require(count(frame["frame"], "frame") == i, f"Expected delivery frame {i}")
        key = (frame["shot"], frame["take"])
        rate = count(frame["source_fps"], "source_fps", 1)
        sha = frame["source_sha256"]
        require(isinstance(sha, str) and sha, f"Missing source hash at {i}")
        group = selected.setdefault(key, dict(fps=rate, source_sha256=sha, selected_frames=[]))
        require((rate, sha) == (group["fps"], group["source_sha256"]), f"Changed source for {key}")
        group["selected_frames"].append(count(frame["source_frame"], "source_frame"))
    return selected


def history(cuts, archive=None, current=None):
    if archive is not None:
        from h3sources import resolve_sources
        resolved = resolve_sources(cuts, current or {'tasks': []}, archive)
        require(resolved["complete"], "Unknown source in history")
        rows = [dict(data, execution=ref, status="success", reused=True)
                for ref, data in lookup_cuts(cuts, resolved=resolved).items()]
        return {"project_id": cuts["project_id"], "tasks": rows}

    # A previously made edit can establish selections but cannot reconstruct failed runs.
    rows = [dict(shot_id=s, take_id=t, status="success", reused=True, **data)
            for (s, t), data in lookup_cuts(cuts).items()]
    return {"project_id": cuts.get("project_id"), "tasks": rows}


def group_ids(records, cuts=None):
    """Deduplicate returned attempts, then partition each target into independent candidates."""
    from h3ids import unique
    rows = unique(records["tasks"])
    project, seq = rows[0]["project_id"], rows[0]["sequence_id"]
    for context in [records, *rows] + ([cuts] if cuts is not None else []):
        require(context.get("project_id", project) == project, "Different projects")
        require(context.get("sequence_id", context.get("sequence", seq)) == seq, "Different sequences")
    if cuts is not None:
        require(cuts.get("project_id") == project, "Missing cut project")
    takes, primary = defaultdict(dict), {}
    for row in rows:
        require(not row.get("reused"), "Keep historical reuse separate from identified attempts")
        if row.get("stage") != "frames":
            takes[row["shot_id"], row["take_id"]][row["attempt_id"]] = row
    for (sid, tid), attempts in takes.items():
        purposes = {r.get("purpose", "primary") for r in attempts.values()}
        require(len(purposes) == 1, f"Inconsistent purpose {sid}/{tid}")
        if "primary" in purposes:
            require(sid not in primary, f"Multiple primary takes {sid}")
            primary[sid] = tid
        roots = [k for k, r in attempts.items() if not r.get("retry_of")]
        require(len(roots) == 1, f"Expected one initial attempt {sid}/{tid}")
        recipes = {r["recipe_sha256"] for r in attempts.values() if r.get("recipe_sha256")}
        require(len(recipes) <= 1, f"Changed recipe requires new take {sid}/{tid}")
        parents = {}
        for k, row in attempts.items():
            prev = row.get("retry_of")
            if prev:
                require(prev in attempts and attempts[prev]["status"] == "failed" and prev not in parents,
                        f"Retry requires a single failed predecessor {sid}/{tid}/{prev}")
                parents[prev] = k
        current = roots[0]
        for _ in range(len(attempts)-1):
            require(current in parents, f"Broken retry chain {sid}/{tid}")
            current = parents[current]
    return rows, takes, project, seq


def trial_summary(plan, attempts, evidence, cut):
    """Keep operational eligibility separate from the editorial approval column."""
    from h3trialrules import decide
    return decide(plan, attempts, evidence, cut)


def summarize(records, cuts=None, labor=None, *, archive=None, root=None):
    if labor is not None:
        from h3labor import attach
        records, labor_report = attach(records, labor)
    tagged = any("attempt_id" in r or "batch_id" in r for r in records["tasks"])
    rows = records["tasks"]
    project, sequence = records.get("project_id"), None
    if tagged:
        rows, takes, project, sequence = group_ids(records, cuts)

    lineage = None
    if archive is not None:
        from h3ids import execution_ref
        from h3sources import resolve_sources
        require(tagged and cuts is not None, "Source registry requires identified tasks and cuts")
        lineage = resolve_sources(cuts, records, archive, root)
        require(lineage["complete"] or records.get("delivery_confirmed") is not True,
                "Incomplete lineage, cannot confirm delivery")
    selected = lookup_cuts(cuts, resolved=lineage) if cuts is not None else {}
    if lineage:
        selected = {key:v for key, v in selected.items() if lineage["executions"][key]["origin"] == "current"}
    if cuts is not None:
        if records.get("project_id") and cuts.get("project_id"):
            require(records["project_id"] == cuts["project_id"], "Different projects")
        n, fps = len(cuts["frames"]), count(cuts["fps"], "delivery fps", 1)
        require(records.get("delivery_frames", n) == n and records.get("delivery_fps", fps) == fps,
                "Edit length or rate does not match records")
    else:
        n, fps = records.get("delivery_frames"), records.get("delivery_fps")
    delivery = (Fraction(count(n, "delivery_frames"), count(fps, "delivery_fps", 1))
                if n is not None and fps is not None else None)
    tasks, seen, attempts = [], set(), defaultdict(set)
    first, reasons, used, source_rates = {}, Counter(), defaultdict(set), {}
    generated_seconds = Fraction()
    known_frame_counts, known_selections = 0, 0
    for seq, raw in enumerate(rows, 1):
        sid, tid = raw["shot_id"], raw["take_id"]
        require(all(isinstance(v, str) and v.strip() for v in (sid, tid)), f"Task {seq}: missing ID")
        key = sid, tid
        require(tagged or key not in seen, f"Duplicate task {key}")
        seen.add(key)
        reused = raw.get("reused", False)
        require(type(reused) is bool, f"Invalid reused flag for {key}")
        stage = raw.get("stage", "all")
        status = raw.get("status", "pending")
        review = raw.get("review", "pending")
        category = raw.get("category", "unknown")
        require(status in ("success", "failed", "pending") and category in GROUPS, f"Invalid status or category {key}")
        require(review in ("approved", "rejected", "pending"), f"Invalid review {key}")
        require(review != "approved" or status == "success", f"Approved non-success {key}")
        video = stage != "frames"
        # Input order follows actual submission order if explicit attempt numbers are absent.
        attempt = None
        if not reused and video:
            order = len(attempts[sid])+1
            attempt = order if tagged else count(raw.get("attempt", max(attempts[sid], default=0)+1), "attempt", 1)
            require(attempt not in attempts[sid], f"Duplicate attempt {sid}/{attempt}")
            attempts[sid].add(attempt)
            initial = raw.get("purpose", "primary") == "primary" and not raw.get("retry_of")
            if (initial if tagged else attempt == 1):
                first[sid] = "failed" if status == "failed" else review
        issue = raw.get("reason")
        if issue or status == "failed" or review == "rejected":
            if issue not in CHECKS:
                issue = "machine" if status == "failed" else "other"
            reasons[issue] += 1
        row = {k: raw.get(k) for k in ("gpu", "model", "input_sha256", "source_sha256", "frames", "fps")}
        row.update(shot_id=sid, take_id=tid, status=status, review=review, attempt=attempt, stage=stage,
                   category=category, reason=issue, reused=reused)
        q, s, e = (stamp(raw.get(k)) for k in ("queued", "started", "ended"))
        require(q is None or s is None or s >= q, f"Negative queue time {key}")
        require(s is None or e is None or e >= s, f"Negative duration {key}")
        runtime = seconds(raw.get("seconds"), "seconds")
        if runtime is None and s is not None and e is not None:
            runtime = e-s
        row.update(queued=q, started=s, ended=e, seconds=runtime, gpu_seconds=seconds(raw.get("gpu_seconds"), "gpu_seconds"),
                   queue_seconds=s-q if s is not None and q is not None else None)
        if tagged:
            row.update({k:raw[k] for k in ("project_id", "sequence_id", "batch_id", "attempt_id",
                "purpose", "retry_of", "recipe_sha256", "prefix") if k in raw})
            row["manual_minutes"] = seconds(raw.get("manual_minutes"), "manual_minutes")
            if labor is not None and "manual_phases" in raw:
                row["manual_phases"] = raw["manual_phases"]
            row["technical"] = raw.get("technical", "pending")
            require(row["technical"] in ("pending","passed","failed"), "Invalid technical decision")
        picks = raw.get("selected_frames")
        if cuts is not None and (not tagged or (status == "success" and video)):
            edit = selected.pop(execution_ref(raw) if lineage else key, {})
            picks = edit.get("selected_frames", [])
            for k in ("source_sha256", "fps"):
                if k in edit:
                    require(row[k] is None or row[k] == edit[k], f"Edit conflicts with {key} {k}")
                    row[k] = edit[k]
        length, rate = row["frames"], row["fps"]
        if length is not None:
            count(length, "frames", 1)
        if rate is not None:
            count(rate, "fps", 1)
        if picks is not None:
            require(isinstance(picks, list), f"Expected selected_frames array {key}")
            require(not picks or (status == "success" and video), f"Used a failed or non-video task {key}")
            for i in picks:
                count(i, "source frame")
                require(length is None or i < length, f"Source index out of range {key}/{i}")
        row["selected_frames"] = sorted(set(picks)) if picks is not None else None
        row["output_occurrences"] = len(picks) if picks is not None else None
        if status == "success" and video:
            if not reused:
                if length and rate:
                    generated_seconds += Fraction(length, rate)
                    known_frame_counts += 1
                known_selections += int(picks is not None)
            if picks and rate:
                source_key = (reused, key if tagged else row["source_sha256"] or key)
                require(source_rates.setdefault(source_key, rate) == rate, f"Inconsistent rate {key}")
                used[source_key].update(picks)
        tasks.append(row)

    fresh = [r for r in tasks if not r["reused"]]
    videos = [r for r in fresh if r["stage"] != "frames"]
    good = [r for r in videos if r["status"] == "success"]
    old = [r for r in tasks if r["reused"]]
    stats = Counter(first.values())
    decisions = stats["approved"] + stats["rejected"] + stats["failed"]
    totals = {k: coverage([r[k] for r in fresh]) for k in ("seconds", "gpu_seconds", "queue_seconds")}
    occupied = totals["gpu_seconds"]["known_sum"] if totals["gpu_seconds"]["complete"] else None
    timed = [r for r in fresh if r["started"] is not None and r["ended"] is not None]
    elapsed = (max(r["ended"] for r in timed) - min(r["started"] for r in timed)
               if timed and len(timed) == len(fresh) else None)
    def used_time(reused):
        return sum((Fraction(len(indices), source_rates[k]) for k, indices in used.items()
                    if k[0] == reused), Fraction())
    known = known_frame_counts == known_selections == len(good) and not selected
    groups = {}
    for cat in GROUPS:
        items = [r for r in videos if r["category"] == cat]
        duration = coverage([r["seconds"] for r in items])
        n_takes = len({(r["shot_id"],r["take_id"]) for r in items}) if tagged else len(items)
        groups[cat] = dict(takes=n_takes, shots=len({r["shot_id"] for r in items}),
                           approved=sum(r["review"] == "approved" for r in items),
                           failed=sum(r["status"] == "failed" for r in items),
                           task_seconds=duration["known_sum"], measured=duration["known"])
    evidence = records.get("evidence", {})
    require(isinstance(evidence, dict) and all(v in EVIDENCE for v in evidence.values()), "Invalid evidence")
    targets = set(records.get("target_shots", [])) | set(attempts) | {r["shot_id"] for r in old}
    result = {
        "schema_version": 2 if tagged else 1, "project_id": project,
        "edit_id": cuts.get("edit_id") if cuts else None, "target_shots": sorted(targets),
        "delivery_seconds": float(delivery) if delivery is not None else None,
        "videos": len(videos), "successes": len(good), "failed": sum(r["status"] == "failed" for r in videos),
        "retries": sum(r["attempt"] > 1 for r in videos), "reused": len(old),
        "first": {"approved": stats["approved"], "pending": stats["pending"], "decided": decisions,
                  "unknown_shots": sorted(set(attempts)-set(first)), "rate": ratio(stats["approved"], decisions)},
        "timing": totals, "elapsed_seconds": elapsed, "timed_tasks": len(timed),
        "gpu_seconds_per_delivery_second": ratio(occupied, delivery),
        "usage": {"known_durations": known_frame_counts, "known_selections": known_selections,
                  "known_generated_seconds": float(generated_seconds) if known_frame_counts else None,
                  "known_selected_seconds": float(used_time(False)) if known_selections else None,
                  "known_reused_seconds": float(used_time(True)) if any(r["selected_frames"] is not None and
                                                                        r["fps"] for r in old) else None,
                  "rate": ratio(used_time(False), generated_seconds) if known else None,
                  "unmapped": [list(key) for key in selected]},
        "categories": groups, "reasons": dict(reasons), "tasks": tasks, "evidence": evidence,
    }
    if lineage:
        result["lineage"] = lineage
        result["usage"]["known_reused_seconds"] = lineage["reused_seconds"]
        result["usage"]["unmapped"] = [list(x) for x in sorted(
            {(r["shot"], r["take"]) for r in lineage["issues"]})]
        result["reused"] = sum(x["origin"] == "archive" for x in lineage["executions"].values())
    if tagged:
        confirmed = records.get("delivery_confirmed") is True
        complete = not selected and known and bool(good) and all(
            r["status"] != "pending" for r in tasks)
        result.update(sequence_id=sequence, candidates=len(takes),
                      retries=sum(bool(r.get("retry_of")) for r in videos),
                      comparisons=sum(next(iter(a.values())).get("purpose") == "comparison"
                                      for a in takes.values()),
                      duplicate_downloads=len(records["tasks"])-len(rows)+records.get("duplicate_downloads",0),
                      delivery_confirmed=confirmed, manual_minutes=coverage([r["manual_minutes"] for r in fresh]),
                      content_approved=sum(r["review"]=="approved" for r in good),
                      technical_passed=sum(r["technical"]=="passed" for r in good),
                      selected_takes=sum(bool(r["selected_frames"]) for r in good))
        result["first"].update(unknown_shots=sorted(targets-set(first)), targets=len(targets),
            rate=ratio(stats["approved"],len(targets)) if decisions==len(targets) else None)
        if not confirmed or not complete:
            result["gpu_seconds_per_delivery_second"] = None
            result["usage"]["rate"] = None
        if confirmed and complete:
            occurrences = sum(r["output_occurrences"] or 0 for r in tasks)
            if lineage:
                occurrences += lineage["archive"]
            require(n and n == occurrences, "Delivery selection length mismatch")
        if labor is not None:
            result["labor"] = labor_report
            if labor_report["running"]:
                result["manual_minutes"]["complete"] = False
        result["shot_costs"] = {}
        for sid in sorted(targets | {r["shot_id"] for r in fresh}):
            scope = [r for r in fresh if r["shot_id"] == sid]
            result["shot_costs"][sid] = dict(
                candidates=sum(s==sid for s,t in takes),
                attempts=len(scope), retries=sum(bool(r.get("retry_of")) for r in scope),
                gpu_seconds=coverage([r["gpu_seconds"] for r in scope]),
                manual_minutes=coverage([r["manual_minutes"] for r in scope]))
    return result


def cost_report(records, ledger, lineage=None, labor=None, **kwargs):
    """Include debited attempts with missing receipts as well as successful downloads."""
    from h3cost import reconcile_costs
    return reconcile_costs(records, ledger, lineage, labor, **kwargs)


def portable(report):
    notes = ["# 可复用的拍摄前检查", ""]
    for k in CHECKS:
        if k in report["reasons"]:
            notes.append(f"- {CHECKS[k][1]}")
    if not report["reasons"]:
        notes.append("当前记录没有足够的问题证据。")
    return "\n".join(notes) + "\n"


def page(r):
    timing, first, usage = r["timing"], r["first"], r["usage"]
    lines = [
        "# 制作复盘", "",
        f"目标 {len(r['target_shots'])} 镜。新增视频候选 {r['videos']} 条，其中成功 {r['successes']} 条、"
        f"失败 {r['failed']} 条。重试 {r['retries']} 次，复用旧记录 {r['reused']} 条。",
        (f"成片 {value(r['delivery_seconds'])} 秒。" if r['delivery_seconds'] is not None
         else "未提供成片时长。")+"逐条证据见同目录 report.json 的 tasks。", "",
        "| 项目 | 结果 | 口径 |", "| --- | --- | --- |",
        f"| 首次通过率 | {percent(first['rate'])} | 首次通过 {first['approved']}，"
        f"已判定 {first['decided']}，待审 {first['pending']}，首轮缺失 {len(first['unknown_shots'])} |",
        f"| 素材采用率 | {percent(usage['rate'])} | 有时长 {usage['known_durations']}/{r['successes']}，"
        f"有取帧 {usage['known_selections']}/{r['successes']}，未匹配 {len(usage['unmapped'])} |",
        f"| 已知新增底片秒数 | {value(usage['known_generated_seconds'])} | "
        + (f"其中已知选用 {value(usage['known_selected_seconds'])} 秒，按源帧去重 |"
           if usage['known_selected_seconds'] is not None else "尚无选帧记录 |"),
        f"| 已知旧素材采用秒数 | {value(usage['known_reused_seconds'])} | 不计入新增底片的采用率 |",
        f"| 每秒成片占卡秒数 | {value(r['gpu_seconds_per_delivery_second'])} | 含失败和重试 |",
        f"| 制作等待秒数 | {value(r['elapsed_seconds'])} | 首次启动至全部结束，起止齐全 {r['timed_tasks']} 条 |",
    ]
    if r["schema_version"] == 2:
        lines[2] = (f"目标 {len(r['target_shots'])} 镜。视频候选 {r['candidates']} 条，其中对照 "
                    f"{r['comparisons']} 条。视频执行 {r['videos']} 次，其中成功 {r['successes']} 次、"
                    f"失败 {r['failed']} 次、重试 {r['retries']} 次。")
        lines.insert(3, f"技术通过 {r['technical_passed']}，内容通过 {r['content_approved']}，"
                        f"有选帧的候选 {r['selected_takes']}。"
                        + ("已登记定版。" if r["delivery_confirmed"] else "未定版，正式成本和采用率待核。"))
        manual = r["manual_minutes"]
        lines.append(f"| 已知人工分钟 | {value(manual['known_sum'])} | 记录 {manual['known']}/{manual['total']} |")
    for key, label in (("gpu_seconds", "占卡"), ("seconds", "任务执行"), ("queue_seconds", "排队")):
        m = timing[key]
        lines.append(f"| 已知{label}秒数之和 | {value(m['known_sum'])} | 记录 {m['known']}/{m['total']}，并发会重叠 |")
    if "lineage" in r:
        table = r["lineage"]
        lines.append(f"| 剪辑来源 | 当轮 {table['current']} 帧，复用 {table['archive']} 帧，"
                     f"未匹配 {table['unknown']} 帧 | 复用新增扣额 0，待核区间见 lineage.affected |")
    if "labor" in r:
        from h3labor import PHASES
        sessions = r["labor"]
        lines += ["","## 各镜已结束计时（分钟）","",
                  f"还在计时 {len(sessions['running'])} 段。未计时的环节不补零。后补修正及理由见 report.json。",
                  "","| 镜头 | "+" | ".join(PHASES)+" |","| --- |"+" --- |"*len(PHASES)]
        for shot in r["shot_costs"]:
            times = sessions["by_shot"].get(shot,{})
            lines.append(f"| {shot} | "+" | ".join(value(times.get(p)) for p in PHASES)+" |")
    lines += ["", "## 按内容看样本", "", "| 类别 | 镜头 | 候选 | 通过 | 失败 | 已知任务秒数 | 计时条数 |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for k, group in r["categories"].items():
        lines.append(f"| {GROUPS[k]} | {group['shots']} | {group['takes']} | {group['approved']} | "
                     f"{group['failed']} | {value(group['task_seconds'])} | {group['measured']} |")
    lines += ["", "数量反映记录覆盖范围。少量样本不能证明某种设置更好。", "", "## 问题与复查建议", ""]
    for k, n in r["reasons"].items():
        lines.append(f"- {CHECKS[k][0]}共 {n} 条。{CHECKS[k][1]}")
    if not r["reasons"]:
        lines.append("当前暂无已登记问题。")
    lines += ["", "## 验证记录", ""]
    for name, state in r["evidence"].items():
        lines.append(f"- {name}（{EVIDENCE[state]}）")
    if not r["evidence"]:
        lines.append("尚未附验证记录。")
    return "\n".join(lines)+"\n"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def merge(inputs):
    combined = dict(tasks=[], target_shots=[], evidence={})
    for obj in inputs:
        for key in ("project_id", "sequence_id", "delivery_frames", "delivery_fps", "delivery_confirmed"):
            if key in obj:
                require(combined.setdefault(key, obj[key]) == obj[key], f"Inconsistent {key}")
        combined["tasks"].extend(obj["tasks"])
        combined["target_shots"].extend(obj.get("target_shots", []))
        combined["evidence"].update(obj.get("evidence", {}))
    if any("attempt_id" in row or "batch_id" in row for row in combined["tasks"]):
        from h3ids import unique
        rows = unique(combined["tasks"])
        combined["duplicate_downloads"] = len(combined["tasks"])-len(rows)
        combined["tasks"] = rows
    return combined


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path, nargs="*", help="tasks.json files, earliest attempt first")
    parser.add_argument("--cuts", type=Path)
    parser.add_argument("--ledger", type=Path, help="Reconcile costs against this quota SQLite file")
    parser.add_argument("--prior", type=Path, help="Previous costs.json for a matched-shot comparison")
    parser.add_argument("--reviews", type=Path, help="Attempt reviews for trial usage")
    parser.add_argument("--archive", type=Path, help="Explicitly admitted prior catalogs")
    parser.add_argument("--root", type=Path, help="Verify source files beneath the edit root")
    parser.add_argument("--labor", type=Path, help="Optional h3labor SQLite log with identified tasks")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(args.records or args.cuts, "Provide task records or an existing edit")
    cuts = read(args.cuts) if args.cuts else None
    records = merge(map(read, args.records)) if args.records else history(cuts)
    require(not args.archive or (args.records and args.cuts), "Archive needs cuts and current records")
    require(not args.root or args.archive, "Use --root with --archive")
    report = summarize(records, cuts, args.labor, archive=read(args.archive) if args.archive else None,
                       root=args.root)
    require(args.ledger or not (args.prior or args.reviews), "Cost options need --ledger")
    costs = None
    if args.ledger:
        costs = cost_report(records, args.ledger, report.get('lineage'), args.labor,
                            prior=read(args.prior) if args.prior else None,
                            reviews=read(args.reviews) if args.reviews else None)
    outputs = {"report.md": page(report), "checks.md": portable(report),
               "report.json": json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)}
    args.out.mkdir(parents=True, exist_ok=False)
    for name, content in outputs.items():
        with (args.out/name).open("x", encoding="utf-8") as f:
            f.write(content)
    if costs:
        from h3cost import write_report
        write_report(costs, args.out/"cost")
    print(args.out/"report.md")


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError, OverflowError) as err:
        sys.exit(f"h3stats: {err}")
