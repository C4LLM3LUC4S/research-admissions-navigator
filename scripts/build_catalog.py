"""Normalize the curated official-source seed without network access or inference.

Run this script to build data/catalog.json and dist/catalog.js. --check validates
both existing outputs against the source packs without rewriting any file.
"""
import argparse
from copy import deepcopy
import hashlib
from html import escape
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CHECKED = "2026-12-27"
BASE_SOURCE_DATE = "2026-10-26"
CYCLE = "2027/28"
TAGS = ("人工智能", "机器学习", "计算机视觉", "自然语言处理", "机器人与控制", "数据挖掘", "网络与系统", "理论与优化", "数学与统计", "金融与精算", "生物医学与健康", "软件工程与编程语言", "网络安全", "人机交互", "数据库与数据系统", "计算机图形学", "计算机音乐与音频", "环境与可持续发展", "物理与化学", "材料与能源", "土木与机械工程", "经济与管理", "人文与社会科学", "教育学", "设计与创意", "旅游与酒店管理", "电子与集成电路", "生命科学与生物工程", "化学工程")
# Exact aliases only: generic words such as 'systems' do not create extra fields.
ALIASES = {
    "人工智能": {"人工智能", "ai", "ai4science", "ai theory", "大语言模型", "智能体", "人工智能与通信网络融合"},
    "机器学习": {"机器学习", "machine learning", "deep learning", "distributed machine learning", "graph machine learning", "图机器学习", "深度学习", "神经计算"},
    "计算机视觉": {"computer vision", "计算机视觉", "视觉计算", "三维生成与设计", "三维重建"},
    "自然语言处理": {"自然语言处理", "natural language processing", "大语言模型", "large language models"},
    "机器人与控制": {"automatic control", "cyber-physical systems", "networked sensing", "multi-agent autonomous systems", "智能控制", "控制", "智能系统与机器人"},
    "数据挖掘": {"data mining", "数据挖掘", "推荐系统", "大数据"},
    "网络与系统": {"networking", "分布式系统", "无线感知", "移动与边缘计算", "通信网络", "人工智能与通信网络融合", "网络智能"},
    "理论与优化": {"game theory", "ai theory", "优化", "optimization"},
    "数学与统计": {"数学与统计"},
    "金融与精算": {"金融与精算"},
    "生物医学与健康": {"生物医学与健康"},
}
UNIVERSITIES = [
    {"id": "hku", "name": "香港大学", "short": "港大", "en": "The University of Hong Kong", "region": "香港", "entryUrl": "https://gradsch.hku.hk/prospective_students/application/application_period"},
    {"id": "cuhk", "name": "香港中文大学", "short": "港中文（香港）", "en": "The Chinese University of Hong Kong", "region": "香港", "entryUrl": "https://www.gs.cuhk.edu.hk/programmes/engineering/mphil-phd-computer-science-and-engineering"},
    {"id": "hkust", "name": "香港科技大学", "short": "港科大（香港）", "en": "The Hong Kong University of Science and Technology", "region": "香港", "entryUrl": "https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-cse"},
    {"id": "polyu", "name": "香港理工大学", "short": "港理工", "en": "The Hong Kong Polytechnic University", "region": "香港", "entryUrl": "https://www.polyu.edu.hk/study/pg/research-postgraduate"},
    {"id": "cityu", "name": "香港城市大学", "short": "港城大", "en": "City University of Hong Kong", "region": "香港", "entryUrl": "https://www.cityu.edu.hk/en/pg/research-degree-programmes/introduction"},
    {"id": "cuhksz", "name": "香港中文大学（深圳）", "short": "港中文（深圳）", "en": "The Chinese University of Hong Kong, Shenzhen", "region": "深圳", "entryUrl": "https://gs.cuhk.edu.cn/page/144"},
    {"id": "hkustgz", "name": "香港科技大学（广州）", "short": "港科大（广州）", "en": "The Hong Kong University of Science and Technology (Guangzhou)", "region": "广州", "entryUrl": "https://fytgs.hkust-gz.edu.cn/admissions/apply-now"},
]


def load(name):
    return json.loads((ROOT / "data/research" / name).read_text(encoding="utf-8"))


def apply_application_review(catalog, review):
    """Apply a dated, explicit programme list. Never infer a future intake from university policy."""
    projects = {p["id"]: p for p in catalog["programs"]}
    sources = {s["id"]: s for s in review["sources"]}
    assert len(sources) == len(review["sources"])
    assert sources.keys().isdisjoint(s["id"] for s in catalog["sources"])
    for source in sources.values():
        validate_read_receipt(source)
    catalog["sources"].extend(review["sources"])
    used = set()
    for update in review["updates"]:
        assert update["programIds"] and len(set(update["programIds"])) == len(update["programIds"])
        ids = update["sourceIds"]
        assert ids and set(ids) <= sources.keys()
        used.update(ids)
        for pid in update["programIds"]:
            p = projects[pid]
            assert p["universityId"] == update["universityId"]
            p["sourceIds"] = p["sourceIds"] + [sid for sid in ids if sid not in p["sourceIds"]]
            if "deadlineNotice" in update:
                assert p["deadlines"] and "deadlineNotice" not in p and update["deadlineNotice"].strip()
                p["deadlineNotice"] = update["deadlineNotice"]
            for key in ("requirements", "finances"):
                for template in update.get(key, []):
                    item = deepcopy(template)
                    assert item["sourceIds"] and set(item["sourceIds"]) <= set(ids)
                    if key == "finances":
                        item["id"] = pid + "-" + item["id"]
                    p.setdefault(key, []).append(item)
            for replacement in update.get("financeReplacements", []):
                before, after = replacement["before"], replacement["after"]
                assert before["id"] == after["id"] and before["kind"] == after["kind"]
                assert set(after["sourceIds"]) & set(ids)
                assert p["finances"].count(before) == 1, (pid, before["id"])
                p["finances"][p["finances"].index(before)] = deepcopy(after)
    assert used == sources.keys()


def topics(words):
    words = {word.casefold().strip() for word in words}
    return [tag for tag in TAGS if words & ALIASES.get(tag, {tag})]


def deadline(label, date, ids, *, clock=None, degree=None, route="常规申请", cycle=CYCLE):
    # A date alone never becomes an invented midnight/end-of-day timestamp.
    return {"label": f"{label}：{date}" + (f" {clock}（UTC+8）" if clock else "（官网未说明具体时间）"),
            "date": date,
            "at": f"{date}T{clock}:00+08:00" if clock else None,
            "degree": degree, "route": route, "cycle": cycle, "sourceIds": ids}


def program(pid, uid, name, degrees, scope, status, contact, contact_ids, selection,
            selection_ids, deadlines, source_ids, note, *, cycle=CYCLE):
    return {"id": pid, "universityId": uid, "name": name, "degrees": degrees, "cycle": cycle,
            "scope": scope, "contact": {"status": status, "text": contact, "sourceIds": contact_ids},
            "selection": {"text": selection, "sourceIds": selection_ids},
            "deadlines": deadlines, "sourceIds": source_ids, "evidenceNote": note}


def add_unit_followups(catalog, batch):
    catalog["sources"].extend(batch["sources"])
    followups = catalog["academicEntryFollowups"]
    previous_rows = {row["url"]: index for index, row in enumerate(followups)}
    for followup in batch["followups"]:
        old_index = previous_rows.get(followup["url"])
        if old_index is None:
            followups.append(followup)
        else:
            previous = followups[old_index]
            assert previous["bodyStatus"] == "read_failed"
            followups[old_index] = dict(followup, priorReadAttempt=previous)


def add_cityu_college_entrances(catalog, overview, batch):
    unit = next(row for row in overview["units"] if row["id"] == batch["collegeUnitId"])
    homepage = batch["sources"][0]
    catalog["sources"].extend(batch["sources"])
    unit.update(url=homepage["url"], entryBodyStatus="body_read", readMethod=homepage["readMethod"])
    unit.pop("accessNote", None)
    unit["sourceIds"].append(homepage["id"])
    followups = {row["url"]: row for row in batch["departmentFollowups"]}
    source_by_id = {source["id"]: source for source in batch["sources"]}
    assert set(followups) == {child["url"] for child in unit["children"]}
    for child in unit["children"]:
        followup = followups[child["url"]]
        source = source_by_id[followup["sourceIds"][0]]
        child.setdefault("inventorySourceIds", [homepage["id"]])
        child.setdefault("inventoryListing", dict(
            name=followup.get("listedName", child["name"]), url=source.get("requestedUrl", followup["retrievedUrl"]),
            sourceIds=child["inventorySourceIds"],
        ))
        child["supervisionEligibility"] = child["availability"] = "unknown"
        verified_routes = {route["url"] for route in child.get("staffRoutes", []) if route["bodyStatus"] == "body_read"}
        followup["nextEntries"] = [entry for entry in followup["nextEntries"] if entry["url"] not in verified_routes]
    previous_review = unit.get("organizationReview")
    previous_source_ids = []
    if previous_review:
        unit.setdefault("organizationReviewHistory", []).append(previous_review)
        previous_source_ids = previous_review["sourceIds"]
    unit["organizationReview"] = dict(
        status="listed_children_matched", checkedAt=homepage["checkedAt"],
        listedChildren=len(unit["children"]), sourceIds=[homepage["id"], *previous_source_ids],
        summary=homepage["claims"][0], organizationComplete=False, facultyComplete=False,
    )
    if "researchEntrances" in batch:
        unit["relatedNavigationGroups"] = [dict(
            kind="research_degree_navigation", title="三个学系的研究学位入口",
            note=batch.get("researchNavigationNote", "这些入口来自生物医学院首页。点击进入对应学系，核对当期申请要求。"),
            sourceIds=[batch.get("researchNavigationSourceId", homepage["id"])], entries=batch["researchEntrances"],
        )]
    catalog["academicEntryFollowups"].extend(batch["departmentFollowups"])


def normalize_sources(packs):
    result = []
    for pack in packs:
        for raw in pack["sources"]:
            claims = raw.get("claims") or [raw.get("claim_paraphrase_zh") or raw.get("claim")]
            issues = []
            if raw.get("source_date") is None:
                issues.append("本条尚未记录网页发布时间，请不要把核查日期当作政策发布时间。")
            result.append({"id": raw["id"], "url": raw["url"],
                "title": raw.get("page_title") or raw["title"],
                "checkedAt": raw.get("checked_date") or raw.get("checked_at"),
                "evidenceLevel": raw.get("evidence_level") or "official_verified_page_scoped",
                "scope": raw.get("scope") or "; ".join(raw.get("supports", [])),
                "claims": [claim for claim in claims if claim], "knownIssues": issues})
    by_id = {source["id"]: source for source in result}
    by_id["HKU-EARLY-2027"]["knownIssues"].append("页面仍写开放，但明确截止2026-08-31已过；不能按横幅判断现在可申请。")
    by_id["HKU-EARLY-CONTACT-FAQ"]["knownIssues"].append("仅提前招生；旧cs.hku常见问题链接已404，不能把搜索缓存当最新常规流程。")
    by_id["CUHK-CSE-REGULAR-2027"]["knownIssues"].append("系内暂定面试批次与研究院主轮/奖学金日期分别保存，不挑最晚日期替代全部路线。")
    by_id["cityu-ee"]["knownIssues"].append("正文日期与旧更新标记不一致；金额存在年额/月额混写，本目录不采用金额，也不把EE规则外推CS。")
    by_id["cityu-steps"]["knownIssues"].append("中央主域直接访问403；使用可读的官方cb子域步骤，不登录或绕过限制。CS独立规则待核实。")
    by_id["polyu-calendar"]["knownIssues"].append("这是中央日程，未核到Computing当前周期的独立截止日。")
    by_id["gz-timeline"]["knownIssues"].append("具体AI thrust的2027/28目录未成功读取；本目录只确认总入口，不推定每个thrust有名额。")
    by_id["cityu-jun-wang"]["knownIssues"].append("接收博士的标记没有年份，当前学年名额仍未知。")
    by_id["gz-hui-xiong"]["knownIssues"].append("招收文字没有注明入学年，不升级为当前周期有名额。")
    by_id["gz-lingjie-duan"]["knownIssues"].append("公告写2026和2027；不改写成2027/28已确认余位。")
    result.extend([
        {"id": "rgc-hkpfs-2027", "url": "https://www.ugc.edu.hk/eng/rgc/funding_opport/hkpfs/",
         "title": "Hong Kong PhD Fellowship Scheme", "checkedAt": BASE_SOURCE_DATE,
         "evidenceLevel": "official_funding_call_current_cycle", "scope": "HKPFS 2027/28初申请；只适用于博士",
         "claims": ["2027/28初申请截止2026-12-01香港时间中午12:00；仍需向所选大学递交博士正式申请。"],
         "knownIssues": ["同页奖学金金额标注2026/27，不作为2027/28金额使用。"]},
        {"id": "rgc-hkpfs-institutions", "url": "https://cerg1.ugc.edu.hk/hkpfs/institutions.html",
         "title": "Hong Kong PhD Fellowship Scheme — Participating Universities", "checkedAt": BASE_SOURCE_DATE,
         "evidenceLevel": "official_funding_participating_institutions", "scope": "八所香港参与大学；本目录仅包含其中五所",
         "claims": ["参与列表包含港大、港中文香港、港科大香港、港理工与港城大；深圳和广州机构没有列在该参与名单中。"],
         "knownIssues": ["不能从香港同名大学向深圳或广州继承资助资格。"]},
    ])
    return result


def build_programs(hk, ust, other):
    p = []
    hku_dates = [deadline("主轮截止", "2026-12-01", ["HKU-CENTRAL-PERIOD"], clock="23:59"),
        deadline("第一轮补录截止（看余位）", "2027-04-30", ["HKU-CENTRAL-PERIOD"], clock="23:59", route="补录"),
        deadline("第二轮补录截止（看余位）", "2027-08-31", ["HKU-CENTRAL-PERIOD"], clock="23:59", route="补录")]
    p.append(program("hku-cs-rpg", "hku", "计算机科学研究学位", ["MPhil", "PhD"], "CS / CDS；2027/28常规轮",
        "unknown", "常规轮是否须先取得导师同意，这次没有核实。不要把提前招生FAQ直接套过来。", ["HKU-PROGRAMMES"],
        "须走正式申请。当前所读常规资料没有写清最终审批委员会层级，不能当成导师一人决定。", ["HKU-PROGRAMMES"],
        hku_dates, ["HKU-PROGRAMMES", "HKU-CENTRAL-PERIOD"], "中央日期已核；导师要求按具体常规项目再确认。"))
    p.append(program("hku-cds-early-2027", "hku", "CDS提前招生（该轮已结束）", ["MPhil", "PhD"], "CDS 2027提前招生第二轮，非当前常规轮",
        "not_required", "提前轮FAQ说，申请前可以找老师讨论研究计划，不强制先取得导师同意。", ["HKU-EARLY-CONTACT-FAQ"],
        "短名单会安排面试；页面没有说明完整审批委员会组成。", ["HKU-EARLY-2027"],
        [deadline("第二轮已截止", "2026-08-31", ["HKU-EARLY-2027"], clock="23:59", route="提前招生")],
        ["HKU-EARLY-2027", "HKU-EARLY-CONTACT-FAQ"], "原文写2027入学，本目录与2027/28秋季对齐；明确截止日已过，遗留横幅不代表仍可申请。"))
    c = hk["programme_routes"][2]
    cuhk_dates = [deadline("研究院主轮截止", "2026-12-01", ["CUHK-CSE-PROGRAMME"]),
                  deadline("研究院补录截止（看余位）", "2027-03-31", ["CUHK-CSE-PROGRAMME"], route="补录")]
    for i, batch in enumerate(c["department_batches"], 1):
        cuhk_dates.append(deadline(f"系内第{i}面试批次申请截止（暂定）", batch["application_deadline_date"], ["CUHK-CSE-REGULAR-2027"], route="系内面试批次"))
    cuhk_dates.append(deadline("HKPFS学校完整申请截止", "2026-12-01", ["CUHK-CSE-PROGRAMME"], clock="23:59", degree="PhD", route="HKPFS学校申请"))
    p.append(program("cuhk-cse-rpg", "cuhk", "计算机科学与工程 MPhil/PhD", ["MPhil", "PhD"], "香港本部CSE；2027/28常规招生",
        "recommended", "准备申请时鼓励先联系；评审通过或获面试豁免后，还必须落实愿意指导的老师。这不是说申请前就必须拿到老师同意。", ["CUHK-CSE-REGULAR-2027"],
        "院系评审与导师接收是两道环节。老师的非正式接收意见不等于正式大学录取。", ["CUHK-CSE-REGULAR-2027"],
        cuhk_dates, ["CUHK-CSE-PROGRAMME", "CUHK-CSE-REGULAR-2027"], "研究院截止与系内面试批次不同；系内说HKPFS走首批，具体路线要再核，不挑最晚日期。"))
    for raw in ust["programs"]:
        ids = raw["sources"]
        if raw["institution"] == "HKUST":
            source = ids[0]
            dates = [deadline("秋季非本地申请截止", raw["deadline_chinese_mainland_nonlocal"], [source]),
                     deadline("秋季本地申请截止", raw["deadline_local"], [source]),
                     deadline("2027春季非本地申请截止", "2026-11-01", [source], cycle="2026/27 Spring"),
                     deadline("HKPFS学校完整申请截止", "2026-12-01", [source], clock="23:59", degree="PhD", route="HKPFS学校申请")]
            name = "计算机科学与工程" if "cse" in raw["id"] else "电子与计算机工程"
            p.append(program(raw["id"], "hkust", name, raw["degrees"], "香港校区；2027/28秋季；本地与非本地分开",
                "unknown", "工学院FAQ通常不要求事先口头同意，并建议提交后交流；本项目独立要求尚未核清，不能直接视为无须联系。", ["hk-engineering-faq"],
                "申请由教师/项目审核，正式结果经学校发出；本次未核实院系委员会的具体组成。", ids,
                dates, ids, "使用工学院通用指引时保留院系差异；春季截止不能替代秋季截止。"))
        elif raw["id"] == "hkust-gz-rbm":
            p.append(program(raw["id"], "hkustgz", "红鸟硕士 MPhil (General)", ["MPhil"], "广州；红鸟硕士2027/28秋季",
                "not_required", "该项目不要求申请前联系老师；先入学探索，再进行导师/学域双向选择。", ["gz-redbird"],
                "通过大学统一申请，由选拔与面试委员会审阅；不是先拿某位老师承诺才能申请。", ["gz-redbird"],
                [deadline("本轮截止", "2027-03-01", ["gz-redbird"], clock="23:59")], ids, "仅红鸟硕士规则，不代表广州所有博士或学域。"))
        else:
            p.append(program(raw["id"], "hkustgz", "博士申请总入口（须再选具体项目）", ["PhD"], "广州；2027/28秋季；总入口而非每个学域名额确认",
                "unknown", "总FAQ提供研究方向与教师检索方法，没有证明所有博士项目都须先取得导师同意。按所选学域再核实。", ["gz-central-faq"],
                "正式结果经学校OAS；具体AI学域的最终委员会组成，本次未核清。", ["gz-central-faq"],
                [deadline("中国籍申请截止", "2027-07-15", ["gz-timeline"], clock="23:59", degree="PhD"),
                 deadline("国际申请截止", "2027-06-15", ["gz-timeline"], clock="23:59", degree="PhD"),
                 deadline("春季中国籍申请截止", "2026-12-25", ["gz-timeline"], clock="23:59", degree="PhD", cycle="2026/27 Spring"),
                 deadline("春季国际申请截止", "2026-12-04", ["gz-timeline"], clock="23:59", degree="PhD", cycle="2026/27 Spring")],
                ids, "AI学域通用页已核，仍未确认2027/28具体余位；中央总截止不代表每个学域或导师都有名额。"))
    mapping = {"polyu-hong-kong": "polyu", "cityu-hong-kong": "cityu", "cuhk-shenzhen": "cuhksz"}
    for inst in other["institutions"]:
        uid = mapping[inst["id"]]
        for raw in inst["programmes"]:
            if uid == "polyu":
                dates = [deadline("中央一般申请截止", "2027-05-31", ["polyu-calendar"]),
                         deadline("HKPFS学校完整申请截止", "2026-12-01", ["polyu-calendar"], clock="23:59", degree="PhD", route="HKPFS学校申请")]
                status, text, contacts = "recommended", inst["supervisor_process"]["copy_zh"], ["polyu-faq"]
                name = "计算学研究学位"
                note = "中央FAQ与日期已核；Computing当前周期独立截止和额外要求仍待核。"
            elif uid == "cityu":
                dates = [deadline("一般主轮截止", "2026-12-01", ["cityu-steps"], clock="23:59")]
                is_cs = raw["id"] == "cityu-cs-rpg"
                status = "unknown" if is_cs else "recommended"
                text = "本次CS招生页没有说明申请前导师同意要求；通用建议及EE规则不能代替CS要求。" if is_cs else "仅EE普通轮：鼓励先联系，但申请前联系不是强制。"
                contacts = ["cityu-cs"] if is_cs else ["cityu-ee"]
                name = "计算机科学研究学位" if is_cs else "电机工程博士申请路线"
                note = "中央主域曾403；用可读官方步骤与院系页核对，院系独立日程仍需确认。"
            else:
                dates = [deadline("CIE秋季截止", "2027-05-31", ["cuhksz-cie"]),
                         deadline("CIE旧春季已截止", "2026-10-15", ["cuhksz-cie"], route="春季申请", cycle="2026/27 Spring")]
                status, text, contacts = "recommended", inst["supervisor_process"]["copy_zh"], ["cuhksz-cie"]
                name, note = "计算机与信息工程", "深圳独立项目，不能沿用香港本部HKPFS资格；日期未写时刻，不补23:59。"
            ids = list(dict.fromkeys(raw["source_ids"] + contacts))
            p.append(program(raw["id"], uid, name, raw["degrees"], f"{inst['display_name']}；{raw['unit']}；2027/28所读范围",
                status, text, contacts, inst["supervisor_process"]["formal_offer"], inst["supervisor_process"]["source_ids"],
                dates, ids, note))
    return p


def build_faculty(hk, ust, other, sources):
    by_id = {s["id"]: s for s in sources}
    result = []
    for raw in hk["faculty"]:
        uid = "hku" if raw["university"] == "HKU" else "cuhk"
        ids = raw["source_ids"]
        result.append({"id": raw["id"], "universityId": uid, "name": raw["name"], "department": raw["unit"],
            "topics": topics(raw["research_keywords_zh"]), "summary": "、".join(raw["research_keywords_zh"]) + "。方向已核，当前招生名额未知。",
            "researchKeywords": raw["research_keywords_zh"], "keywordSourceIds": [ids[0]],
            "profileUrl": by_id[ids[0]]["url"], "sourceIds": ids,
            "availability": {"state": "unknown", "text": "未核到明确当前学年的招生名额；研究方向和职务不代表有空位。", "cycle": None, "sourceIds": ids}})
    for raw in ust["faculty_candidates"]:
        ids = raw["sources"]
        advertised = raw["id"] == "lingjie-duan"
        result.append({"id": raw["id"], "universityId": "hkust" if raw["institution"] == "HKUST" else "hkustgz",
            "name": raw["name"], "department": "A2E实验室；具体申请学域需另行确认" if advertised else raw["unit"], "topics": topics(raw["fit_keywords"]),
            "summary": "主页提到的方向包括：" + "、".join(topics(raw["fit_keywords"])) + "。可以先读主页了解，是否招人还需要另外确认。",
            "researchKeywords": raw["fit_keywords"], "keywordSourceIds": [ids[0]],
            "profileUrl": by_id[ids[0]]["url"], "sourceIds": ids,
            "availability": {"state": "advertised" if advertised else "unknown",
                "text": "公告公开征集2026、2027申请；不代表仍有余位，也不改写为2027/28已确认。" if advertised else "没有核实当前学年的可用名额；未注明年份的招收文字仍保留未知。",
                "cycle": "2026 / 2027（公告原用语）" if advertised else None, "sourceIds": ids}})
    mapping = {"polyu-hong-kong": "polyu", "cityu-hong-kong": "cityu", "cuhk-shenzhen": "cuhksz"}
    for inst in other["institutions"]:
        for raw in inst["faculty"]:
            result.append({"id": raw["source_ids"][0], "universityId": mapping[inst["id"]],
                "name": raw["name_en"] + " / " + raw["name_zh"], "department": raw["affiliation_verified"],
                "topics": topics(raw["keywords_zh"]), "summary": "、".join(raw["keywords_zh"]) + "。" + raw["copy_zh"],
                "researchKeywords": raw["keywords_zh"], "keywordSourceIds": [raw["source_ids"][0]],
                "profileUrl": raw["profile_url"], "sourceIds": raw["source_ids"],
                "availability": {"state": "unknown", "text": raw["copy_zh"], "cycle": None, "sourceIds": raw["source_ids"]}})
    return result


def build_catalog():
    hk, ust, other = [load(name) for name in ("hku-cuhk.json", "hkust.json", "polyu-cityu-cuhksz.json")]
    cityu_rpg = load("cityu-rpg-admissions-20261201.json")
    sources = normalize_sources((hk, ust, other)) + cityu_rpg["sources"]
    extra = load("faculty-expansion-20261026.json")
    extra_terms = {"polyu-wenhua-chen": ["高级控制", "自主飞行器", "传感融合", "计算机视觉"],
                   "cuhksz-xiaoqiang-ji": ["智能控制系统", "具身智能", "控制理论与AI"]}
    for f in extra["faculty"]:
        f["researchKeywords"] = extra_terms[f["id"]]
        f["keywordSourceIds"] = [f["sourceIds"][0]]
    catalog = {"schemaVersion": 1, "checkedDate": CHECKED, "cycle": CYCLE,
        "universities": UNIVERSITIES, "programs": build_programs(hk, ust, other) + extra["programs"],
        "faculty": build_faculty(hk, ust, other, sources) + extra["faculty"], "sources": sources + extra["sources"],
        "funding": [{"id": "hkpfs-2027", "title": "香港博士研究生奖学金计划：RGC初申请",
            "universities": ["hku", "cuhk", "hkust", "polyu", "cityu"], "degree": "PhD", "cycle": CYCLE,
            "deadline": "2026-12-01T12:00:00+08:00", "sourceIds": ["rgc-hkpfs-2027", "rgc-hkpfs-institutions"],
            "note": "这是RGC初申请，不代替大学正式申请。仅适用于参与大学的博士；不向深圳或广州继承。原页金额属于2026/27，本目录不转作2027/28金额。"}]}
    requirements = load("requirements-20261026.json")
    catalog["sources"].extend(requirements["sources"])
    source_by_id = {s["id"]: s for s in catalog["sources"]}
    for sid, updates in requirements["sourceUpdates"].items():
        source_by_id[sid]["claims"].extend(updates["claims"])
    program_by_id = {p["id"]: p for p in catalog["programs"]}
    for pid, items in requirements["programRequirements"].items():
        program_by_id[pid].setdefault("requirements", []).extend(items)
    for group in requirements["sharedRequirements"]:
        for pid in group["programIds"]:
            items = [{**item, "sourceIds": [group["sourceByProgram"][pid]]} for item in group["items"]]
            program_by_id[pid].setdefault("requirements", []).extend(items)
    costs = load("costs-cie-20261026.json")
    catalog["sources"].extend(costs["sources"])
    for sid, updates in costs["sourceUpdates"].items():
        source_by_id[sid]["claims"].extend(updates["claims"])
    for pid, items in costs["programRequirements"].items():
        program_by_id[pid].setdefault("requirements", []).extend(items)
    for pid, items in costs["programFinances"].items():
        program_by_id[pid]["finances"] = items
    for p in catalog["programs"]:
        items = p.get("requirements", []) + p.get("finances", [])
        p["sourceIds"] = list(dict.fromkeys(p["sourceIds"] + [sid for item in items for sid in item["sourceIds"]]))
    wide = load("faculty-wide-20261026.json")
    catalog["sources"].extend(wide["sources"])
    catalog["faculty"].extend(wide["faculty"])
    catalog["directories"] = wide["directories"]
    extended = load("faculty-math-finance-20261026.json")
    catalog["sources"].extend(extended["sources"])
    catalog["faculty"].extend(extended["faculty"])
    catalog["directories"].extend(extended["directories"])
    quantitative = load("quantitative-programmes-20261026.json")
    catalog["directApplicationRoutes"] = quantitative["directApplicationRoutes"]
    catalog["sources"].extend(quantitative["sources"])
    catalog["programs"].extend(quantitative["programs"])
    census = load("hkust-cse-census-20261026.json")
    catalog["sources"].extend(census["sources"])
    faculty_by_id = {f["id"]: f for f in catalog["faculty"]}
    for row in census["faculty"]:
        if row["id"] in faculty_by_id:
            faculty_by_id[row["id"]].update(row)
        else:
            catalog["faculty"].append(row)
    catalog["directories"].append(census["directory"])
    academic_map = load("university-academic-map-20261026.json")
    catalog["sources"].extend(academic_map["sources"])
    catalog["academicCoverage"] = academic_map["universities"]
    reviewed = load("reviewed-directory-profiles-20261026.json")
    catalog["sources"].extend(reviewed["sources"])
    catalog["faculty"].extend(reviewed["faculty"])
    by_id = {f["id"]: f for f in catalog["faculty"]}
    for update in reviewed["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        for field in ("academicUnitIds", "directoryRole", "identityNote", "reviewedProfileUrl"):
            old[field] = update[field]
        for link in old.get("extraLinks", []):
            if link["url"] == update["reviewedProfileUrl"]:
                link.update(bodyStatus="body_read", sourceId=update["sourceIds"][0])
    reviews = {r["url"]: r for r in reviewed["profileReviews"]}
    for overview in catalog["academicCoverage"]:
        for unit in overview["units"]:
            for entry in unit["staffEntries"]:
                for lead in entry.get("profileLeads", []):
                    review = reviews[lead["url"]]
                    lead.update(profileBodyStatus=review["profileBodyStatus"], bodySha256=review["bodySha256"],
                                researchReviewStatus=review["researchReviewStatus"], facultyId=review["facultyId"])
    entry_progress = load("academic-entry-progress-20261026.json")
    catalog["sources"].extend(entry_progress["sources"])
    entry_by_url = {row["url"]: row for row in entry_progress["entries"]}
    catalog["academicEntryProgress"] = entry_progress["counts"]
    for overview in catalog["academicCoverage"]:
        for unit in overview["units"]:
            for child in unit["children"]:
                row = entry_by_url.get((child.get("url") or "").split("#", 1)[0])
                if row:
                    child.update(entryBodyStatus=row["bodyStatus"], sourceIds=row["sourceIds"],
                                 bodySha256=row["bodySha256"], retrievedUrl=row["retrievedUrl"],
                                 staffRoutes=row["staffRoutes"], failure=row["failure"])
    cityu = load("cityu-ds-reviewed-20261026.json")
    catalog["sources"].extend(cityu["sources"])
    catalog["faculty"].extend(cityu["faculty"])
    for update in cityu["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        old.update(directoryRole=update["directoryRole"], identityNote=update["identityNote"])
    directory = next(d for d in catalog["directories"] if d["id"] == cityu["directoryUpdate"]["id"])
    directory["sourceIds"].extend(cityu["directoryUpdate"]["sourceIds"])
    cityu_ds_categories = load("cityu-ds-staff-categories-20261118.json")
    catalog["sources"].extend(cityu_ds_categories["sources"])
    directory["sourceIds"].extend(source["id"] for source in cityu_ds_categories["sources"])
    directory["coverageNotes"] = cityu_ds_categories["coverageNotes"]
    sai = load("cuhksz-sai-census-20261027.json")
    catalog["sources"].extend(sai["sources"])
    catalog["faculty"].extend(sai["faculty"])
    for update in sai["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        old.update(directoryRole=update["directoryRole"], identityNote=update["identityNote"], availability=update["availability"])
        old["extraLinks"] = list({link["url"]: link for link in old.get("extraLinks", []) + update["extraLinks"]}.values())
    directory = next(d for d in catalog["directories"] if d["id"] == sai["directoryUpdate"]["id"])
    directory["sourceIds"].extend(sai["directoryUpdate"]["sourceIds"])
    directory.update({key: value for key, value in sai["directoryUpdate"].items() if key not in {"id", "sourceIds"}})
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cuhksz-8")
    unit["staffEntries"].extend(sai["staffEntries"])
    update = sai["programUpdate"]
    programme = next(p for p in catalog["programs"] if p["id"] == update["id"])
    programme["sourceIds"].extend(update["sourceIds"])
    programme["requirements"].extend(update["requirements"])
    programme.setdefault("finances", []).extend(update["finances"])
    programme["evidenceNote"] = update["evidenceNote"]
    programme["contact"]["sourceIds"].append(update["applicationSourceId"])
    for entry_deadline in programme["deadlines"]:
        entry_deadline["sourceIds"].append(update["applicationSourceId"])
    gz = load("hkustgz-function-census-20261027.json")
    catalog["sources"].extend(gz["sources"])
    catalog["faculty"].extend(gz["faculty"])
    for update in gz["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        for field in ("directoryRole", "identityNote", "reviewedProfileUrl", "department"):
            old[field] = update[field]
    catalog["directories"].append(gz["directory"])
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hkustgz-1")
    unit["staffEntries"].extend(gz["staffEntries"])
    gz_programmes = load("hkustgz-function-programmes-20261027.json")
    catalog["sources"].extend(gz_programmes["sources"])
    catalog["programs"].extend(gz_programmes["programs"])
    cse = load("cuhk-cse-census-20261027.json")
    catalog["sources"].extend(cse["sources"])
    catalog["faculty"].extend(cse["faculty"])
    for update in cse["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        old.update(directoryRole=update["directoryRole"], identityNote=update["identityNote"])
        old["extraLinks"] = list({link["url"]: link for link in old.get("extraLinks", []) + update["extraLinks"]}.values())
    directory = next(d for d in catalog["directories"] if d["id"] == cse["directoryUpdate"]["id"])
    directory["sourceIds"].extend(cse["directoryUpdate"]["sourceIds"])
    directory.update({k: v for k, v in cse["directoryUpdate"].items() if k not in {"id", "sourceIds"}})
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cuhk-4")
    unit["staffEntries"].extend(cse["staffEntries"])
    hku = load("hku-cds-census-20261027.json")
    catalog["sources"].extend(hku["sources"])
    catalog["faculty"].extend(hku["faculty"])
    for update in hku["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        for field in ("directoryRole", "identityNote", "reviewedProfileUrl", "department", "summary", "applicationNotes"):
            old[field] = update[field]
        old["extraLinks"] = list({link["url"]: link for link in old.get("extraLinks", []) + update["extraLinks"]}.values())
    directory = next(d for d in catalog["directories"] if d["id"] == hku["directoryUpdate"]["id"])
    directory["sourceIds"].extend(hku["directoryUpdate"]["sourceIds"])
    directory.update({k: v for k, v in hku["directoryUpdate"].items() if k not in {"id", "sourceIds"}})
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hku-6")
    unit["staffEntries"].extend(hku["staffEntries"])
    catalog["programs"].extend(hku["programmes"])
    polyu = load("polyu-fcms-census-20261027.json")
    catalog["sources"].extend(polyu["sources"])
    catalog["faculty"].extend(polyu["faculty"])
    for update in polyu["facultyUpdates"]:
        old = by_id[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords", "topics", "directorySourceIds", "academicUnitIds"):
            old[field] = list(dict.fromkeys(old.get(field, []) + update[field]))
        for field in ("directoryRole", "identityNote", "reviewedProfileUrl", "department", "summary", "applicationNotes"):
            if field in update:
                old[field] = update[field]
        old["extraLinks"] = list({(link["url"], link["parentSourceId"]): link for link in old.get("extraLinks", []) + update["extraLinks"]}.values())
    for update in polyu["directoryUpdates"]:
        directory = next((d for d in catalog["directories"] if d["id"] == update["id"]), None)
        if directory is None:
            catalog["directories"].append(update)
        else:
            directory["sourceIds"].extend(update["sourceIds"])
            directory.update({k: v for k, v in update.items() if k not in {"id", "sourceIds"}})
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "polyu-2")
    unit["staffEntries"].extend(polyu["staffEntries"])
    catalog["programs"].extend(polyu["programmes"])
    for update in polyu["programmeUpdates"]:
        old = next(p for p in catalog["programs"] if p["id"] == update["id"])
        old.update(update)
    cbe = load("hkust-cbe-census-20261027.json")
    catalog["sources"].extend(cbe["sources"])
    catalog["faculty"].extend(cbe["faculty"])
    for update in cbe["facultyUpdates"]:
        previous = by_id[update["id"]]
        previous.update(update)
    catalog["directories"].extend(cbe["directories"])
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hkust-2")
    unit["staffEntries"].extend(cbe["staffEntries"])
    catalog["programs"].extend(cbe["programmes"])
    dao = load("cityu-dao-census-20261028.json")
    catalog["sources"].extend(dao["sources"])
    catalog["faculty"].extend(dao["faculty"])
    catalog["directories"].extend(dao["directories"])
    for filename in ("cityu-ds-affiliates-20261118.json", "cityu-ds-more-affiliates-20261118.json",
                     "cityu-ds-systems-affiliations-20261118.json", "cityu-ds-research-faculty-20261118.json"):
        ds_staff = load(filename)
        catalog["sources"].extend(ds_staff["sources"])
        catalog["faculty"].extend(ds_staff["faculty"])
        for update in ds_staff["existingUpdates"]:
            person = next(row for row in dao["faculty"] if row["id"] == update["id"])
            for field in ("sourceIds", "directorySourceIds", "academicUnitIds"):
                person[field] = list(dict.fromkeys(person[field] + update[field]))
            person["identityNote"] = update["identityNote"]
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cityu-2")
    unit["staffEntries"].extend(dao["staffEntries"])
    sme = load("cuhksz-sme-census-20261028.json")
    catalog["sources"].extend(sme["sources"])
    catalog["faculty"].extend(sme["faculty"])
    catalog["directories"].extend(sme["directories"])
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cuhksz-1")
    unit["staffEntries"].extend(sme["staffEntries"])
    catalog["programs"].extend(sme["programmes"])
    imba = load("cuhksz-sme-imba-admissions-20261124.json")
    catalog["sources"].extend(imba["sources"])
    catalog["programs"].extend(imba["programmes"])
    dase = load("hku-dase-census-20261028.json")
    catalog["sources"].extend(dase["sources"])
    catalog["faculty"].extend(dase["faculty"])
    catalog["directories"].extend(dase["directories"])
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hku-6")
    unit["staffEntries"].extend(dase["staffEntries"])
    catalog["programs"].extend(dase["programmes"])
    seem = load("cuhk-seem-census-20261028.json")
    catalog["sources"].extend(seem["sources"])
    catalog["faculty"].extend(seem["faculty"])
    catalog["directories"].extend(seem["directories"])
    unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cuhk-4")
    unit["staffEntries"].extend(seem["staffEntries"])
    catalog["programs"].extend(seem["programmes"])
    physics = load("hkust-physics-census-20261028.json")
    catalog["sources"].extend(physics["sources"])
    catalog["faculty"].extend(physics["faculty"])
    catalog["directories"].extend(physics["directories"])
    catalog["programs"].extend(physics["programmes"])
    science_unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hkust-1")
    science_unit["staffEntries"].extend(physics["staffEntries"])
    science_unit["children"].extend(physics["unitChildren"])
    mathematics = load("hkust-math-census-20261028.json")
    catalog["sources"].extend(mathematics["sources"])
    catalog["faculty"].extend(mathematics["faculty"])
    catalog["directories"].extend(mathematics["directories"])
    science_unit["staffEntries"].extend(mathematics["staffEntries"])
    bme = load("cuhk-bme-census-20261028.json")
    catalog["sources"].extend(bme["sources"])
    catalog["faculty"].extend(bme["faculty"])
    catalog["directories"].extend(bme["directories"])
    catalog["programs"].extend(bme["programmes"])
    engineering_unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cuhk-4")
    engineering_unit["staffEntries"].extend(bme["staffEntries"])
    chemistry = load("hkust-chemistry-census-20261028.json")
    catalog["sources"].extend(chemistry["sources"])
    catalog["faculty"].extend(chemistry["faculty"])
    catalog["directories"].extend(chemistry["directories"])
    catalog["programs"].extend(chemistry["programmes"])
    science_unit["staffEntries"].extend(chemistry["staffEntries"])
    mechanical = load("hku-mechanical-census-20261029.json")
    catalog["sources"].extend(mechanical["sources"])
    catalog["faculty"].extend(mechanical["faculty"])
    catalog["directories"].extend(mechanical["directories"])
    catalog["programs"].extend(mechanical["programmes"])
    hku_engineering = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "hku-6")
    hku_engineering["staffEntries"].extend(mechanical["staffEntries"])
    cityu_ee = load("cityu-ee-census-20261029.json")
    catalog["sources"].extend(cityu_ee["sources"])
    catalog["faculty"].extend(cityu_ee["faculty"])
    catalog["directories"].extend(cityu_ee["directories"])
    catalog["programs"].extend(cityu_ee["programmes"])
    polyu_cee = load("polyu-cee-census-20261029.json")
    catalog["sources"].extend(polyu_cee["sources"])
    catalog["faculty"].extend(polyu_cee["faculty"])
    catalog["directories"].extend(polyu_cee["directories"])
    catalog["programs"].extend(polyu_cee["programmes"])
    construction = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "polyu-3")
    construction["staffEntries"].extend(polyu_cee["staffEntries"])
    cityu_engineering = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == "cityu-4")
    cityu_engineering["staffEntries"].extend(cityu_ee["staffEntries"])
    college_review = load("college-priority-20261029.json")
    catalog["sources"].extend(college_review["sources"])
    for review in college_review["reviews"]:
        overview = next(m for m in catalog["academicCoverage"] if m["universityId"] == review["universityId"])
        overview["listReview"] = review
        overview["note"] = review["scopeNote"]
        overview["sourceIds"] = review["sourceIds"]
        if review.get("reportedCounts"):
            overview["reportedCounts"] = review["reportedCounts"]
    child_inventory = load("child-unit-inventory-20261029.json")
    catalog["sources"].extend(child_inventory["sources"])
    for reviewed in child_inventory["units"]:
        unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == reviewed["unitId"])
        unit["children"] = reviewed["children"]
        unit["childInventoryReview"] = {key: reviewed[key] for key in ("checkedAt", "sourceIds", "summary")}
        unit["childInventoryReview"].update(status="observed_parent_list_matched", observedChildren=len(reviewed["children"]), facultyComplete=False)
        unit["relatedTeachingEntries"] = reviewed["relatedEntries"]
    deferred_organization_sources = []
    for organization_path in ("organization-scope-20261029.json", "stem-college-structure-20261029.json", "college-batch-hierarchy-20261029.json", "scope-clarifications-20261102.json", "college-deep-scope-20261102.json", "college-models-20261104.json", "law-business-organization-20261105.json", "science-interdisciplinary-scopes-20261105.json", "college-links-programmes-20261105.json", "cuhksz-med-organization-routes-20261109.json"):
        organization = load(organization_path)
        if organization.get("appendSourcesAfterExisting"):
            deferred_organization_sources.extend(organization["sources"])
        else:
            catalog["sources"].extend(organization["sources"])
        reused_ids = set(organization.get("reusedSourceIds", []))
        organization_sources = {s["id"]: s for s in catalog["sources"] if s["id"] in reused_ids}
        assert set(organization_sources) == reused_ids, "Reused structure sources must already exist"
        organization_sources.update({s["id"]: s for s in organization["sources"]})
        for reviewed in organization["units"]:
            unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == reviewed["unitId"])
            entry_source = organization_sources[reviewed["entrySourceId"]]
            if reviewed.get("updateEntry", True):
                if unit.get("accessNote"):
                    unit["previousAccessNote"] = {"checkedAt": load("university-academic-map-20261026.json")["checkedAt"], "text": unit["accessNote"]}
                    unit["accessNote"] = reviewed["organizationReview"]["checkedAt"] + "已读到本次入口正文；2026-10-26的读取问题另作历史保留，不代表本次仍读取失败。"
                unit.update(entryBodyStatus="body_read", sourceIds=list(dict.fromkeys(unit["sourceIds"] + [entry_source["id"]])),
                            url=entry_source["url"], readMethod="anonymous_HTTP", bodySha256=reviewed["entryBodySha256"], retrievedUrl=reviewed["retrievedUrl"])
            if reviewed.get("appendPriorReview"):
                unit.setdefault("organizationReviewHistory", []).append(unit["organizationReview"])
            if reviewed.get("preservePriorReview"):
                unit["priorOrganizationReview"] = unit["organizationReview"]
            unit.update(organizationReview=reviewed["organizationReview"], relatedNavigationGroups=reviewed["navigationGroups"])
            if "reviewedNavigation" in reviewed:
                unit["reviewedNavigation"] = reviewed["reviewedNavigation"]
            if "children" in reviewed:
                unit["children"] = reviewed["children"]
            for entry in reviewed.get("staffEntries", []):
                if not any(old["url"] == entry["url"] for old in unit["staffEntries"]):
                    unit["staffEntries"].append(entry)
    access = load("entry-access-review-20261027.json")
    failed = {row["url"]: row for row in access["entries"]}
    corrected_sources = {sid for row in access["entries"] for sid in row["sourceIds"]}
    for source in catalog["sources"]:
        if source["id"] in corrected_sources:
            assert source["bodySha256"] == access["responseSha256"]
            source.update(evidenceLevel="official_entry_access_failed", title="未读到正文 · " + source["title"],
                          scope=access["failure"], claims=[access["failure"]], responseKind="access_challenge",
                          classificationReviewedAt=access["reviewedAt"])
            source["knownIssues"].append("原核查日期保留；2026-10-27根据已存响应摘要纠正分类，不是重新核实院系正文。")
    for overview in catalog["academicCoverage"]:
        for unit in overview["units"]:
            for child in unit["children"]:
                if child.get("url") in failed:
                    assert child["bodySha256"] == access["responseSha256"]
                    child.update(entryBodyStatus="access_failed", responseKind="access_challenge", failure=access["failure"],
                                 classificationReviewedAt=access["reviewedAt"])
    catalog["academicEntryProgress"].update(childBodiesRead=entry_progress["counts"]["childBodiesRead"]-len(failed),
                                          childFailures=entry_progress["counts"]["childFailures"]+len(failed),
                                          knownAccessChallenges=len(failed))
    for supplied_path in ("provided-college-entries-20261104.json", "law-business-organization-20261105.json"):
        for supplied in load(supplied_path)["entries"]:
            unit = next(u for m in catalog["academicCoverage"] for u in m["units"] if u["id"] == supplied["unitId"])
            child = next(c for c in unit["children"] if c["name"] == supplied["childName"])
            entries = child.setdefault("providedEntries", [])
            assert not any(e["url"] == supplied["entry"]["url"] for e in entries), "Duplicate supplied entrance"
            entries.append(supplied["entry"])
    institutional = load("institution-references-20261104.json")
    catalog["sources"].extend(institutional["sources"])
    for reference in institutional["references"]:
        overview = next(m for m in catalog["academicCoverage"] if m["universityId"] == reference["universityId"])
        overview.setdefault("institutionalReferences", []).append(reference)
    followups = load("unit-entry-followups-20261104.json")
    catalog["sources"].extend(followups["sources"])
    catalog["academicEntryFollowups"] = followups["entries"]
    catalog["sources"].extend(deferred_organization_sources)
    science_queue = load("hku-science-unit-queue-20261105.json")
    catalog["sources"].extend(science_queue["sources"])
    catalog["academicEntryFollowups"].extend(science_queue["entries"])
    catalog["directories"].extend(science_queue["directories"])
    cuhk_science = load("cuhk-science-unit-entrances-20261105.json")
    catalog["sources"].extend(cuhk_science["sources"])
    catalog["academicEntryFollowups"].extend(cuhk_science["entries"])
    stem_queue = load("stem-unit-queue-20261105.json")
    catalog["sources"].extend(stem_queue["sources"])
    catalog["academicEntryFollowups"].extend(stem_queue["entries"])
    catalog["academicUnitNotes"] = stem_queue["academicUnitNotes"]
    architecture = load("hku-architecture-unit-entrances-20261105.json")
    catalog["sources"].extend(architecture["sources"])
    catalog["academicEntryFollowups"].extend(architecture["entries"])
    ais = load("hkust-ais-unit-entrances-20261105.json")
    catalog["sources"].extend(ais["sources"])
    catalog["academicEntryFollowups"].extend(ais["entries"])
    medicine_and_environment = load("cuhk-medicine-envr-entrances-20261106.json")
    catalog["sources"].extend(medicine_and_environment["sources"])
    catalog["academicEntryFollowups"].extend(medicine_and_environment["entries"])
    catalog["academicChildDocuments"] = [medicine_and_environment["childDocument"]]
    structures = load("medicine-environment-structure-20261106.json")
    catalog["sources"].extend(structures["sources"])
    catalog["academicChildDocuments"].extend(structures["documents"])
    polyu_september = load("polyu-sept-2027-programmes-20261106.json")
    catalog["sources"].extend(polyu_september["sources"])
    catalog["programs"].extend(polyu_september["programmes"])
    hku_materials = load("hku-materials-energy-20261106.json")
    catalog["sources"].extend(hku_materials["sources"])
    catalog["academicChildDocuments"].extend(hku_materials["documents"])
    mse_staff = load("hku-mse-staff-directory-20261118.json")
    catalog["sources"].extend(mse_staff["sources"])
    catalog["faculty"].extend(mse_staff["faculty"])
    mse_directory = mse_staff["directory"]
    catalog["directories"].append(mse_directory)
    mse_root = next(row for row in catalog["academicEntryFollowups"] if row["url"] == mse_staff["rootUrl"])
    mse_entry = next(row for row in mse_root["nextEntries"] if row["url"] == mse_directory["url"])
    mse_entry.update(bodyStatus="body_read", sourceIds=mse_directory["sourceIds"], directoryId=mse_directory["id"])
    polyu_science = load("polyu-science-sept-2027-20261106.json")
    catalog["sources"].extend(polyu_science["sources"])
    catalog["programs"].extend(polyu_science["programmes"])
    for name in ("cuhk-zhizhen-establishment-20261106.json", "cuhk-zhizhen-admissions-scope-20261118.json",
                 "hkust-medicine-scope-20261106.json", "hkustgz-cft-establishment-20261106.json",
                 "polyu-cmi-leads-20261128.json"):
        scope = load(name)
        catalog["sources"].extend(scope["sources"])
        unit = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == scope["unitId"])
        previous_review = unit["organizationReview"]
        source_ids = previous_review["sourceIds"] + scope.get("organizationSourceIds", [source["id"] for source in scope["sources"]])
        catalog["faculty"].extend(scope.get("faculty", []))
        if "organizationUpdate" in scope:
            unit.setdefault("organizationReviewHistory", []).append(previous_review)
            unit["organizationReview"] = dict(scope["organizationUpdate"], sourceIds=source_ids)
            unit["children"].extend(scope["children"])
        else:
            previous_review["sourceIds"] = source_ids
        unit.setdefault("reviewedNavigation", []).extend(scope["reviewedNavigation"])
        unit["staffEntries"].extend(scope.get("staffEntries", []))
    cityu_report = load("cityu-annual-report-scope-20261106.json")
    catalog["sources"].extend(cityu_report["sources"])
    cityu_overview = next(row for row in catalog["academicCoverage"] if row["universityId"] == "cityu")
    cityu_overview.setdefault("institutionalReferences", []).extend(cityu_report["references"])
    cityu_central = load("cityu-central-academic-list-20261202.json")
    catalog["sources"].extend(cityu_central["sources"])
    cityu_overview["centralListReview"] = cityu_central["centralList"]
    cityu_bme = load("cityu-bme-faculty-20261202.json")
    for field in ("sources", "faculty", "directories"):
        catalog[field].extend(cityu_bme[field])
    cityu_cbm = next(unit for unit in cityu_overview["units"] if unit["id"] == "cityu-1")
    add_cityu_college_entrances(catalog, cityu_overview, load("cityu-cbm-entrances-20261203.json"))
    computing_entrances = load("cityu-computing-entrances-20261203.json")
    add_cityu_college_entrances(catalog, cityu_overview, computing_entrances)
    for filename in ("cityu-engineering-science-entrances-20261203.json",
                     "cityu-business-class-entrances-20261203.json"):
        for college_entrances in load(filename):
            add_cityu_college_entrances(catalog, cityu_overview, college_entrances)
    jcc_entrances = load("cityu-jcc-research-entrances-20261203.json")
    add_cityu_college_entrances(catalog, cityu_overview, jcc_entrances)
    standalone_entrances = load("cityu-standalone-academic-entrances-20261203.json")
    catalog["sources"].extend(standalone_entrances["sources"])
    standalone_sources = {source["id"]: source for source in standalone_entrances["sources"]}
    standalone_units = (
        ("cityu-8", "cityu-scm-home", "创意媒体学院博士", "cityu-scm-phd",
         "查看意向导师的同意要求和各申请方向的材料。"),
        ("cityu-9", "cityu-see-home", None, None, None),
        ("cityu-10", "cityu-law-home", "法律学院 MPhil 与 PhD", "cityu-law-degree",
         "查看研究计划、学院英语要求及 2027 入学时间。"),
        ("cityu-gs", "cityu-sgs-home", None, None, None),
        ("cityu-innovation", "cityu-innovation-home", "常规博士申请中的创新博士选项", "cityu-innovation-phd",
         "申请常规博士时选择创新博士选项，在读博士可按 CAI01 办理。"),
    )
    for uid, home_key, label, next_key, scope_note in standalone_units:
        unit = next(item for item in cityu_overview["units"] if item["id"] == uid)
        source = standalone_sources[home_key + "-20261203"]
        assert unit["url"] == source["originalUrl"] and not unit["children"]
        unit.update(url=source["url"], entryBodyStatus="body_read", readMethod=source["readMethod"])
        unit.pop("accessNote", None)
        unit["sourceIds"].append(source["id"])
        if next_key:
            next_source = standalone_sources[next_key + "-20261203"]
            assert next_source["url"] in source["discoveredLinks"]
            unit["organizationReview"] = dict(
                status="not_listed_in_reviewed_pages", checkedAt=source["checkedAt"],
                sourceIds=[source["id"], next_source["id"]], summary=source["claims"][0],
                organizationComplete=False, facultyComplete=False,
            )
            unit["reviewedNavigation"] = [dict(
                kind="research_admission_notice", label=label, sourceId=next_source["id"], scope=scope_note,
            )]
        if uid in {"cityu-8", "cityu-9", "cityu-10"}:
            unit["staffEntries"].append(dict(
                label="学院人员入口", url=source["discoveredLinks"][0], entryBodyStatus="not_read",
                sourceIds=[source["id"]], enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[],
            ))
        if uid == "cityu-gs":
            unit["relatedNavigationGroups"] = [dict(
                kind="research_degree_navigation", title="校级研究学位申请",
                note="研究生院提供校级要求和申请系统。学系另列的材料和联系要求请按项目核对。",
                sourceIds=[source["id"]],
                entries=[dict(name=label, kind="research_degree_navigation", url=url,
                              sourceIds=[source["id"]], entryBodyStatus="not_read",
                              availability="unknown", supervisionEligibility="unknown")
                         for label, url in zip(("校级研究学位入口", "在线申请"), source["discoveredLinks"], strict=True)],
            )]
    cityu_cbm["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in cityu_bme["staffEntries"]
    )
    bme_census = cityu_bme["directories"][0]["census"]
    bme_rows = {row["profileUrl"]: row for row in bme_census["entries"]}
    for filename in ("cityu-bme-faculty-followup-20261202.json", "cityu-bme-faculty-academic-remaining-20261202.json"):
        followup = load(filename)
        catalog["sources"].extend(followup["sources"])
        catalog["faculty"].extend(followup["faculty"])
        for update in followup["rosterUpdates"]:
            bme_rows[update["profileUrl"]].update(update)
        existing_update = followup["existingFacultyUpdate"]
        existing = next(record for record in catalog["faculty"] if record["id"] == existing_update["id"])
        assert existing["profileUrl"] == existing_update["sameIdentity"]
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            existing[field] = list(dict.fromkeys(existing.get(field, []) + existing_update[field]))
        existing["identityNote"] = " ".join(filter(None, (existing.get("identityNote"), existing_update["identityNote"])))
    pending = Counter(row["reviewStatus"] for row in bme_rows.values() if not row["profileRead"])
    bme_census.update(
        profilesRead=sum(row["profileRead"] for row in bme_rows.values()),
        profilesFailed=sum(pending.values()),
        pendingReasonCounts=dict(pending),
    )
    cityu_bms = load("cityu-bms-faculty-20261202.json")
    for field in ("sources", "faculty", "directories"):
        catalog[field].extend(cityu_bms[field])
    cityu_cbm["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in cityu_bms["staffEntries"]
    )
    bms_existing_update = cityu_bms["existingFacultyUpdate"]
    bms_existing = next(record for record in catalog["faculty"] if record["id"] == bms_existing_update["id"])
    assert bms_existing["profileUrl"] == bms_existing_update["sameIdentity"]
    for field in ("sourceIds", "directorySourceIds", "academicUnitIds"):
        bms_existing[field] = list(dict.fromkeys(bms_existing.get(field, []) + bms_existing_update[field]))
    bms_existing["identityNote"] = " ".join(filter(None, (bms_existing.get("identityNote"), bms_existing_update["identityNote"])))
    bms_census = cityu_bms["directories"][0]["census"]
    bms_rows = {row["profileUrl"]: row for row in bms_census["entries"]}
    for filename in ("cityu-bms-faculty-followup-20261202.json", "cityu-bms-faculty-remaining-20261202.json"):
        bms_followup = load(filename)
        catalog["sources"].extend(bms_followup["sources"])
        catalog["faculty"].extend(bms_followup["faculty"])
        for update in bms_followup["rosterUpdates"]:
            bms_rows[update["profileUrl"]].update(update)
        for existing_update in bms_followup.get("existingFacultyUpdates", []):
            existing = next(record for record in catalog["faculty"] if record["id"] == existing_update["id"])
            assert existing["profileUrl"] == existing_update["sameIdentity"]
            for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords", "topics"):
                existing[field] = list(dict.fromkeys(existing.get(field, []) + existing_update[field]))
            for field in ("profileUrl", "reviewedProfileUrl", "department", "summary", "researchBasis", "profileBodyStatus", "availability"):
                existing[field] = existing_update[field]
            existing["identityNote"] = " ".join(filter(None, (existing.get("identityNote"), existing_update["identityNote"])))
    bms_pending = Counter(row["reviewStatus"] for row in bms_rows.values() if not row["profileRead"])
    bms_census.update(
        profilesRead=sum(row["profileRead"] for row in bms_rows.values()),
        profilesFailed=sum(bms_pending.values()),
        pendingReasonCounts=dict(bms_pending),
    )
    cityu_neuro = load("cityu-neuro-faculty-20261202.json")
    catalog["sources"].extend(cityu_neuro["sources"])
    catalog["directories"].extend(cityu_neuro["directories"])
    cityu_cbm["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in cityu_neuro["staffEntries"]
    )
    for existing_update in cityu_neuro["existingFacultyUpdates"]:
        existing = next(record for record in catalog["faculty"] if record["id"] == existing_update["id"])
        assert existing["profileUrl"] == existing_update["sameIdentity"]
        for field in ("sourceIds", "directorySourceIds", "academicUnitIds"):
            existing[field] = list(dict.fromkeys(existing.get(field, []) + existing_update[field]))
        existing["identityNote"] = " ".join(
            filter(None, (existing.get("identityNote"), existing_update["identityNote"]))
        )
    neuro_followup = load("cityu-neuro-faculty-remaining-20261202.json")
    catalog["sources"].extend(neuro_followup["sources"])
    catalog["faculty"].extend(neuro_followup["faculty"])
    neuro_directories = {row["id"]: row for row in cityu_neuro["directories"]}
    for update in neuro_followup["rosterUpdates"]:
        directory = neuro_directories[update["directoryId"]]
        entry = next(row for row in directory["census"]["entries"] if row["profileUrl"] == update["profileUrl"])
        assert entry["reviewStatus"] == "not_read"
        entry.update({key: value for key, value in update.items() if key != "directoryId"})
    for directory in neuro_directories.values():
        census = directory["census"]
        pending = Counter(row["reviewStatus"] for row in census["entries"] if not row["profileRead"])
        census.update(
            profilesRead=sum(row["profileRead"] for row in census["entries"]),
            profilesFailed=sum(pending.values()),
            pendingReasonCounts=dict(pending),
        )
    neuro_directories["cityu-neuro-faculty"]["coverageNotes"] = (
        "同页 16 名 Academic Faculty 已完整列入并全部正文核读；三份跨系既有档案复用，其余十三份新增研究档案。"
    )
    neuro_directories["cityu-neuro-visiting"]["coverageNotes"] = (
        "访问教授与 Academic Faculty 分开；本页一名 Distinguished Visiting Professor 已正文核读。"
    )
    next(entry for entry in cityu_cbm["staffEntries"] if entry["label"] == "神经科学系 · Academic Faculty")[
        "scopeNote"
    ] = neuro_directories["cityu-neuro-faculty"]["coverageNotes"]
    sse_routes = load("cuhksz-sse-research-routes-20261106.json")
    catalog["sources"].extend(sse_routes["sources"])
    catalog["programs"].extend(sse_routes["programmes"])
    catalog["programs"].extend(load("cuhksz-med-organization-routes-20261109.json")["programmes"])
    polyu_me = load("polyu-me-census-20261107.json")
    catalog["sources"].extend(polyu_me["sources"])
    catalog["faculty"].extend(polyu_me["faculty"])
    catalog["directories"].extend(polyu_me["directories"])
    catalog["programs"].extend(polyu_me["programmes"])
    engineering = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == "polyu-4")
    engineering["staffEntries"].extend(polyu_me["staffEntries"])
    materials = load("hkust-materials-portal-20261107.json")
    catalog["sources"].extend(materials["sources"])
    catalog["faculty"].extend(materials["faculty"])
    catalog["directories"].extend(materials["directories"])
    engineering = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == materials["unitId"])
    engineering["organizationReview"]["sourceIds"].append(materials["sources"][0]["id"])
    engineering.setdefault("reviewedNavigation", []).extend(materials["reviewedNavigation"])
    engineering["staffEntries"].extend(materials["staffEntries"])
    physics = load("hku-physics-census-20261107.json")
    catalog["sources"].extend(physics["sources"])
    catalog["faculty"].extend(physics["faculty"])
    directory = next(d for d in catalog["directories"] if d["id"] == physics["directoryUpdate"]["id"])
    assert directory["census"] == physics["directoryUpdate"]["priorCensus"]
    directory.setdefault("censusHistory", []).append({
        "batch": "hku-physics-census-20261107",
        "census": directory["census"], "coverageNotes": directory["coverageNotes"]})
    directory["census"] = physics["directoryUpdate"]["census"]
    directory["coverageNotes"] = physics["directoryUpdate"]["coverageNotes"]
    science = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == physics["unitId"])
    science["staffEntries"].append(physics["staffEntry"])
    science["organizationReview"]["sourceIds"].append("hku-physics-rpg-scope-20261107")
    science.setdefault("reviewedNavigation", []).extend(physics["reviewedNavigation"])
    medicine = load("cuhk-medical-unit-scope-20261107.json")
    catalog["sources"].extend(medicine["sources"])
    unit = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == medicine["unitId"])
    unit["organizationReview"]["sourceIds"].extend(s["id"] for s in medicine["sources"])
    unit.setdefault("relatedNavigationGroups", []).append(medicine["navigationGroup"])
    unit.setdefault("reviewedNavigation", []).extend(medicine["reviewedNavigation"])
    robotics = load("hkustgz-roas-census-20261107.json")
    catalog["sources"].extend(robotics["sources"])
    faculty_by_id = {f["id"]: f for f in catalog["faculty"]}
    for update in robotics["facultyUpdates"]:
        faculty = faculty_by_id[update["id"]]
        assert faculty["universityId"] == "hkustgz", "Keep campus records separate"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            faculty[field] = list(dict.fromkeys(faculty.get(field, []) + update[field]))
        for field in ("reviewedProfileUrl", "directoryRole", "identityNote", "role"):
            if update[field]:
                faculty[field] = update[field]
        links = faculty.setdefault("extraLinks", [])
        for link in update["extraLinks"]:
            if not any(old["url"] == link["url"] for old in links):
                links.append(link)
    catalog["faculty"].extend(robotics["faculty"])
    catalog["directories"].append(robotics["directory"])
    systems = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == robotics["unitId"])
    systems["staffEntries"].append(robotics["staffEntry"])
    systems["organizationReview"]["sourceIds"].extend(route["sourceId"] for route in robotics["reviewedNavigation"])
    systems.setdefault("reviewedNavigation", []).extend(robotics["reviewedNavigation"])
    sse_staff = load("cuhksz-sse-staff-20261107.json")
    catalog["sources"].extend(sse_staff["sources"])
    catalog["directories"].append(sse_staff["directory"])
    sse = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == sse_staff["unitId"])
    old_staff = sse["staffEntries"]
    assert {entry["url"] for entry in old_staff} == {sse_staff["staffEntry"]["url"], sse_staff["nonStaffEntryUrl"]}
    # The second old entry is a doctoral student list, not an additional staff roster.
    sse["staffEntries"] = [sse_staff["staffEntry"]]
    design = load("polyu-design-application-20261107.json")
    catalog["sources"].append(design["source"])
    design_unit = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == design["unitId"])
    design_unit["organizationReview"]["sourceIds"].append(design["source"]["id"])
    design_unit.setdefault("reviewedNavigation", []).append(design["navigation"])
    design_program = next(p for p in catalog["programs"] if p["id"] == design["programId"])
    design_program["sourceIds"].append(design["source"]["id"])
    assert design_program["requirements"][0]["label"] == design["requirementUpdates"][1]["label"]
    design_program["requirements"][:1] = design["requirementUpdates"]
    sse_stem = load("cuhksz-sse-stem-20261107.json")
    assert sse_stem["unitId"] == sse["id"]
    catalog["sources"].extend(sse_stem["sources"])
    for update in sse_stem["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "cuhksz", "Keep campus records separate"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    catalog["faculty"].extend(sse_stem["faculty"])
    lead_by_url = {lead["url"]: lead for lead in sse["staffEntries"][0]["profileLeads"]}
    for update in sse_stem["leadUpdates"]:
        lead_by_url[update["url"]].update(update)
    unit_routes = load("official-unit-route-evidence-20261107.json")
    catalog["sources"].extend(unit_routes["sources"])
    information = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == "hkustgz-2")
    information["organizationReview"]["sourceIds"].extend(unit_routes["information"]["organizationSourceIds"])
    information["relatedNavigationGroups"].extend(unit_routes["information"]["navigationGroups"])
    information["staffEntries"].extend(unit_routes["information"]["staffEntries"])
    cityu_overview["institutionalReferences"].append(unit_routes["cityuReference"])
    cma = load("hkustgz-cma-reviewed-20261108.json")
    catalog["sources"].extend(cma["sources"])
    catalog["faculty"].extend(cma["faculty"])
    information["staffEntries"].append(cma["staffEntry"])
    information["relatedNavigationGroups"].append(cma["navigationGroup"])
    hku_chemistry = load("hku-chemistry-roster-20261108.json")
    catalog["sources"].extend(hku_chemistry["sources"])
    catalog["faculty"].extend(hku_chemistry["faculty"])
    chemistry_directory = next(d for d in catalog["directories"] if d["id"] == hku_chemistry["directoryId"])
    chemistry_directory["reviewSourceIds"] = [s["id"] for s in hku_chemistry["sources"]]
    updates = {r["name"]: r for r in hku_chemistry["directoryUpdates"]}
    for card in chemistry_directory["census"]["unlinkedEntries"]:
        card.update(updates[card["name"]])
    existing = next(f for f in catalog["faculty"] if f["id"] == hku_chemistry["existingFacultyId"])
    chemistry_source = hku_chemistry["faculty"][0]["directoryEvidenceSourceId"]
    existing["sourceIds"].append(chemistry_source)
    existing["academicUnitIds"] = list(dict.fromkeys(existing.get("academicUnitIds", []) + ["hku-9"]))
    life_sciences = load("cuhk-life-sciences-20261108.json")
    catalog["sources"].extend(life_sciences["sources"])
    catalog["faculty"].extend(life_sciences["faculty"])
    catalog["directories"].extend(life_sciences["directories"])
    life_unit = next(e for e in catalog["academicEntryFollowups"] if e["url"] == "http://www.cuhk.edu.hk/lifesciences")
    directories_by_url = {d["url"]: d for d in life_sciences["directories"]}
    for entry in life_unit["nextEntries"]:
        if entry["url"] in directories_by_url:
            directory = directories_by_url[entry["url"]]
            entry.update(bodyStatus="body_read", sourceIds=directory["sourceIds"], directoryId=directory["id"])
        elif entry["url"] == life_sciences["unitGuideUrl"]:
            entry.update(bodyStatus="body_read", sourceIds=[life_sciences["unitGuideSourceId"]])
    physics_materials = load("polyu-pm-20261109.json")
    catalog["sources"].extend(physics_materials["sources"])
    catalog["faculty"].extend(physics_materials["faculty"])
    catalog["directories"].extend(physics_materials["directories"])
    sse_continuation = load("cuhksz-sse-continuation-20261109.json")
    catalog["sources"].extend(sse_continuation["sources"])
    catalog["faculty"].extend(sse_continuation["faculty"])
    for update in sse_continuation["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "cuhksz"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    for update in sse_continuation["leadUpdates"]:
        lead_by_url[update["url"]].update(update)
    sse_roles = load("cuhksz-sse-roles-20261111.json")
    catalog["sources"].extend(sse_roles["sources"])
    catalog["faculty"].extend(sse_roles["faculty"])
    for update in sse_roles["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "cuhksz"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    for update in sse_roles["leadUpdates"]:
        lead_by_url[update["url"]].update(update)
    ieda = load("hkust-ieda-20261109.json")
    catalog["sources"].extend(ieda["sources"])
    catalog["faculty"].extend(ieda["faculty"])
    catalog["directories"].extend(ieda["directories"])
    for update in ieda["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "hkust"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]

    ieda_source = ["hkust-ieda-20261109-programme"]
    ieda_programme = program(
        "hkust-ieda-rpg", "hkust", "工业工程及决策分析研究学位", ["MPhil", "PhD"],
        "港科大香港校区，设全日制及兼读。2027 年 9 月秋季和 2 月春季分列。",
        "unknown", "可先在学系目录了解老师的研究方向。", ieda_source,
        "官网列明滚动审理。", ieda_source,
        [deadline("秋季非本地申请截止", "2027-06-01", ieda_source),
         deadline("秋季本地申请截止", "2027-07-15", ieda_source),
         deadline("春季非本地申请截止", "2026-11-01", ieda_source, route="春季申请", cycle="2026/27 Spring"),
         deadline("春季本地申请截止", "2026-12-15", ieda_source, route="春季申请", cycle="2026/27 Spring")],
        ieda_source, "2027/28 项目页也列上一学年春季（2027 年 2 月入学）；春秋截止日期分别适用。")
    ieda_programme.update(
        entryUrl="https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-ieda",
        researchKeywords=["工业工程", "决策分析", "运筹学", "Industrial Engineering", "Decision Analytics", "IEDA", "Operations Research"],
        requirements=[
            {"label": "MPhil 学历要求", "text": "认可院校的学士学位，或认可的同等学历。", "degrees": ["MPhil"], "sourceIds": ieda_source},
            {"label": "PhD 学历要求", "text": "认可院校的学士学位且表现优异，或有至少一年全日制或两年兼读的合格研究生阶段学习经历。", "degrees": ["PhD"], "sourceIds": ieda_source},
            {"label": "英语要求", "text": "雅思学术类总分至少 6.5，单项至少 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试为至少 80 分，当天起为至少 4.5 分。须单次达标，不接受居家考试。第一语言为英语，或学士及同等学历的授课语言为英语，可免交上述成绩。", "sourceIds": ieda_source},
        ],
        finances=[{"id": "hkust-ieda-application-fee", "kind": "application_fee", "label": "申请费",
                   "text": "每份申请 180 港元。", "action": "提交网上申请时查看缴费步骤。", "sourceIds": ieda_source,
                   "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "academic_year",
                              "cycle": "2027/28", "condition": "项目页所列申请费"}]}],
    )
    catalog["programs"].append(ieda_programme)

    chemistry = load("cuhk-chemistry-20261109.json")
    catalog["sources"].extend(chemistry["sources"])
    catalog["faculty"].extend(chemistry["faculty"])
    catalog["directories"].extend(chemistry["directories"])
    chemistry_unit = next(e for e in catalog["academicEntryFollowups"] if e["url"] == "http://www.chem.cuhk.edu.hk/")
    chemistry_directories = {d["url"]: d for d in chemistry["directories"]}
    for entry in chemistry_unit["nextEntries"]:
        directory = chemistry_directories.get(entry["url"])
        if directory:
            entry.update(bodyStatus="body_read", sourceIds=directory["sourceIds"], directoryId=directory["id"])
        elif entry["url"] == "https://chem.cuhk.edu.hk/postgraduate/mphil-phd/":
            entry.update(bodyStatus="body_read", sourceIds=["cuhk-chemistry-20261109-department-programme"])
    support_directory = chemistry["directories"][2]
    chemistry_unit["nextEntries"].append({
        "label": "支援人员", "url": support_directory["url"], "bodyStatus": "body_read",
        "sourceIds": support_directory["sourceIds"], "directoryId": support_directory["id"],
        "availability": "unknown", "supervisionEligibility": "unknown",
    })

    chemistry_gs = ["cuhk-chemistry-20261109-graduate-school"]
    chemistry_sources = chemistry_gs + ["cuhk-chemistry-20261109-department-programme"]
    chemistry_programme = program(
        "cuhk-chemistry-rpg", "cuhk", "化学研究学位", ["MPhil", "PhD"],
        "港中文香港校本部，2027/28 学年。方向包括分析与环境化学、无机、有机、物理、化学生物学与材料科学。",
        "unknown", "可先通过化学系目录了解课题组。", chemistry_sources,
        "清理轮只在有学额时审理。", chemistry_gs,
        [deadline("主轮截止", "2026-12-01", chemistry_gs),
         deadline("清理轮截止（如仍有学额）", "2027-03-31", chemistry_gs)],
        chemistry_sources, "常规轮日期取自研究院化学项目页。学系页提供研究方向及培养要求。")
    chemistry_programme.update(
        entryUrl="https://www.gs.cuhk.edu.hk/programmes/science/mphil-phd-chemistry",
        requirements=[
            {"label": "专业背景", "text": "申请人须主修化学或相关学科，并满足研究院的通用入学要求。",
             "action": "在研究院项目页打开通用入学要求，核对学位及英语证明。", "sourceIds": chemistry_gs},
        ],
        finances=[{"id": "cuhk-chemistry-tuition", "kind": "tuition", "label": "学费",
                   "text": "2027/28 学年每年 49,500 港元，全日制和兼读相同。",
                   "action": "符合本地全日制研究生身份时，可在项目页查看学费豁免。", "sourceIds": chemistry_sources,
                   "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                              "cycle": "2027/28", "condition": "全日制与兼读"}]}],
    )
    catalog["programs"].append(chemistry_programme)

    iot = load("hkustgz-iot-20261109.json")
    catalog["sources"].extend(iot["sources"])
    catalog["faculty"].extend(iot["faculty"])
    catalog["directories"].extend(iot["directories"])
    information["relatedNavigationGroups"].append(iot["navigationGroup"])
    for update in iot["facultyUpdates"]:
        original = next(f for f in catalog["faculty"] if f["id"] == update["id"])
        assert original["universityId"] == "hkustgz"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    polyu_chemistry = load("polyu-chemistry-20261109.json")
    catalog["sources"].extend(polyu_chemistry["sources"])
    catalog["faculty"].extend(polyu_chemistry["faculty"])
    catalog["directories"].extend(polyu_chemistry["directories"])
    polyu_chemistry_programme = next(p for p in catalog["programs"] if p["id"] == "polyu-chem-rpg-sept-2027")
    polyu_chemistry_programme["sourceIds"].extend([
        "polyu-chemistry-20261109-sept-supervisors", "polyu-chemistry-20261109-department-programme",
    ])
    earth = load("hku-earth-20261109.json")
    catalog["sources"].extend(earth["sources"])
    catalog["faculty"].extend(earth["faculty"])
    earth_directory = next(d for d in catalog["directories"] if d["id"] == earth["directories"][0]["id"])
    earth_directory.clear()
    earth_directory.update(earth["directories"][0])
    catalog["directories"].extend(earth["directories"][1:])
    for update in earth["facultyUpdates"]:
        original = next(f for f in catalog["faculty"] if f["id"] == update["id"])
        assert original["universityId"] == "hku"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        original.setdefault("extraLinks", []).extend(update["extraLinks"])
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]

    earth_application = ["hku-earth-20261109-apply"]
    hku_period = ["HKU-CENTRAL-PERIOD"]
    earth_programme = program(
        "hku-earth-rpg", "hku", "地球与行星科学研究学位", ["MPhil", "PhD"],
        "港大地球与行星科学系。可了解地球演化、气候、行星与太空、地质及水文等方向。",
        "required", "提交申请前须联系意向导师，讨论课题和接收安排。", earth_application,
        "可向学系确认审核安排。", earth_application,
        [deadline("校级主轮截止", "2026-12-01", hku_period, clock="23:59"),
         deadline("校级第一轮补录截止", "2027-04-30", hku_period, clock="23:59"),
         deadline("校级第二轮补录截止", "2027-08-31", hku_period, clock="23:59")],
        earth_application + hku_period, "轮次为港大研究院的校级安排。联系导师与研究计划要求来自学系。")
    earth_programme.update(
        entryUrl="https://www.earthsciences.hku.hk/education/postgraduate_students/research_postgraduates/how_to_apply/",
        requirements=[{"label": "研究计划", "text": "随申请提交研究计划，说明研究重点与开展研究的能力。",
                       "action": "先与意向导师讨论课题，再准备研究计划。", "sourceIds": earth_application}],
    )
    catalog["programs"].append(earth_programme)
    civl = load("hkust-civl-20261109.json")
    catalog["sources"].extend(civl["sources"])
    catalog["faculty"].extend(civl["faculty"])
    catalog["directories"].extend(civl["directories"])
    for update in civl["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "hkust"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]

    civl_admission = ["hkust-civl-20261109-admission"]
    civil_routes = [
        ("civl", "土木工程", "可申请能源技术、纳米技术或科学计算培养方向，网申时选择对应项目选项。"),
        ("evng", "环境工程", "可了解水与废水处理、废物回收、污染土地修复、空气质量和可持续能源。"),
    ]
    for code, subject, detail in civil_routes:
        civil_source = ["hkust-civl-20261109-" + code]
        civil_programme = program(
            "hkust-" + code + "-rpg", "hkust", subject + "研究学位", ["MPhil", "PhD"],
            "港科大香港校区，设全日制与兼读。" + detail,
            "unknown", "网申时填写意向研究方向或教师。", civl_admission,
            "学系根据学习或研究背景及研究计划选出面试人选，申请滚动审理。", civl_admission + civil_source,
            [deadline("秋季非本地申请截止", "2027-06-01", civil_source),
             deadline("秋季本地申请截止", "2027-07-15", civil_source),
             deadline("春季非本地申请截止", "2026-11-01", civil_source, route="春季申请", cycle="2026/27 Spring"),
             deadline("春季本地申请截止", "2026-12-15", civil_source, route="春季申请", cycle="2026/27 Spring")],
            civil_source + civl_admission, "项目页分别列 2027 年 9 月与 2 月入学，非本地兼读限制见原页。")
        civil_programme.update(
            entryUrl="https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-" + code,
            requirements=[
                {"label": "专业背景", "text": "学系通常要求土木工程、环境工程或相关领域的学士背景，并有良好的学业表现。", "sourceIds": civl_admission},
                {"label": "英语要求", "text": "雅思学术类总分至少 6.5，单项至少 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试至少 80 分，当天起至少 4.5 分。须单次达标，不接受居家考试，豁免条件见项目页。", "sourceIds": civil_source},
            ],
            finances=[{"id": "hkust-" + code + "-application-fee", "kind": "application_fee", "label": "申请费",
                       "text": "每份申请 180 港元。", "action": "提交网申时查看缴费步骤。", "sourceIds": civil_source,
                       "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "academic_year",
                                  "cycle": "2027/28", "condition": "项目页所列申请费"}]}],
        )
        catalog["programs"].append(civil_programme)
    med_faculty = load("cuhksz-med-faculty-20261109.json")
    catalog["sources"].extend(med_faculty["sources"])
    catalog["faculty"].extend(med_faculty["faculty"])
    catalog["directories"].extend(med_faculty["directories"])
    math = load("hku-math-20261109.json")
    catalog["sources"].extend(math["sources"])
    catalog["faculty"].extend(math["faculty"])
    catalog["directories"].extend(math["directories"])
    for update in math["facultyUpdates"]:
        original = faculty_by_id[update["id"]]
        assert original["universityId"] == "hku"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    math_areas = ["hku-math-20261109-graduate-areas"]
    math_apply = ["hku-math-20261109-science-apply"]
    math_faq = ["hku-math-20261109-science-faq"]
    math_programme = program(
        "hku-math-rpg", "hku", "数学研究学位", ["MPhil", "PhD"],
        "香港大学理学院数学系。可从数论、几何、概率、优化与科学计算等方向了解课题。",
        "recommended", "理学院建议先联系意向导师，讨论研究计划。", math_apply,
        "在港大研究院申请系统选择数学系，按理学院清单准备材料。", math_areas + math_apply,
        [deadline("校级主轮截止", "2026-12-01", hku_period, clock="23:59"),
         deadline("校级第一轮补录截止（视余位）", "2027-04-30", hku_period, clock="23:59"),
         deadline("校级第二轮补录截止（视余位）", "2027-08-31", hku_period, clock="23:59")],
        math_areas + math_apply + math_faq + hku_period,
        "日期来自研究院 2027/28 校级安排。系网站所列 2023/24 日期已过。")
    math_programme.update(entryUrl="https://www.scifac.hku.hk/rpg/apply", requirements=[{
        "label": "申请材料", "text": "准备成绩单、学历证明、研究兴趣陈述或研究计划，以及校方要求的推荐材料。",
        "action": "查看理学院材料清单，再与意向导师讨论研究计划。", "sourceIds": math_apply + math_faq}])
    catalog["programs"].append(math_programme)
    ees = load("cuhk-ees-20261110.json")
    catalog["sources"].extend(ees["sources"])
    catalog["faculty"].extend(ees["faculty"])
    catalog["directories"].extend(ees["directories"])
    for update in ees["facultyUpdates"]:
        original = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        assert original["universityId"] == "cuhk"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
        original["identityNote"] = "。".join(filter(None, [original.get("identityNote", "").rstrip("。"), update["additionalAppointment"]])) + "。"

    ees_school = ["cuhk-ees-20261110-graduate-school"]
    ees_department = ["cuhk-ees-20261110-department-programme"]
    ees_sources = ees_school + ees_department
    ees_programme = program(
        "cuhk-ees-rpg", "cuhk", "地球与环境科学研究学位", ["MPhil", "PhD"],
        "港中文香港校本部，2027/28 学年。研究方向包括大气与气候、生物地球化学、大地测量和地震学。",
        "unknown", "可从学系师资名录了解研究方向，再到项目页核对申请流程。", ees_department,
        "学系通常从 2026 年 12 月 2 日前后开始审理。学系说明，常规截止后提交的申请可能无法获考虑资助。", ees_department,
        [deadline("常规申请截止", "2027-01-31", ees_sources),
         deadline("HKPFS 学校完整申请截止", "2026-12-01", ees_school, clock="23:59", degree="PhD", route="HKPFS学校申请")],
        ees_sources, "常规日期、博士 HKPFS 路线及学费来自 2027/28 研究院项目页，并与学系页核对。")
    ees_programme.update(
        entryUrl="https://www.gs.cuhk.edu.hk/programmes/science/mphil-phd-earth-and-environmental-sciences",
        requirements=[
            {"label": "专业背景", "text": "须主修理科、工程或相关学科，并满足研究院通用要求。",
             "action": "从研究院项目页核对学历与语言要求。", "sourceIds": ees_school},
            {"label": "成绩单与推荐信", "text": "学系列明官方成绩单和三封保密推荐信。请核对学系的送件方式与送达日期。",
             "action": "按学系清单安排成绩单与推荐信。", "sourceIds": ees_department},
            {"label": "博士申请材料", "text": "博士申请者还须提交个人陈述和研究计划。个人陈述需写明拟研究的领域和问题。",
             "action": "准备博士申请的个人陈述与研究计划。", "degrees": ["PhD"], "sourceIds": ees_department},
        ],
        finances=[{"id": "cuhk-ees-tuition", "kind": "tuition", "label": "学费",
                   "text": "2027/28 学年每年 49,500 港元，全日制和兼读相同。",
                   "action": "在研究院项目页查看学费说明。", "sourceIds": ees_school,
                   "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                              "cycle": "2027/28", "condition": "全日制与兼读"}]}],
    )
    catalog["programs"].append(ees_programme)

    beee = load("polyu-beee-20261110.json")
    catalog["sources"].extend(beee["sources"])
    catalog["faculty"].extend(beee["faculty"])
    catalog["directories"].extend(beee["directories"])
    for update in beee["facultyUpdates"]:
        original = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
        original["identityNote"] = "港理工建筑环境及能源工程学系个人页列明主聘于该系，同时在化学系任职。"

    beee_page = ["polyu-beee-20261110-programme"]
    beee_finder = ["polyu-beee-20261110-finder"]
    beee_procedure = ["polyu-beee-20261110-procedure"]
    beee_eligibility = ["polyu-beee-20261110-eligibility"]
    beee_programme = program(
        "polyu-beee-rpg-sept-2027", "polyu", "建筑环境及能源工程研究学位", ["MPhil", "PhD"],
        "2027 年 9 月入学，可全日制或兼读。研究方向包括建筑与环境、建筑能源、安全与韧性、建筑电气及设施管理。",
        "recommended", "按校方流程，提交前联系意向导师。提交后把申请编号告知拟任主导师。", beee_procedure + beee_page,
        "网申前核对所有已申报学历的证明。提交后留意补件通知。", beee_page,
        [deadline("学系申请截止", "2027-04-11", beee_page + beee_finder)],
        beee_page + beee_finder + beee_eligibility + beee_procedure + ["polyu-beee-20261110-period"],
        "项目页与校级项目查询均列 4 月 11 日，学系说明逾期不予考虑。")
    beee_programme.update(entryUrl="https://www.polyu.edu.hk/study/pg/rpg/2027/beee", requirements=[
        {"label": "MPhil 学历要求", "text": "须持获认可大学颁发的二等荣誉或以上学士学位，或同等资格。",
         "degrees": ["MPhil"], "sourceIds": beee_eligibility},
        {"label": "博士学历要求", "text": "全日制三年或兼读六年路线通常要求学士和研究型硕士或同等资格。全日制四年或兼读八年路线通常接受硕士加学士，或一等荣誉学士或同等资格。",
         "degrees": ["PhD"], "sourceIds": beee_eligibility},
        {"label": "研究计划与推荐材料", "text": "用 GSB/1A 表格准备研究计划，并安排两份学术推荐报告。推荐人须用大学或机构邮箱。",
         "action": "下载 GSB/1A，联系两位合适的学术推荐人。", "sourceIds": beee_page},
        {"label": "学历证明与英语材料", "text": "提交各段高等教育的官方成绩单和相应证明。若无认可大学的英语授课学位，校级门槛为学术类雅思总分 6.5 或托福网考 80。项目页要求考试结果在两年有效期内。",
         "action": "核对成绩单和英语证明，按项目页准备适用于自己的材料。", "sourceIds": beee_page + beee_eligibility},
    ])
    catalog["programs"].append(beee_programme)

    dsa_sources = [
        ("gz-dsa-regular", "https://dsa.hkust-gz.edu.cn/people/faculty/regular/",
         "港科广数据科学与分析 · 常规师资", "学域页面提供 36 个具名个人入口。", "45f454eb5f1a85cfdd668a171549629a9aae6135ed239ee7a390492669780933"),
        ("gz-dsa-adjunct", "https://dsa.hkust-gz.edu.cn/people/faculty/adjunct/",
         "港科广数据科学与分析 · 兼任与实践任职", "学域另列六项兼任及实践任职。", "49ed02baa9e31b35668ee93a51f202e485d70d49bd52d731884f5cc0a75662d6"),
        ("gz-dsa-phd", "https://dsa.hkust-gz.edu.cn/wp-content/uploads/2026/09/DSA-Brochure-202606.pdf",
         "港科广数据科学与分析 · 2027/28 博士手册", "博士栏列学历与英语要求，全日制四年、非全日制六年。", "be0632603bd3f036e861b3886cdeb9112a62f990e7bd99b552716866a818ad22"),
        ("gz-dsa-mphil", "https://dsa.hkust-gz.edu.cn/programs/research-postgraduate-program/mphil-in-data-science-and-analytics/",
         "港科广数据科学与分析 · MPhil 项目入口", "项目页链接至未来技术学院红鸟硕士入口。", "5effd0439b838fdfcd8d2b771a4e49fec228029379702970d0c7bf46d50786ee"),
    ]
    for sid, url, title, claim, digest in dsa_sources:
        catalog["sources"].append(dict(id=sid, url=url, title=title, checkedAt="2026-11-11",
            evidenceLevel="official_scoped_body_read", scope=claim, claims=[claim], knownIssues=[],
            readMethod="anonymous_HTTP", bodySha256=digest))
    for sid, url, title, _, _ in dsa_sources[:2]:
        catalog["directories"].append(dict(id=sid + "-directory", universityId="hkustgz", unit=title, url=url,
            coverageComplete=False, sourceIds=[sid], coverageNotes="从学域官网按任职类别浏览个人入口。"))

    dsa_phd = ["gz-dsa-phd"]
    inf_hub_2027 = "hkustgz-inf-hub-cma-brochure-2027-20261122"
    gz_dsa_flyer = "hkustgz-dsa-thrust-brochure-20261125"
    gz_materials = "hkustgz-bsbe-materials-20261111"
    catalog["sources"].append({
        "id": gz_dsa_flyer,
        "url": "https://dsa.hkust-gz.edu.cn/wp-content/uploads/2026/09/DSA-Brochure-202606.pdf",
        "title": "港科广数据科学与分析学域 · 学域宣传册",
        "checkedAt": "2026-11-25",
        "readMethod": "web_tool_actual_body",
        "evidenceLevel": "official_verified_page_scoped",
        "scope": "数据科学与分析博士的培养及英语要求段落，无明确适用招生年。",
        "claims": ["学域宣传册将 TOEFL iBT 新旧计分的分界标为 2026 年 1 月 27 日。"],
        "knownIssues": ["与 2027/28 信息枢纽简章及研究生院资格页的 2026 年 1 月 21 日不同。"],
    })
    dsa = program("hkustgz-dsa-phd-2027", "hkustgz", "数据科学与分析博士", ["PhD"],
        "港科大（广州）2027/28 秋季。全日制四年，非全日制六年。",
        "unknown", "可从学域师资页了解研究方向，并按学域最新申请指引准备。", dsa_phd,
        "按研究生院流程在申请系统递交，申请滚动审理。", ["gz-timeline"],
        [deadline("国际申请者校级截止", "2027-06-15", ["gz-timeline"], clock="23:59", degree="PhD"),
         deadline("中国申请者校级截止", "2027-07-15", ["gz-timeline"], clock="23:59", degree="PhD")],
        dsa_phd + ["gz-timeline", inf_hub_2027, gz_dsa_flyer, "gz-central-requirements", gz_materials],
        "学历及英语要求见研究生院和信息枢纽当期简章。截止日期来自研究生院校级时间表。")
    dsa.update(entryUrl="https://dsa.hkust-gz.edu.cn/programs/research-postgraduate-program/phd-in-data-science-and-analytics/",
        requirements=[
            {"label": "学历要求", "text": "须具有获认可院校颁授的学士学位且成绩优异，或具有至少一年全日制或两年非全日制的研究生学习经历，并能证明表现合格。", "sourceIds": dsa_phd},
            {"label": "英语要求", "text": "学术类雅思总分至少 6.5，单项至少 5.5。研究生院按考试日期分档，托福网考 2026 年 1 月 21 日前至少 80 分，当日起至少 4.5 分。", "sourceIds": [inf_hub_2027, "gz-central-requirements"]},
            {"label": "托福计分日期有出入", "text": "学域宣传册写 1 月 27 日，2027/28 信息枢纽简章和研究生院均写 1 月 21 日。若在 1 月 21 至 27 日之间考试，提交前请向项目确认。", "sourceIds": [inf_hub_2027, "gz-central-requirements", gz_dsa_flyer]},
            {"label": "研究计划和推荐人", "text": "网上提交拟研究题目、计划和以往研究经历，并提名 2 至 5 位推荐人。研究生院会发邮件请推荐人在线填写报告。", "sourceIds": [gz_materials]},
        ])
    catalog["programs"].append(dsa)
    rbm = next(row for row in catalog["programs"] if row["id"] == "hkust-gz-rbm")
    dsa_archive = "gz-dsa-mphil-curriculum-2024-25"
    catalog["sources"].append({"id": dsa_archive,
        "url": "https://fytgs.hkust-gz.edu.cn/programs/2024-25/information-hub/data-science-and-analytics-3",
        "title": "港科广研究生院 · 2024/25 数据科学与分析培养目录", "checkedAt": "2026-11-24",
        "readMethod": "web_reader", "evidenceLevel": "official_verified_page_scoped",
        "scope": "2024/25 培养目录，含 MPhil (DSA) 和博士。",
        "claims": ["学域 MPhil 页的项目概览链接仍指向这份 2024/25 培养目录。"],
        "knownIssues": ["适用学年为 2024/25。当期独立招生入口待核。"]})
    dsa_mphil_refs = [inf_hub_2027, "gz-redbird", "gz-dsa-mphil", dsa_archive]
    rbm["sourceIds"].extend(["gz-dsa-mphil", dsa_archive])
    rbm.setdefault("requirements", []).append({"label": "对数据科学与分析感兴趣",
        "text": "2027/28 网申选红鸟硕士 MPhil (General)。入学后按红鸟安排探索研究方向，在秋季学期结束前申报数据科学与分析学域。学域页另链接 2024/25 的培养目录。",
        "action": "从红鸟硕士当期招生页核对申请条件与截止日期。",
        "sourceIds": dsa_mphil_refs})
    dsa_faculty = load("hkustgz-dsa-20261110.json")
    catalog["sources"].extend(dsa_faculty["sources"])
    catalog["faculty"].extend(dsa_faculty["faculty"])
    for reviewed_directory in dsa_faculty["directories"]:
        original_directory = next(row for row in catalog["directories"] if row["id"] == reviewed_directory["id"])
        original_directory.clear()
        original_directory.update(reviewed_directory)
    for update in dsa_faculty["facultyUpdates"]:
        original = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    civil_hku = load("hku-civil-20261110.json")
    catalog["sources"].extend(civil_hku["sources"])
    catalog["faculty"].extend(civil_hku["faculty"])
    catalog["directories"].extend(civil_hku["directories"])
    civil_department = ["hku-civil-20261110-programme"]
    civil_programme = program(
        "hku-civil-rpg-2027", "hku", "土木工程研究学位", ["MPhil", "PhD"],
        "香港大学土木工程学系。可从建造管理、岩土、结构、交通、水与环境五类方向了解研究。",
        "unknown", "可先从学系名录查看研究方向，再核对研究院申请步骤。", civil_department,
        "在港大研究院申请系统核对学历、语言及材料要求。", civil_department,
        [deadline("校级主轮截止", "2026-12-01", ["HKU-CENTRAL-PERIOD"], clock="23:59"),
         deadline("校级第一轮补录截止（视余位）", "2027-04-30", ["HKU-CENTRAL-PERIOD"], clock="23:59"),
         deadline("校级第二轮补录截止（视余位）", "2027-08-31", ["HKU-CENTRAL-PERIOD"], clock="23:59")],
        civil_department + ["HKU-CENTRAL-PERIOD"], "研究路线来自学系介绍，2027/28 日期来自研究院校级申请时间表。")
    civil_programme["entryUrl"] = "https://www.civil.hku.hk/h4_pros_pg_MPhil_PhD.html"
    catalog["programs"].append(civil_programme)
    physics_cuhk = load("cuhk-physics-20261111.json")
    for section in ("sources", "faculty", "directories"):
        catalog[section].extend(physics_cuhk[section])
    phys_sources = ["cuhk-physics-20261111-programme"]
    phys = program(
        "cuhk-physics-rpg-2027", "cuhk", "物理学 MPhil/PhD", ["MPhil", "PhD"],
        "2027/28 学年，全日制。申请时可按偏好填写最多五个研究项目编号。",
        "recommended", "选择项目之前，建议联系相关教师了解研究和课题组。", phys_sources,
        "MPhil 申请者须具物理或相关学士学位；PhD 可凭相关学士或硕士申请。", phys_sources,
        [deadline("主轮截止", "2026-12-01", phys_sources), deadline("清理轮截止（视余位）", "2027-03-31", phys_sources)],
        phys_sources, "常规轮与已结束的提前申请流程分别核对。")
    phys["entryUrl"] = "https://app.phy.cuhk.edu.hk/postgraduate-admissions/mphil-phd-in-physics/"
    phys["requirements"] = [
        {"label":"学历与成绩", "text":"相关专业学位；学系给出典型主修 GPA 3.2/4.0 或二等一级荣誉学位，具体资格以项目评审为准。", "action":"对照学系和研究院的学历与语言条件。", "sourceIds":phys_sources},
        {"label":"材料与项目选择", "text":"上传成绩单及评分说明、学位或学籍证明、身份证明、简历、个人或研究陈述。按偏好填写最多五个项目编号。语言成绩如适用，须在2027年4月1日前补交。", "action":"按原页清单准备并上传文件。", "sourceIds":phys_sources},
        {"label":"MPhil 推荐与面试", "text":"提供两位推荐人，由系统邀请在线推荐；入围者由相关教师安排面试。", "action":"提前安排两位推荐人。", "degrees":["MPhil"], "sourceIds":phys_sources},
        {"label":"PhD 推荐与考试", "text":"提供三位推荐人；入围者获邀参加2026年12月或2027年2月的入学考试。GRE学科成绩为选交。", "action":"提前安排三位推荐人并留意考试邀请。", "degrees":["PhD"], "sourceIds":phys_sources}]
    phys["finances"] = [
        {"id":"cuhk-physics-tuition", "kind":"tuition", "label":"学费", "text":"2027/28 学年全日制 MPhil/PhD 每年49,500港元。", "action":"查看项目学费与资助说明。", "sourceIds":phys_sources, "rates":[{"value":49500,"currency":"HKD","unit":"academic_year","basis":"academic_year","cycle":"2027/28","condition":"全日制 MPhil/PhD"}]},
        {"id":"cuhk-physics-application-fee", "kind":"application_fee", "label":"申请费", "rates":[], "text":"申请费500港元。", "action":"在正式申请系统核对付款安排。", "sourceIds":phys_sources}]
    catalog["programs"].append(phys)
    ocean = load("hkust-oces-20261111.json")
    for section in ("sources", "faculty", "directories"):
        catalog[section].extend(ocean[section])
    for update in ocean["facultyUpdates"]:
        original = next(f for f in catalog["faculty"] if f["id"] == update["id"])
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known)
    ocean_sources = ["hkust-oces-20261111-programme"]
    mes = program("hkust-mes-rpg-2027", "hkust", "海洋环境科学 MPhil/PhD", ["MPhil", "PhD"],
        "香港校区，2027/28秋季。方向包括海洋生态、海洋学与海洋技术；全日制和兼读分开核对。",
        "unknown", "先查看项目要求与相关教师研究方向。", ocean_sources,
        "MPhil须具认可学士或同等资格；PhD可凭表现优异学士，或满足原页规定的研究生学习经历申请。", ocean_sources,
        [deadline("秋季非本地申请截止", "2027-06-01", ocean_sources),
         deadline("秋季本地申请截止", "2027-07-15", ocean_sources)],
        ocean_sources, "研究学位与联合博士培养分开；不套用授课型项目或广州校区要求。")
    mes.update(entryUrl="https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-mes", requirements=[
        {"label":"学历背景", "text":"MPhil须具认可学士或同等资格。PhD须具表现优异学士，或已完成至少一年全日制或两年兼读研究生学习并表现合格。", "action":"对照研究院原页核对学历条件。", "sourceIds":ocean_sources},
        {"label":"语言成绩", "text":"IELTS学术类总分6.5、各项5.5。TOEFL iBT在2026年1月21日前考试须80分，此日起须4.5分。须单次成绩，不接受居家考试；英语母语或英语授课学士豁免另核。", "action":"按实际考试日期和考试类型核对，不自行换算。", "sourceIds":ocean_sources},
        {"label":"兼读与身份", "text":"本地与非本地的截止日期分别列出；持学生签证或入境许可的非本地学生不能在香港修读兼读研究学位。", "action":"按签证身份与修读模式核对申请安排。", "sourceIds":ocean_sources}],
        finances=[{"id":"hkust-mes-application-fee", "kind":"application_fee", "label":"申请费", "text":"研究学位申请费180港元。", "action":"在正式系统查看付款安排。", "sourceIds":ocean_sources, "rates":[]}])
    catalog["programs"].append(mes)
    amc = load("hkust-amc-admissions-20261111.json")
    catalog["sources"].extend(amc["sources"])
    amc_source = ["hkust-amc-2027-catalog"]
    amc_fee_source = ["hkust-amc-2027-tuition"]
    amc_contact_sources = amc_source + ["hkust-amc-2027-division"]
    amc_program = program(
        "hkust-amc-rpg-2027", "hkust", "艺术与机器创造力 MPhil/PhD", ["MPhil", "PhD"],
        "香港校区，2027/28 秋季。研究方向包括机器创造力、机器辅助艺术实践、艺术管理和批判研究。",
        "recommended", "建议先联系相关老师讨论书面研究计划。课程目录建议由学部教师担任主导师，学部旧页另列书面同意步骤，请向项目确认本轮流程。",
        amc_contact_sources, "滚动审理。按申请学位核对学历条件，准备书面研究计划。", amc_source,
        [deadline("秋季常规申请截止（本地及非本地）", "2027-06-01", amc_source),
         deadline("HKPFS 第一步：研究资助局", "2026-12-01", amc_source, clock="12:00", degree="PhD", route="HKPFS"),
         deadline("HKPFS 第二步：港科大", "2026-12-01", amc_source, clock="23:59", degree="PhD", route="HKPFS")],
        amc_contact_sources, "学部旧页使用 2025/26 截止日期，当前日期和要求见 2027/28 课程目录。")
    amc_program.update(entryUrl="https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-amc", requirements=[
        {"label": "MPhil 学历", "text": "认可院校的学士学位或获认可的同等资格。", "action": "按 MPhil 条件核对学历。", "sourceIds": amc_source},
        {"label": "PhD 学历", "text": "认可院校的学士学位及优异成绩，或至少一年全日制、两年兼读的研究生阶段合格学习经历。", "action": "按 PhD 条件准备成绩或研究生学习证明。", "sourceIds": amc_source},
        {"label": "语言成绩", "text": "IELTS 学术类总分 6.5、各项 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试须 80 分，自该日起须 4.5 分。须单次成绩，居家考试不受理。英语母语或英语授课学士可按原页核对豁免。", "action": "核对考试日期、类型和豁免条件。", "sourceIds": amc_source},
        {"label": "研究计划与导师组", "text": "须提交书面研究计划。课程目录建议申请前组建至少两位不同学术背景教师的导师组，主导师来自该学部。", "action": "拟好研究计划，向项目核对导师同意书的提交要求。", "sourceIds": amc_contact_sources},
        {"label": "兼读资格", "text": "持香港学生签证或入境许可的非本地申请人不能在香港修读兼读研究学位。", "action": "按签证类别核对修读方式。", "sourceIds": amc_source}], finances=[
        {"id": "hkust-amc-application-fee", "kind": "application_fee", "label": "申请费", "text": "180 港元。", "action": "在申请系统核对付款。", "sourceIds": amc_source, "rates": []},
        {"id": "hkust-amc-tuition", "kind": "tuition", "label": "学费", "text": "2027/28 学年全日制与兼读研究学位均为每年 49,500 港元。", "action": "查看教务处学费说明。", "sourceIds": amc_fee_source,
         "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": "2027/28", "condition": "全日制或兼读"}]}])
    catalog["programs"].append(amc_program)
    amc_adjunct = load("hkust-amc-adjunct-20261112.json")
    catalog["sources"].extend(amc_adjunct["sources"])
    catalog["faculty"].extend(amc_adjunct["faculty"])
    catalog["directories"].extend(amc_adjunct["directories"])
    amc_unlinked = load("hkust-amc-unlinked-20261112.json")
    catalog["faculty"].extend(amc_unlinked["faculty"])
    amc_adjunct["directories"][0]["census"] = amc_unlinked["census"]
    amc_appointments = load("hkust-amc-appointments-20261113.json")
    for update in amc_appointments["updates"]:
        teacher = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        assert teacher["universityId"] == "hkust"
        card = next(row for row in amc_unlinked["census"]["entries"] if row["profileUrl"] == update["directoryProfileUrl"])
        assert card["name"] == update["name"]
        card["facultyId"] = teacher["id"]
        teacher["sourceIds"] = list(dict.fromkeys(teacher["sourceIds"] + [update["sourceId"]]))
        teacher["directorySourceIds"] = list(dict.fromkeys(teacher.get("directorySourceIds", []) + [update["sourceId"]]))
        teacher["academicUnitIds"] = list(dict.fromkeys(teacher.get("academicUnitIds", []) + ["hkust-6"]))
        teacher["directoryRole"] = update["directoryRole"]
    amc_yinghao = load("hkust-amc-yinghao-20261112.json")
    teacher = next(row for row in catalog["faculty"] if row["id"] == amc_yinghao["facultyId"])
    assert teacher["universityId"] == "hkust"
    card = next(row for row in amc_unlinked["census"]["unlinkedEntries"] if row["name"] == amc_yinghao["directoryName"])
    card.update(facultyId=teacher["id"], reason="学部名录未给逐人主页。已关联同一老师的计算机科学与工程学系档案。")
    directory_source = amc_adjunct["directories"][0]["sourceIds"][0]
    teacher["sourceIds"].append(directory_source)
    teacher.setdefault("directorySourceIds", []).append(directory_source)
    teacher.setdefault("academicUnitIds", []).append("hkust-6")
    teacher["directoryRole"] = "艺术与机器创造学部 · 联合任职"
    home, lab = amc_yinghao["sources"]
    catalog["sources"].extend((home, lab))
    teacher["sourceIds"].extend((home["id"], lab["id"]))
    link = next(row for row in teacher["extraLinks"] if row["url"] == home["originalUrl"] and row["parentSourceId"] == home["parentSourceId"])
    link.update(bodyStatus="body_read", sourceId=home["id"])
    amc_research_links = load("hkust-amc-research-links-20261112.json")
    catalog["sources"].extend(amc_research_links["sources"])
    for update in amc_research_links["updates"]:
        teacher = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        parent = next(row for row in catalog["sources"] if row["id"] == update["parentSourceId"])
        assert parent["id"] in teacher["sourceIds"] and parent["url"] == teacher["profileUrl"]
        link = update["link"]
        parent.setdefault("discoveredLinks", []).append(link["url"])
        teacher["sourceIds"].extend(update["sourceIds"])
        teacher.setdefault("extraLinks", []).append(link)
    sse_platforms = load("cuhksz-sse-platforms-20261111.json")
    catalog["sources"].append(sse_platforms["source"])
    sse_unit = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == sse_platforms["parentUnitId"])
    sse_unit["researchPlatforms"] = {key: value for key, value in sse_platforms.items() if key not in {"source", "parentUnitId"}}
    sse_remaining = load("cuhksz-sse-remaining-20261111.json")
    catalog["sources"].extend(sse_remaining["sources"])
    catalog["faculty"].extend(sse_remaining["faculty"])
    for update in sse_remaining["facultyUpdates"]:
        original = next(f for f in catalog["faculty"] if f["id"] == update["id"])
        assert original["universityId"] == "cuhksz"
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "academicUnitIds", "researchKeywords"):
            original[field] = list(dict.fromkeys(original.get(field, []) + update[field]))
        known_links = {link["url"] for link in original.get("extraLinks", [])}
        original.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known_links)
        original["reviewedProfileUrl"] = update["reviewedProfileUrl"]
    for update in sse_remaining["leadUpdates"]:
        lead_by_url[update["url"]].update(update)
    sse_labs = load("cuhksz-sse-labs-20261111.json")
    catalog["sources"].extend(sse_labs["sources"])
    current_faculty = {f["id"]: f for f in catalog["faculty"]}
    for update in sse_labs["linkUpdates"]:
        person = current_faculty[update["facultyId"]]
        link = next(link for link in person["extraLinks"] if link["url"] == update["url"])
        link.update({k: v for k, v in update.items() if k != "facultyId"})
        if update.get("sourceId"):
            person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + [update["sourceId"]]))
    research_links = load("research-links-20261111.json")
    catalog["sources"].extend(research_links["sources"])
    catalog["faculty"].extend(research_links["faculty"])
    people = {f["id"]: f for f in catalog["faculty"]}
    for update in research_links["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords"):
            person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
        person["summary"] = update["summary"]
        if update.get("reviewedProfileUrl"):
            person["reviewedProfileUrl"] = update["reviewedProfileUrl"]
        known = {link["url"] for link in person.get("extraLinks", [])}
        person.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known)
    for update in research_links["linkUpdates"] + research_links["navigationLinks"]:
        person = people[update["facultyId"]]
        link = next(link for link in person["extraLinks"] if link["url"] == update["url"])
        link.update({key: value for key, value in update.items() if key != "facultyId"})
        if update.get("sourceId"):
            person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + [update["sourceId"]]))
    for update in research_links["directoryUpdates"]:
        directory = next(d for d in catalog["directories"] if d["id"] == update["id"])
        card = next(row for row in directory["census"]["entries"] if row["profileUrl"] == update["profileUrl"])
        card.update({key: value for key, value in update.items() if key not in {"id", "profileUrl"}})
    sse_completion = load("cuhksz-sse-completion-20261111.json")
    catalog["sources"].extend(sse_completion["sources"])
    catalog["faculty"].extend(sse_completion["faculty"])
    people = {f["id"]: f for f in catalog["faculty"]}
    for update in sse_completion["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords"):
            person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
        known = {link["url"] for link in person.get("extraLinks", [])}
        person.setdefault("extraLinks", []).extend(link for link in update["extraLinks"] if link["url"] not in known)
    for update in sse_completion["leadUpdates"]:
        lead_by_url[update["url"]].update(update)
    duan_links = load("cuhksz-duan-research-links-20261115.json")
    person = people[duan_links["facultyId"]]
    assert person["universityId"] == "cuhksz"
    home, openings = duan_links["sources"]
    person["reviewedProfileUrl"] = home["url"]
    catalog["sources"].extend(duan_links["sources"])
    person["sourceIds"].extend([home["id"], openings["id"]])
    person["keywordSourceIds"].append(home["id"])
    person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + duan_links["researchKeywords"]))
    link = next(item for item in person["extraLinks"] if item["url"] == home["url"])
    link.update(bodyStatus="body_read", sourceId=home["id"], readNote="此前连接失败；2026-11-15已读取目标正文。")
    person["extraLinks"].append({"url": openings["url"], "label": "课题组招募说明",
                                 "parentSourceId": home["id"], "sourceId": openings["id"], "bodyStatus": "body_read"})
    person.setdefault("applicationNotes", []).append(duan_links["applicationNote"])
    life_categories = load("hkust-life-science-categories-20261111.json")
    catalog["sources"].append(life_categories["source"])
    catalog["directories"].append(life_categories["directory"])
    science = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == life_categories["parentUnitId"])
    science["staffEntries"].extend(life_categories["staffEntries"])
    life_research = load("hkust-life-science-research-20261111.json")
    catalog["sources"].extend(life_research["sources"])
    catalog["faculty"].extend(life_research["faculty"])
    people = {person["id"]: person for person in catalog["faculty"]}
    for update in life_research["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "keywordSourceIds", "researchKeywords"):
            person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
    life_leads = {lead["url"]: lead for entry in life_categories["staffEntries"] for lead in entry["profileLeads"]}
    life_census = life_categories["directory"]["census"]
    life_cards = {card["profileUrl"]: card for card in life_census["entries"]}
    reviewed_sources = []
    for update in life_research["rosterUpdates"]:
        lead = life_leads[update["url"]]
        card = life_cards[update["url"]]
        if update.get("facultyId"):
            lead.update(facultyId=update["facultyId"], researchReviewStatus="research_excerpt_and_directory_role_reviewed")
            card["facultyId"] = update["facultyId"]
        if update.get("profileSourceId"):
            lead.update(profileBodyStatus="body_read", bodySha256=update["bodySha256"])
            card.update(profileRead=True, reviewStatus="body_read")
            reviewed_sources.append(update["profileSourceId"])
    life_division = load("hkust-life-science-division-20261111.json")
    catalog["sources"].extend(life_division["sources"])
    for update in life_division["updates"]:
        url, faculty_id, source_id = update["url"], update["facultyId"], update["sourceId"]
        person = people[faculty_id]
        person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + [source_id]))
        if update["researchKeywords"]:
            person["keywordSourceIds"] = list(dict.fromkeys(person.get("keywordSourceIds", []) + [source_id]))
            person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + update["researchKeywords"]))
        life_leads[url].update(facultyId=faculty_id, researchReviewStatus="research_excerpt_and_directory_role_reviewed",
                               profileBodyStatus="body_read", bodySha256=update["bodySha256"])
        life_cards[url].update(facultyId=faculty_id, profileRead=True, reviewStatus="body_read")
        reviewed_sources.append(source_id)
    life_census["profilesRead"] = len(reviewed_sources)
    life_census["profilesFailed"] = life_census["observedTotal"] - len(reviewed_sources)
    life_census["pendingReasonCounts"] = {"not_read": life_census["profilesFailed"]}
    life_categories["directory"]["reviewSourceIds"] = reviewed_sources
    life_programme = load("hkust-life-science-programme-20261111.json")
    catalog["sources"].extend(life_programme["sources"])
    life_refs = [life_programme["sources"][0]["id"]]
    materials_refs = [life_programme["sources"][1]["id"]]
    life = program(life_programme["programId"], "hkust", "生命科学 MPhil/PhD", ["MPhil", "PhD"],
        "香港校区，2027/28秋季。可了解神经科学、癌症、细胞与发育生物学、结构生物学等方向。", "unknown",
        "先查看项目要求与相关教师研究方向。", life_refs,
        "MPhil须具认可学士或同等资格；PhD可凭表现优异学士，或满足规定的研究生学习经历申请。", life_refs,
        [deadline("秋季非本地申请截止", "2027-06-01", life_refs), deadline("秋季本地申请截止", "2027-07-15", life_refs)],
        life_refs, "分子医学、科学计算是培养方向；联合博士路线另看对应项目。")
    life.update(entryUrl=life_programme["entryUrl"], requirements=[
        {"label":"MPhil学历条件", "degrees":["MPhil"], "text":"须具认可院校学士学位或获准的同等资格。", "action":"对照自己的学历准备成绩单与学位证明。", "sourceIds":life_refs},
        {"label":"PhD学历条件", "degrees":["PhD"], "text":"须具表现优异的认可学士，或已完成至少一年全日制或两年兼读研究生学习并表现合格。", "action":"按实际学历路径核对博士申请条件。", "sourceIds":life_refs},
        {"label":"语言成绩", "text":"IELTS学术类总分6.5、各项5.5。TOEFL iBT在2026年1月21日前考试须80分，此日起须4.5分。须单次成绩，不接受居家考试；英语母语或英语授课学士的豁免另看原页。", "action":"按考试日期与类型核对成绩要求。", "sourceIds":life_refs},
        {"label":"申请材料", "text":"准备身份文件、成绩单与学位证明、院校评分制度、语言证明，以及两封学术推荐信。学部未标年说明另列平均成绩3或同等资格。", "action":"在当期申请系统核对材料格式并安排推荐人。", "sourceIds":materials_refs},
        {"label":"兼读与身份", "text":"持学生签证或入境许可的非本地学生不能在香港修读兼读研究学位。", "action":"按签证身份选择修读模式。", "sourceIds":life_refs}],
        finances=[{"id":"hkust-life-science-application-fee", "kind":"application_fee", "label":"申请费", "text":"研究学位申请费180港元。", "action":"在正式申请系统查看付款安排。", "sourceIds":life_refs, "rates":[]}])
    life["sourceIds"] = life_refs + materials_refs
    catalog["programs"].append(life)
    bsbe = load("hkustgz-bsbe-20261111.json")
    catalog["sources"].extend(bsbe["sources"])
    catalog["faculty"].extend(bsbe["faculty"])
    catalog["directories"].append(bsbe["directory"])
    systems = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == "hkustgz-3")
    systems["staffEntries"].extend(bsbe["staffEntries"])
    next(child for child in systems["children"] if child["name"] == "生命科学与生物医学工程").update(bsbe["childUpdate"])
    for update in bsbe["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            if field in update:
                person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
        person["identityNote"] = update["identityNote"]
    bsbe_ref = ["hkustgz-bsbe-phd-source-2027"]
    gz_requirements = ["gz-central-requirements"]
    gz_dates = ["gz-timeline"]
    bsbe_program = program("hkustgz-bsbe-phd-2027", "hkustgz", "生命科学与生物医学工程博士", ["PhD"],
        "广州校区，2027/28秋季。研究方向包括组织工程、分子与细胞生物学、精准医学和生物信息学。", "unknown",
        "可先查看学域师资和研究方向，再准备申请材料。", bsbe_ref,
        "按博士项目在研究生院系统递交。研究型硕士从红鸟硕士 MPhil (General) 入口申请。", bsbe_ref,
        [deadline("国际申请者校级截止", "2027-06-15", gz_dates, clock="23:59", degree="PhD"),
         deadline("中国申请者校级截止", "2027-07-15", gz_dates, clock="23:59", degree="PhD")],
        bsbe_ref + gz_dates + gz_requirements + ["hkustgz-bsbe-materials-20261111", "gz-scholarships-fees"],
        "学位及申请入口见2027/28项目目录，材料和截止日期见广州研究生院。")
    bsbe_program.update(entryUrl="https://pcc.hkust-gz.edu.cn/postgraduate/program-catalog", requirements=[
        {"label": "博士学历", "text": "认可学士且表现优异，或有至少一年全日制或两年非全日制的合格研究生学习经历。",
         "action": "按所走的学历路径准备证明。", "sourceIds": gz_requirements},
        {"label": "英语成绩", "text": "学术类雅思总分6.5、各项5.5。托福网考在2026年1月21日前考试须80分，当日起须4.5分。须单次成绩，居家考试不获接受。英语母语及英语授课学历豁免见原页。",
         "action": "按考试日期核对分数与豁免条件。", "sourceIds": gz_requirements},
        {"label": "申请材料", "text": "准备身份证明、完整高等教育成绩与学历文件、评分制度、语言证明、研究计划及过往研究经历。校级说明列2至5位推荐人。",
         "action": "对照申请系统检查项目表格与推荐人要求。", "sourceIds": ["hkustgz-bsbe-materials-20261111"]}],
        finances=[{"id": "hkustgz-bsbe-phd-application-fee", "kind": "application_fee", "label": "申请费",
                   "text": "申请费人民币150元。", "action": "在正式申请系统核对支付安排。",
                   "sourceIds": bsbe_ref, "rates": [{"value": 150, "currency": "CNY", "unit": "application", "basis": "intake",
                                                    "cycle": "2027/28", "condition": "2027/28博士申请"}]},
                  {"id": "hkustgz-bsbe-phd-tuition", "kind": "tuition", "label": "学费",
                   "text": "2027/28起，获研究生助学金的全日制研究生每学年人民币6万元，自费每学年人民币15万元。",
                   "action": "按录取及资助安排核对学费。", "sourceIds": ["gz-scholarships-fees"], "rates": []}])
    catalog["programs"].append(bsbe_program)
    systems_followup = load("hkustgz-systems-routes-and-labs-20261111.json")
    catalog["sources"].extend(systems_followup["sources"])
    catalog["faculty"].extend(systems_followup["faculty"])
    people.update({person["id"]: person for person in bsbe["faculty"] + systems_followup["faculty"]})
    for update in systems_followup["facultyUpdates"]:
        person = people[update["id"]]
        person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + update["sourceIds"]))
        if update["researchKeywords"]:
            for field, values in (("researchKeywords", update["researchKeywords"]), ("keywordSourceIds", update["sourceIds"])):
                person[field] = list(dict.fromkeys(person.get(field, []) + values))
    for update in systems_followup["linkUpdates"]:
        person = people[update["facultyId"]]
        link = next(link for link in person["extraLinks"] if link["url"] == update["url"])
        link.update({key: value for key, value in update.items() if key != "facultyId"})
    goto = systems_followup["rosterUpdate"]
    next(card for card in bsbe["directory"]["census"]["entries"] if card["profileUrl"] == goto["url"])["facultyId"] = goto["facultyId"]
    lead = next(lead for entry in bsbe["staffEntries"] for lead in entry["profileLeads"] if lead["url"] == goto["url"])
    lead.update(facultyId=goto["facultyId"], researchReviewStatus="research_excerpt_and_directory_role_reviewed")
    lead.pop("reviewNote", None)
    for route in systems_followup["routes"]:
        route_refs = [route["sourceId"]]
        route_id = route["id"]
        route_program = program(route_id, "hkustgz", route["name"], ["PhD"], route["scope"], "unknown",
            bsbe_program["contact"]["text"], route_refs, bsbe_program["selection"]["text"], route_refs,
            bsbe_program["deadlines"], route_refs + bsbe_program["sourceIds"][1:], bsbe_program["evidenceNote"])
        route_program.update(entryUrl=bsbe_program["entryUrl"], requirements=bsbe_program["requirements"], finances=[
            {**fee, "id": f"{route_id}-{fee['kind'].replace('_', '-')}",
             "sourceIds": route_refs if fee["kind"] == "application_fee" else fee["sourceIds"]}
            for fee in bsbe_program["finances"]])
        catalog["programs"].append(route_program)
    systems_rosters = load("hkustgz-intr-smmg-rosters-20261111.json")
    for field in ("sources", "faculty", "directories"):
        catalog[field].extend(systems_rosters[field])
    systems["staffEntries"].extend(systems_rosters["staffEntries"])
    for update in systems_rosters["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
        person["identityNote"] = " ".join(filter(None, (person.get("identityNote"), update["additionalIdentityNote"])))
    reviewed_links = load("hkustgz-intr-smmg-reviewed-links-20261111.json")
    catalog["sources"].extend(reviewed_links["sources"])
    new_systems_people = {person["id"]: person for person in systems_rosters["faculty"]}
    for update in reviewed_links["linkUpdates"]:
        person = new_systems_people[update["facultyId"]]
        link = next(link for link in person["extraLinks"] if
                    (link["url"], link["parentSourceId"]) == (update["url"], update["parentSourceId"]))
        link.update(bodyStatus=update["bodyStatus"], sourceId=update["sourceId"], readNote=update["readNote"])
        person["sourceIds"].append(update["sourceId"])

    eee = load("polyu-eee-20261111.json")
    for field in ("sources", "faculty", "directories"):
        catalog[field].extend(eee[field])
    engineering = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == "polyu-4")
    engineering.setdefault("staffEntries", []).extend(eee["staffEntries"])
    for update in eee["stableDirectoryUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "directorySourceIds"):
            person[field] = list(dict.fromkeys(person.get(field, []) + [update["directoryId"]]))
    for update in eee["stableResearchUpdates"]:
        person = people[update["id"]]
        person["sourceIds"].append(update["profileSourceId"])
        person["keywordSourceIds"].append(update["profileSourceId"])
        person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + update["terms"]))
        person["academicUnitIds"] = list(dict.fromkeys(person.get("academicUnitIds", []) + ["polyu-4"]))
        eee_note = "电机及电子工程学系名录另列此档案。该学系个人页与数据科学及人工智能学系档案共享同一个 PolyU Scholars Hub 个人入口。"
        person["identityNote"] = " ".join(filter(None, (person.get("identityNote"), eee_note)))
    eee_page = ["polyu-eee-20261111-programme"]
    eee_fee = ["polyu-eee-20261111-fee"]
    eee_tuition = ["polyu-eee-20261111-tuition"]
    eee_programme = program(
        "polyu-eee-rpg-sept-2027", "polyu", "电机及电子工程研究学位", ["MPhil", "PhD"],
        "2027 年 9 月入学，可全日制或兼读。方向涵盖通信与信息安全、光子器件、电力能源、智能出行、微电子与量子、人工智能与机器人。",
        "recommended", "先联系研究方向相符的意向导师，再准备网申。", beee_procedure + eee_page,
        "准备研究计划、个人陈述及学历证明，并安排两位学术推荐人。", eee_page,
        [deadline("学系申请截止", "2027-05-31", eee_page)],
        eee_page + beee_eligibility + beee_procedure + eee_fee + eee_tuition,
        "日期适用于 2027 年 9 月 MPhil 和 PhD。HKPFS 另有申请安排。")
    eee_programme.update(
        entryUrl="https://www.polyu.edu.hk/study/pg/rpg/2027/eee",
        requirements=beee_programme["requirements"][:2] + [
            {"label": "申请材料", "text": "提交简历、个人陈述、研究计划、各段学历和成绩证明，以及两份学术推荐。拟任导师不能作为学术推荐人。",
             "action": "联系两位熟悉你学术表现的推荐人，核对院校邮箱及材料。", "sourceIds": eee_page},
            {"label": "英语证明", "text": "没有获认可的英语授课学位时，校级要求学术类雅思总分 6.5 或托福网考 80，成绩两年内有效。",
             "sourceIds": beee_eligibility},
        ],
        finances=[
            {"id": "polyu-eee-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "在校方网申系统核对缴费。", "sourceIds": eee_fee,
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake",
                        "cycle": "2027/28", "condition": "MPhil / PhD"}]},
            {"id": "polyu-eee-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 全日制无助学金每年 99,000 港元。有助学金的全日制或兼读每年 49,500 港元。录取后另有注册费及抵扣安排。",
             "action": "按录取及资助条件核对学费和注册费。", "sourceIds": eee_tuition,
             "rates": [{"value": value, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                        "cycle": "2027/28", "condition": condition}
                       for value, condition in [(99000, "全日制无助学金"), (49500, "全日制有助学金或兼读")]]},
        ])
    catalog["programs"].append(eee_programme)
    cuhk_ee = load("cuhk-ee-20261111.json")
    catalog["sources"].extend(cuhk_ee["sources"])
    ee_page = ["cuhk-ee-20261111-programme"]
    ee_general = ["cuhk-ee-20261111-eligibility"]
    ee_fees = ["cuhk-gs-fees"]
    cuhk_ee_programme = program(
        "cuhk-ee-rpg-2027", "cuhk", "电子工程研究学位", ["MPhil", "PhD"],
        "2027/28 香港校区。可探索机器人与感知、多媒体与信号处理、集成电路与系统、固态电子与光子学。",
        "unknown", "先看项目材料和研究组方向，再向学系核对联系导师的安排。", ee_page,
        "准备简历、研究成果材料及相关证明。博士申请另需英文研究或目的陈述。", ee_page,
        [deadline("主轮申请截止", "2026-12-01", ee_page),
         deadline("补录轮截止（视学额）", "2027-03-31", ee_page)],
        ee_page + ee_general + ee_fees,
        "补录视学额安排。申请博士奖学金 HKPFS 请分别核对 RGC 和中大两项提交时间。")
    cuhk_ee_programme.update(
        entryUrl="https://www.gs.cuhk.edu.hk/programmes/engineering/mphil-phd-electronic-engineering",
        requirements=[
            {"label": "MPhil 学历要求", "degrees": ["MPhil"],
             "text": "通常须持认可院校二等荣誉或以上学士，或认可荣誉课程学士平均成绩 B 或以上，或同等资格。",
             "sourceIds": ee_general},
            {"label": "博士方向学历要求", "degrees": ["PhD"],
             "text": "可凭认可硕士申请，也可按研究院列出的荣誉学士、B 或以上成绩或同等专业资格路线申请。",
             "sourceIds": ee_general},
            {"label": "专业背景与 GRE", "text": "通常为电子工程、计算机工程、含电子方向的物理或相关专业。学系强烈建议非香港大学毕业生提交 GRE General。",
             "sourceIds": ee_page},
            {"label": "申请材料", "text": "提交简历、研究成果清单或相关资料，以及奖项与其他证明（如适用）。",
             "sourceIds": ee_page},
            {"label": "博士研究陈述", "degrees": ["PhD"], "text": "另交约 600 至 800 英文词的研究或目的陈述。",
             "sourceIds": ee_page},
            {"label": "英语要求", "text": "可用符合要求的英语授课学位或认可成绩。学术类雅思 6.5，托福 79/120 或 4.5/6；雅思和托福成绩有效期为两年，其他认可路径见研究院。",
             "sourceIds": ee_general},
        ],
        finances=[
            {"id": "cuhk-ee-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "每个项目申请费为 500 港元。", "action": "在研究院网申核对费用及缴费安排。", "sourceIds": ee_fees,
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "basis": "intake",
                        "cycle": "2027/28", "condition": "MPhil / PhD"}]},
            {"id": "cuhk-ee-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 学费为每年 49,500 港元，适用于全日制和兼读。",
             "action": "打开研究院费用页核对学费和适用的减免。", "sourceIds": ee_page + ee_fees,
             "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                        "cycle": "2027/28", "condition": "所有修读模式"}]},
        ])
    catalog["programs"].append(cuhk_ee_programme)
    ie = load("cuhk-ie-20261111.json")
    catalog["sources"].extend(ie["sources"])
    catalog["faculty"].extend(ie["faculty"])
    catalog["directories"].append(ie["directory"])
    ie_followups = load("cuhk-ie-profile-followups-20261124.json")
    catalog["sources"].extend(ie_followups["sources"])
    catalog["faculty"].extend(ie_followups["faculty"])
    ie["directory"]["reviewSourceIds"].extend(source["id"] for source in ie_followups["sources"])
    ie_census = ie["directory"]["census"]
    ie_entries = {entry["profileUrl"]: entry for entry in ie_census["entries"]}
    for update in ie_followups["updates"]:
        assert ie_entries[update["profileUrl"]]["reviewStatus"] == "not_read"
        ie_entries[update["profileUrl"]].update(update)
    ie_census["profilesRead"] = sum(entry["profileRead"] for entry in ie_census["entries"])
    ie_census["profilesFailed"] = ie_census["observedTotal"] - ie_census["profilesRead"]
    ie_census["pendingReasonCounts"] = {"access_failed": ie_census["profilesFailed"]}
    ie["directory"]["coverageNotes"] = (
        "院系所列常规、关联、兼任、荣休及纪念条目均按原身份保留。"
        "个人页和落地研究网站的核对结果分别记录。"
    )
    ie_parent = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == "cuhk-4")
    ie_parent.setdefault("staffEntries", []).extend(ie["staffEntries"])
    for update in ie["facultyUpdates"]:
        person = people[update["id"]]
        for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords"):
            person[field] = list(dict.fromkeys(person.get(field, []) + update[field]))
        person["identityNote"] = " ".join(filter(None, (person.get("identityNote"), update["identityNote"])))
    ie_page = ["cuhk-ie-20261111-programme"]
    ie_admission = ["cuhk-ie-20261111-admission"]
    ie_programme = program(
        "cuhk-ie-rpg-2027", "cuhk", "信息工程研究学位", ["MPhil", "PhD"],
        "2027/28 香港校区。方向涵盖人工智能与多媒体、网络安全、信息论与编码、互联网、光通信及无线通信。",
        "unknown", "先核对项目要求和研究方向。导师及资助安排须与学系确认。", ie_admission,
        "两页研究或目的陈述，以及列明研究项目和成果的简历。可能安排面试。", ie_page,
        [deadline("主轮截止（建议11月15日前提交）", "2026-12-01", ie_page + ie_admission),
         deadline("补录截止（视学额）", "2027-03-31", ie_page + ie_admission)],
        ie_page + ie_admission + ee_general + ee_fees,
        "11月15日是学系希望收到申请及开始审阅的时间，主轮正式截止为12月1日。")
    ie_programme.update(
        entryUrl="https://www.ie.cuhk.edu.hk/programmes/mphil-phd-in-information-engineering/admission-to-mphil-phd/",
        requirements=[
            {"label": "学历与专业", "text": "通常须计算机、信息、电子或相关工程和理科的二等荣誉学士，或荣誉课程学士平均成绩 B 或以上，或同等资格。预计本学年毕业者可获有条件录取。",
             "sourceIds": ie_admission},
            {"label": "研究陈述与简历", "text": "所有申请均交两页研究或目的陈述，并在简历列明研究领域、研究项目和发表成果。",
             "sourceIds": ie_page + ie_admission},
            {"label": "博士推荐报告", "degrees": ["PhD"], "text": "全日制研究博士须邀请至少三位推荐人完成保密推荐报告。",
             "sourceIds": ie_admission},
            {"label": "硕士推荐报告", "degrees": ["MPhil"], "text": "安排两位推荐人完成保密推荐报告。",
             "sourceIds": ie_admission},
            {"label": "学历材料与提交", "text": "网申上传完整成绩单、评分制度、学历及身份等证明。学系另要求发送材料电子副本，并邮寄指定原件。",
             "action": "按学系清单检查扫描件、原件、密封及内地学历核验要求。", "sourceIds": ie_admission},
            {"label": "英语证明", "text": "研究院认可英语授课学位及其他英语能力途径。学术类雅思 6.5，托福 79/120 或 4.5/6，成绩两年有效。",
             "sourceIds": ee_general},
        ],
        finances=[{**fee, "id": fee["id"].replace("cuhk-ee-", "cuhk-ie-"),
                   "sourceIds": ie_page + ee_fees if fee["kind"] == "tuition" else ee_fees}
                  for fee in cuhk_ee_programme["finances"]])
    catalog["programs"].append(ie_programme)
    http_research = load("cuhksz-three-http-20261115.json")
    for update in http_research["updates"]:
        person = next(row for row in catalog["faculty"] if row["id"] == update["facultyId"])
        assert person["universityId"] == "cuhksz"
        source = update["source"]
        link = next(row for row in person["extraLinks"] if row["url"] == update["linkUrl"]
                    and row["parentSourceId"] == source["parentSourceId"])
        assert link["bodyStatus"] == "not_read"
        catalog["sources"].append(source)
        person["sourceIds"].append(source["id"])
        person["keywordSourceIds"].append(source["id"])
        person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + update["researchKeywords"]))
        link.update(bodyStatus="body_read", sourceId=source["id"],
                    readNote="原HTTP地址已核读正文，可从校方个人页核对。")
    physics_admissions = load("hkust-physics-nsnt-20261116.json")
    for update in physics_admissions["programmes"]:
        route = next(row for row in catalog["programs"] if row["id"] == update["id"])
        source = update["source"]
        catalog["sources"].append(source)
        refs = [source["id"]]
        route.update(cycle=CYCLE, cycleVerified=True, entryUrl=source["url"],
                     scope="香港校区，2027/28 秋季。全日制或兼读；持学生签证或入境许可的非本地学生不可兼读。",
                     evidenceNote="校方目录另列 2026/27 春季，日期不适用于本卡。博士奖学金申请另有步骤。")
        route["sourceIds"] = refs + route["sourceIds"] + [update["tuitionSourceId"]]
        route["deadlines"] = [deadline("秋季非本地申请截止", "2027-06-01", refs),
                             deadline("秋季本地申请截止", "2027-07-15", refs)]
        route["requirements"] = [
            {"label": "MPhil 学历", "text": "认可院校学士学位或认可的同等资格。", "action": "准备学位与成绩证明。", "sourceIds": refs, "degrees": ["MPhil"]},
            {"label": "PhD 学历", "text": "认可院校学士学位及优秀成绩，或证明全日制至少一年、兼读至少两年的研究生阶段学习达到要求。", "action": "按自己的学历路径核对证明。", "sourceIds": refs, "degrees": ["PhD"]},
            {"label": "英语", "text": "学术 IELTS 总分 6.5、各单项至少 5.5；TOEFL iBT 在 2026 年 1 月 21 日前考试为 80，自当天起为 4.5。学校还列纸笔考试及豁免条件。", "action": "核对考试日期、单次成绩和授课语言证据；不接受居家考试。", "sourceIds": refs},
        ] + route["requirements"][-1:]
        if update["hasScientificComputation"]:
            route["requirements"].append({"label": "科学计算方向", "text": "该方向须在网申中选择对应选项。", "action": "申请时确认选择的是物理科学计算方向。", "sourceIds": refs})
        route["finances"].extend([
            {"id": route["id"] + "-application-fee", "kind": "application_fee", "label": "申请费", "text": "180 港元。", "action": "在申请系统核对付款。", "sourceIds": refs,
             "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "申请时缴付"}]},
            {"id": route["id"] + "-tuition", "kind": "tuition", "label": "学费", "text": "2027/28 学年每年 49,500 港元，适用于全日制及兼读研究学位。", "action": "按入学年份查看教务处收费说明。", "sourceIds": [update["tuitionSourceId"]],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
        ])
    cee = load("polyu-cee-20261116.json")
    route = next(row for row in catalog["programs"] if row["id"] == cee["programId"])
    source = cee["sources"][0]
    catalog["sources"].append(source)
    refs = [source["id"]]
    tuition_refs = ["polyu-eee-20261111-tuition"]
    requirements_refs = ["polyu-rpg-requirements"]
    route.update(cycle=cee["cycle"], cycleVerified=True, entryUrl=source["url"],
                 scope="香港校区土木及环境工程学系，2027 年 9 月常规研究学位，全日制或兼读。",
                 evidenceNote="一月、五月只受理导师提出的个别申请；九月常规截止不适用于博士奖学金申请。")
    route["sourceIds"] = refs + route["sourceIds"] + tuition_refs + requirements_refs
    route["contact"].update(text="建议先联系潜在导师，有意向人选可在网申填写姓名。",
                            sourceIds=refs + route["contact"]["sourceIds"])
    route["deadlines"] = [deadline("2027 年 9 月入学截止", "2027-05-31", refs)]
    for item in route["requirements"][:3]:
        item["sourceIds"] = list(dict.fromkeys(item["sourceIds"] + requirements_refs))
    route["requirements"][3] = {"label": "推荐、研究计划和学历文件", "text": "需两份学术推荐报告、使用指定表格的研究计划，以及已有学位及成绩证明。", "action": "从项目页打开研究计划表，并安排两位学术推荐人。", "sourceIds": refs}
    route["finances"][1].update(label="学费按学习模式和助学金核",
        text="2027/28 全日制无助学金每年 99,000 港元；全日制有助学金或兼读每年 49,500 港元。接受录取后另缴注册费 15,000 港元，可抵学费。个人资助和豁免以批准为准。",
        sourceIds=tuition_refs + route["finances"][1]["sourceIds"])
    route["finances"][1]["rates"].extend(
        {"value": value, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": condition}
        for value, condition in [(99000, "全日制无助学金"), (49500, "全日制有助学金"), (49500, "兼读")])
    dase = load("hku-dase-admissions-20261116.json")
    route = next(row for row in catalog["programs"] if row["id"] == dase["programId"])
    catalog["sources"].extend(dase["sources"])
    area_source, proposal_source, mphil_source, phd3_source, phd4_source, fees_source = (source["id"] for source in dase["sources"])
    periods = [area_source, "HKU-CENTRAL-PERIOD"]
    language = ["hku-central-language"]
    route.update(cycle=CYCLE, cycleVerified=True,
                 scope="香港大学工学院数据与系统工程学系，2027/28 研究型硕博，时间采用研究院校级轮次。",
                 evidenceNote="院系可能提前审理。两轮补录仅在主轮后仍有余位时考虑，不能视为当前有余位。")
    route["sourceIds"] = list(dict.fromkeys(periods + [proposal_source, mphil_source, phd3_source, phd4_source, fees_source] + language + route["sourceIds"]))
    route["deadlines"] = [
        deadline("校级主轮截止", "2026-12-01", periods, clock="23:59"),
        deadline("校级第一轮补录截止（视余位）", "2027-04-30", periods, clock="23:59"),
        deadline("校级第二轮补录截止（视余位）", "2027-08-31", periods, clock="23:59"),
    ]
    hku_engineering_requirements = [
        {"label": "MPhil 学历", "text": "校级要求为认可大学的荣誉学士或同等资格。", "action": "检查学位证明与同等资格说明。", "sourceIds": [mphil_source], "degrees": ["MPhil"]},
        {"label": "PhD 学历", "text": "三年制通常要求荣誉学士及研究型硕士或同等资格；四年制可凭荣誉学士加授课型硕士（或同等资格），也可凭一等荣誉学士或同等资格。", "action": "按申请学制准备学历与成绩证明。", "sourceIds": [phd3_source, phd4_source], "degrees": ["PhD"]},
        {"label": "工学院研究计划", "text": "按研究院工学院栏准备研究计划，完整材料与学历条件见申请系统。", "action": "打开工学院研究计划表，准备题目、问题和方法。", "sourceIds": [proposal_source], "url": next(s["url"] for s in dase["sources"] if s["id"] == proposal_source)},
        {"label": "语言成绩", "text": "适用英语证明要求时，IELTS Academic 总分至少 6.5、各项至少 6；TOEFL iBT 2026 年 1 月 21 日前至少 85，从该日开始至少 4.5。两年内一次考试，按校方要求由考试机构送分。", "action": "核考试日期、成绩有效期及送分要求。", "sourceIds": language},
    ]
    route["requirements"][:1] = hku_engineering_requirements
    hku_common_finances = [
        {"id": "hku-dase-2027-application-fee", "kind": "application_fee", "label": "申请费", "text": "研究院费用页现列 780 港元，由网申系统收取。", "action": "提交前核对网申实际金额。", "sourceIds": [fees_source],
         "rates": [{"value": 780, "currency": "HKD", "unit": "application", "basis": "page_reference", "cycle": None, "condition": "校级费用页当前列示"}]},
        {"id": "hku-dase-2027-tuition", "kind": "tuition", "label": "学费", "text": "2027/28 学年全日制每年 49,500 港元，符合条件的本地全日制学生可获豁免。兼读请向研究院核当期费率。", "action": "按学年、学习模式及资格核算学费。", "sourceIds": [fees_source],
         "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制"}]},
    ]
    route["finances"] = hku_common_finances
    # Civil explicitly refers applicants to the graduate school.
    civil = next(row for row in catalog["programs"] if row["id"] == "hku-civil-rpg-2027")
    civil["requirements"] = list(hku_engineering_requirements)
    civil["finances"] = [{**item, "id": item["id"].replace("hku-dase-", "hku-civil-")}
                         for item in hku_common_finances]
    civil["sourceIds"] = list(dict.fromkeys(civil["sourceIds"]
        + [ref for item in civil["requirements"] + civil["finances"] for ref in item["sourceIds"]]))
    hku_ece_sources = load("hku-ece-admissions-20261122.json")["sources"]
    catalog["sources"].extend(hku_ece_sources)
    ece_rpg, ece_areas, ece_research = (source["id"] for source in hku_ece_sources)
    ece_period = [ece_areas, "HKU-CENTRAL-PERIOD"]
    hku_ece = program(
        "hku-ece-rpg-2027", "hku", "电机与计算机工程研究学位", ["MPhil", "PhD"],
        "香港大学工学院，2027/28 校级申请轮次。原电机电子工程系于 2026 年 2 月更名。",
        "recommended", "可先从学系研究主题页寻找意向导师，再按研究院流程提交。", [ece_rpg, ece_research],
        "学系可能安排资格考试或面试。普通申请使用校级轮次，留意学系个别通知。", [ece_rpg, *ece_period],
        [
            deadline("校级主轮截止", "2026-12-01", ece_period, clock="23:59"),
            deadline("校级第一轮补录截止（视余位）", "2027-04-30", ece_period, clock="23:59"),
            deadline("校级第二轮补录截止（视余位）", "2027-08-31", ece_period, clock="23:59"),
        ],
        [ece_rpg, ece_research, *ece_period],
        "院系可提前审理。校级补录仅在主轮后仍有学额时考虑。",
    )
    hku_ece["entryUrl"] = hku_ece_sources[0]["url"]
    hku_ece["requirements"] = list(hku_engineering_requirements)
    hku_ece["requirements"][-1] = {
        **hku_engineering_requirements[-1],
        "text": hku_engineering_requirements[-1]["text"] + " 系页的 85 分未区分考试日期，请按研究院日期规则核对。",
        "sourceIds": [*language, ece_rpg],
    }
    hku_ece["finances"] = [{**item, "id": item["id"].replace("hku-dase-", "hku-ece-")}
                           for item in hku_common_finances]
    hku_ece["sourceIds"].extend(dict.fromkeys(ref for item in hku_ece["requirements"] + hku_ece["finances"]
                                           for ref in item["sourceIds"] if ref not in hku_ece["sourceIds"]))
    catalog["programs"].append(hku_ece)
    mse_admissions = load("hku-mse-admissions-20261128.json")
    catalog["sources"].extend(mse_admissions["sources"])
    mse_areas, mse_teaching = (source["id"] for source in mse_admissions["sources"])
    mse_period = [mse_areas, "HKU-CENTRAL-PERIOD"]
    mse = program(
        "hku-mse-rpg-2027", "hku", "材料与能源研究学位", ["MPhil", "PhD"],
        "香港大学工学院材料与能源学系，采用 2027/28 校级申请轮次。研究领域包括材料科学、能源与可持续技术、先进制造。",
        "unknown", "院系详情页仍待更新，是否需要先联系导师请按学系说明确认。", [mse_teaching, "hku-mse-rpg-20261106"],
        "研究院列该系为研究型研究生招生单位，按网申所选单位提交。院系审理细节待核。", [mse_areas, mse_teaching],
        [deadline("校级主轮截止", "2026-12-01", mse_period, clock="23:59"),
         deadline("校级第一轮补录截止（视余位）", "2027-04-30", mse_period, clock="23:59"),
         deadline("校级第二轮补录截止（视余位）", "2027-08-31", mse_period, clock="23:59")],
        [*mse_period, mse_teaching, "hku-mse-rpg-20261106"],
        "校级补录以主轮后仍有学额为前提。院系具体要求、导师接收和当前余位待核。",
    )
    mse["entryUrl"] = mse_admissions["sources"][0]["url"]
    mse["requirements"] = list(hku_engineering_requirements)
    mse["finances"] = [{**item, "id": item["id"].replace("hku-dase-", "hku-mse-")}
                       for item in hku_common_finances]
    mse["sourceIds"] = list(dict.fromkeys(mse["sourceIds"]
        + [ref for item in mse["requirements"] + mse["finances"] for ref in item["sourceIds"]]))
    catalog["programs"].append(mse)
    chemistry = load("hku-chemistry-admissions-20261129.json")
    catalog["sources"].extend(chemistry["sources"])
    chem_eligibility, chem_process, chem_fees = (item["id"] for item in chemistry["sources"])
    chem_period = ["HKU-CENTRAL-PERIOD"]
    chem = program(
        "hku-chemistry-rpg-2027", "hku", "化学研究学位", ["MPhil", "PhD"],
        "香港大学理学院化学系常规 MPhil 与 PhD，采用研究院 2027/28 校级申请轮次。",
        "recommended", "化学系建议申请前联系一位或多位意向导师。", [chem_process],
        "经港大研究院统一网申，上传学历证明、完整成绩单和研究计划。", [chem_process],
        [deadline("校级主轮截止", "2026-12-01", chem_period, clock="23:59"),
         deadline("校级第一轮补录截止（视余位）", "2027-04-30", chem_period, clock="23:59"),
         deadline("校级第二轮补录截止（视余位）", "2027-08-31", chem_period, clock="23:59")],
        [chem_eligibility, chem_process, chem_fees, *chem_period, fees_source],
        "学系录取说明未标年份。补录视主轮后的学额，申请前请核对学系及研究院通知。",
    )
    chem["entryUrl"] = chemistry["sources"][1]["url"]
    chem["requirements"] = [
        {"label": "MPhil 学历", "text": "理学学士二级甲等荣誉或同等资格。",
         "action": "核对学历等级并准备学历证明。", "sourceIds": [chem_eligibility], "degrees": ["MPhil"]},
        {"label": "PhD 学历", "text": "系页列三年制须有研究型 MPhil 或同等资格，四年制须有一等荣誉理学学士或同等资格。",
         "action": "有其他学历组合时，先向化学系确认可申请的学制。", "sourceIds": [chem_eligibility], "degrees": ["PhD"]},
        {"label": "成绩单与研究计划", "text": "上传本科及研究生阶段的学历证明、完整成绩单和研究计划。",
         "action": "按化学系申请页提供的表格和研究院网申要求准备。", "sourceIds": [chem_process]},
        {**hku_engineering_requirements[-1], "sourceIds": [*language, chem_eligibility]},
    ]
    chem["sourceIds"].extend(language)
    chem["finances"] = [
        {**hku_common_finances[0], "id": "hku-chemistry-2027-application-fee", "rates": [],
         "text": "化学系页面列 600 港元，研究院收费页列 780 港元。请以研究院网申实付金额为准。",
         "sourceIds": [fees_source, chem_process, chem_fees]},
        {**hku_common_finances[1], "id": "hku-chemistry-2027-tuition", "sourceIds": [fees_source, chem_fees]},
    ]
    catalog["programs"].append(chem)
    hku_hkust_stem = load("hku-hkust-stem-admissions-20261129.json")
    catalog["sources"].extend(hku_hkust_stem["sources"])
    hku_phys_ref, hku_bio_ref, hkust_aes_ref, hkust_espm_ref = (item["id"] for item in hku_hkust_stem["sources"])
    hku_science_base_reqs = [hku_engineering_requirements[0], hku_engineering_requirements[1], hku_engineering_requirements[3]]
    hku_central_deadlines = [
        deadline("校级主轮截止", "2026-12-01", chem_period, clock="23:59"),
        deadline("校级第一轮补录截止（视余位）", "2027-04-30", chem_period, clock="23:59"),
        deadline("校级第二轮补录截止（视余位）", "2027-08-31", chem_period, clock="23:59"),
    ]
    hku_physics = program(
        "hku-physics-rpg-2027", "hku", "物理学研究学位", ["MPhil", "PhD"],
        "香港大学理学院物理学系 MPhil 与 PhD，涵盖天体物理、原子光学与量子物理、凝聚态与材料物理及核与粒子物理；采用研究院 2027/28 校级申请轮次。",
        "recommended", "物理学系鼓励申请者直接联系意向导师了解具体研究项目，并欢迎参观实验室。", [hku_phys_ref],
        "经港大研究院（Graduate School）统一网申并按研究院与学系流程审核。", [hku_phys_ref, *chem_period],
        hku_central_deadlines,
        [hku_phys_ref, *chem_period, fees_source, *language, mphil_source, phd3_source, phd4_source],
        "系页所列 2026/27 项目册与奖学金参考标准不能直接套用为 2027/28 必获待遇；补录视主轮后学额。",
    )
    hku_physics["entryUrl"] = hku_hkust_stem["sources"][0]["url"]
    hku_physics["requirements"] = [
        *hku_science_base_reqs,
        {"label": "学系研讨会与具体要求", "text": "物理学系要求参与并在学术研讨会上作报告，以及其他学系具体培养要求。",
         "action": "申请前联系意向导师并核对物理学系与研究院最新说明。", "sourceIds": [hku_phys_ref]},
    ]
    hku_physics["finances"] = [
        {**item, "id": item["id"].replace("hku-dase-", "hku-physics-")} for item in hku_common_finances
    ] + [
        {"id": "hku-physics-pgs-reference", "kind": "studentship", "label": "研究生奖学金参考（旧年度口径）",
         "text": "系页在 2026/27 说明中提及，具二级甲等荣誉或以上学士的全日制 MPhil/PhD 通常可获考虑研究生奖学金（页面列 19,135 港元/月）；2027/28 实际标准与获批资格以研究院审核为准。",
         "action": "在港大研究院官网核对 2027/28 奖学金标准与条件。", "sourceIds": [hku_phys_ref], "rates": []},
    ]
    catalog["programs"].append(hku_physics)

    hku_biosch = program(
        "hku-biosciences-rpg-2027", "hku", "生物科学研究学位", ["MPhil", "PhD"],
        "香港大学理学院生物科学学院 MPhil（2 年）与 PhD（3 或 4 年），分生态与生物多样性、分子与细胞生物学两大方向；采用研究院 2027/28 校级申请轮次。",
        "recommended", "学院强烈建议先浏览各研究方向教师页面并电邮联系意向导师，确认当年是否招收新生及匹配度，再共同拟定研究课题。", [hku_bio_ref],
        "经港大研究院统一网申并按研究院与学院流程审核。", [hku_bio_ref, *chem_period],
        hku_central_deadlines,
        [hku_bio_ref, *chem_period, fees_source, *language, mphil_source, phd3_source, phd4_source],
        "学院页未单列 2027/28 截止日期与收费，采用港大研究院校级轮次及费用口径；补录视主轮后学额。",
    )
    hku_biosch["entryUrl"] = hku_hkust_stem["sources"][1]["url"]
    hku_biosch["requirements"] = [
        *hku_science_base_reqs,
        {"label": "学院课程与研讨会要求", "text": "须修读两门必修课与两门选修课，参与并在研讨会上作报告（MPhil 亦含指导学习）。",
         "action": "先电邮联系意向导师拟定课题，再按港大研究院网申清单准备材料。", "sourceIds": [hku_bio_ref]},
    ]
    hku_biosch["finances"] = [
        {**item, "id": item["id"].replace("hku-dase-", "hku-biosciences-")} for item in hku_common_finances
    ]
    catalog["programs"].append(hku_biosch)
    marine = load("hkust-marine-science-admissions-20261129.json")
    catalog["sources"].extend(marine["sources"])
    marine_refs = [item["id"] for item in marine["sources"]]
    marine_catalogue = [marine_refs[0]]
    marine_dept_refs = marine_refs[1:4]
    marine_materials = [marine_refs[4], marine_refs[3]]
    marine_route = next(row for row in catalog["programs"] if row["id"] == "hkust-mes-rpg-2027")
    marine_route.update(
        scope="香港校区海洋科学系，2027/28 秋季；全日制和兼读分开核对。持学生签证或入境许可的非本地学生不可兼读。",
        contact={
            "status": "unknown",
            "text": "海洋科学系培养页与招生页均引向霍英东研究生院网申，未另列申请前必须先联系导师或当期余位要求。",
            "sourceIds": [marine_refs[0], *marine_dept_refs],
        },
        selection={
            "text": "经港科大霍英东研究生院网申，滚动审理。香港博士奖学金另有 RGC 与港科大两步申请。",
            "sourceIds": [marine_refs[0], marine_refs[3]],
        },
        deadlines=[
            deadline("秋季非本地申请截止", "2027-06-01", marine_catalogue),
            deadline("秋季本地申请截止", "2027-07-15", marine_catalogue),
            deadline("HKPFS 第一步：研究资助局", "2026-12-01", marine_catalogue, clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 第二步：港科大", "2026-12-01", marine_catalogue, clock="23:59", degree="PhD", route="HKPFS"),
        ],
        evidenceNote="研究学位与联合博士培养分开，2026/27 春季入学另列，不能使用本卡的秋季截止日期；不套用授课型项目或广州校区要求。",
        requirements=[
            {"label": "MPhil 学历与学制", "degrees": ["MPhil"],
             "text": "认可院校学士学位或同等资格。标准修读年限为全日制 2 年、兼读 4 年。",
             "action": "准备学历与成绩证明并核对修读模式。", "sourceIds": marine_catalogue},
            {"label": "PhD 学历与学制", "degrees": ["PhD"],
             "text": "认可院校学士且成绩优异，或在研究生阶段全日制至少一年、兼读至少两年并表现合格。具相关研究硕士通常全日制 3 年、其余 4 年；兼读 6 年。",
             "action": "按自己适用的学历路径准备证明并核对学制。", "sourceIds": marine_catalogue},
            {"label": "英语成绩",
             "text": "IELTS 学术类总分至少 6.5、各项至少 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试须 80 分，自该日起须 4.5 分（亦列 pBT 550 / 修订纸笔 60）。须单次成绩且不接受居家考试；英语母语或英语授课学士豁免另核。",
             "action": "按实际考试日期、考试类型与适用豁免核对。", "sourceIds": marine_catalogue},
            {"label": "申请材料与学术推荐",
             "text": "网申扫描上传身份证明、完整高等教育成绩单与学位证、学校评分制度说明、英语证明、研究计划与过往研究经历，并提名 2 至 5 位学术推荐人在线填报。申请阶段无须邮寄纸质正本，除非项目办公室另行要求。",
             "action": "按霍英东研究生院材料清单准备扫描件并提前联系 2 至 5 位推荐人。", "sourceIds": marine_materials},
            {"label": "兼读与签证身份",
             "text": "本地与非本地的截止日期分别列出；持学生签证或入境许可的非本地学生不能在香港修读兼读研究学位。",
             "action": "按签证身份与修读模式核对申请安排。", "sourceIds": marine_catalogue},
        ],
        finances=[
            {"id": "hkust-mes-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "180 港元。", "action": "在申请系统核对付款。",
             "sourceIds": marine_catalogue,
             "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "经网申缴付"}]},
            {"id": "hkust-mes-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 学年每年 49,500 港元，全日制及兼读适用。", "action": "按入学学年核对教务处费率。",
             "sourceIds": ["hkust-amc-2027-tuition"],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
        ],
    )
    marine_route["sourceIds"] = list(dict.fromkeys(marine_route["sourceIds"] + marine_refs + ["hkust-amc-2027-tuition"]))
    ece_directory = next(d for d in catalog["directories"] if d["id"] == "wide-dir-hku-ece")
    ece_directory.setdefault("reviewSourceIds", []).extend([ece_areas, ece_research])
    for pack_name in ("hku-ece-research-assistants-20261122.json", "hku-ece-rap-followup-20261124.json"):
        ece_rap = load(pack_name)
        catalog["sources"].extend(ece_rap["sources"])
        catalog["faculty"].extend(ece_rap["faculty"])
        ece_directory["reviewSourceIds"].append(ece_rap["directoryReviewSourceId"])
    ece_affiliates = load("hku-ece-honorary-and-advisors-20261125.json")
    for field in ("sources", "directories", "faculty"):
        catalog[field].extend(ece_affiliates[field])
    cityu_ee = load("cityu-ee-phd-requirements-20261116.json")
    route = next(row for row in catalog["programs"] if row["id"] == cityu_ee["stableId"])
    actions = ("选择自己的学历路径并准备相应证明。", "核考试日、送分有效期和语言要求。", "按网申材料清单提交，填写感兴趣的研究领域。", "打开附件，按常规轮或 HKPFS 所用流程核对材料。")
    route["requirements"] = [{"label": item["label"], "text": item["text"], "action": action,
                              "sourceIds": [item["sourceId"]], "degrees": ["PhD"]}
                             for item, action in zip(cityu_ee["claims"], actions, strict=True)]
    route["sourceIds"] = list(dict.fromkeys(route["sourceIds"] + ["cityu-steps"]
        + [item["sourceId"] for item in cityu_ee["claims"]]))
    engineering_fees = load("hkust-cse-ece-fees-20261116.json")
    tuition_source = engineering_fees["tuitionSourceId"]
    tuition = engineering_fees["tuition"]
    for update in engineering_fees["programmes"]:
        route = next(row for row in catalog["programs"] if row["id"] == update["programId"])
        fee_source = update["source"]
        catalog["sources"].append(fee_source)
        route["sourceIds"].extend([fee_source["id"], tuition_source])
        application_fee = update["applicationFee"]
        route.setdefault("finances", []).extend([
            {"id": route["id"] + "-application-fee", "kind": "application_fee",
             "label": "申请费", "text": f"{application_fee:,} 港元。", "action": "提交前在申请系统核对付款。",
             "sourceIds": [fee_source["id"]],
             "rates": [{"value": application_fee, "currency": "HKD", "unit": "application",
                        "basis": "intake", "cycle": route["cycle"], "condition": "提交申请时缴付"}]},
            {"id": route["id"] + "-tuition", "kind": "tuition",
             "label": "学费", "text": f"2027/28 学年每年 {tuition:,} 港元，适用于全日制及兼读研究学位。",
             "action": "按学年核对港科大教务处收费说明。", "sourceIds": [tuition_source],
             "rates": [{"value": tuition, "currency": "HKD", "unit": "academic_year",
                        "basis": "academic_year", "cycle": route["cycle"], "condition": "全日制或兼读"}]},
        ])
    # These HKU cards cover regular admissions. The closed CDS early round has its own scope.
    hku_fee_programs = ("hku-cs-rpg", "hku-mechanical-rpg", "hku-earth-rpg", "hku-math-rpg")
    for program_id in hku_fee_programs:
        programme = next(row for row in catalog["programs"] if row["id"] == program_id)
        assert programme["cycle"] == CYCLE and not programme.get("finances"), program_id
        programme["finances"] = [
            {**item, "id": f'{program_id}-{item["kind"].replace("_", "-")}'}
            for item in hku_common_finances
        ]
        programme["sourceIds"] = list(dict.fromkeys(programme["sourceIds"] + [fees_source]))
    iip = load("hkust-iip-rpg-20261116.json")
    iip_source = iip["source"]
    catalog["sources"].append(iip_source)
    refs = [iip_source["id"]]
    iip_route = program(
        iip["programmeId"], "hkust", "跨学科自选研究学位", ["MPhil", "PhD"],
        "香港校区新兴跨学科领域学部，2027/28 秋季研究学位。",
        "required", "申请前组建至少两位不同研究领域的导师，并指定主导师。", refs,
        "提交拟定的研究领域和课程方案，由项目主任及相关委员会审议。", refs,
        [deadline("秋季本地及非本地申请截止", "2027-06-01", refs)], refs + [tuition_source],
        "项目滚动审理。持学生签证或入境许可的非本地学生不可兼读。",
    )
    iip_route["entryUrl"] = iip_source["url"]
    iip_route["requirements"] = [
        {"label": "书面研究计划", "text": "阐明为何需要跨学科研究、拟定的研究领域和课程方案。",
         "action": "与导师组拟定研究计划并在网申提交。", "sourceIds": refs},
        {"label": "MPhil 学历", "text": "认可院校学士学位或认可的同等资格。",
         "action": "准备学位与成绩证明。", "sourceIds": refs, "degrees": ["MPhil"]},
        {"label": "PhD 学历", "text": "认可院校学士学位及优秀成绩，或至少一年全日制或两年兼读的合格研究生阶段学习。",
         "action": "按申请路径准备学历证明。", "sourceIds": refs, "degrees": ["PhD"]},
        {"label": "英语", "text": "学术 IELTS 总分 6.5、各项至少 5.5；TOEFL iBT 在 2026 年 1 月 21 日前为 80，自该日起为 4.5。以单次成绩为准。",
         "action": "按考试日期和授课语言核对成绩及豁免条件。", "sourceIds": refs},
    ]
    iip_route["finances"] = [
        {"id": iip_route["id"] + "-application-fee", "kind": "application_fee",
         "label": "申请费", "text": "180 港元。", "action": "提交前在申请系统核对付款。",
         "sourceIds": refs,
         "rates": [{"value": 180, "currency": "HKD", "unit": "application",
                    "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
        {"id": iip_route["id"] + "-tuition", "kind": "tuition",
         "label": "学费", "text": f"2027/28 学年每年 {tuition:,} 港元，适用于全日制及兼读研究学位。",
         "action": "按学年核对港科大教务处收费说明。", "sourceIds": [tuition_source],
         "rates": [{"value": tuition, "currency": "HKD", "unit": "academic_year",
                    "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
    ]
    catalog["programs"].append(iip_route)
    isd_tie = load("hkust-isd-tie-20261116.json")
    catalog["sources"].extend(isd_tie["sources"])
    programme_sources = {source["id"]: source for source in isd_tie["sources"]}
    classification = "hkust-ais-2027-isd-tie-types"
    for update in isd_tie["programmes"]:
        pid = update["id"]
        source = programme_sources[update["catalogue"]]
        refs = [source["id"]]
        extra = update["extraSources"]
        dates = [
            deadline("秋季非本地申请截止", "2027-06-01", refs),
            deadline("秋季本地申请截止", "2027-07-15", refs),
        ]
        if "PhD" in update["degrees"]:
            dates.extend([
                deadline("博士奖学金 RGC 网上初步申请截止", "2026-12-01", refs, clock="12:00", degree="PhD", route="HKPFS"),
                deadline("博士奖学金港科大网申截止", "2026-12-01", refs, clock="23:59", degree="PhD", route="HKPFS"),
            ])
        route = program(
            pid, "hkust", update["name"], update["degrees"], update["scope"],
            "unknown", "请查看项目网申及学部说明，确认本轮是否须提前联系导师。", refs,
            "按课程目录列出的入学条件申请，由学校审核。", refs, dates,
            refs + extra + [classification, tuition_source], update["note"],
        )
        route["entryUrl"] = source["url"]
        route["requirements"] = [
            {"label": "MPhil 学历", "text": "认可院校学士学位或认可的同等资格。",
             "action": "准备学位与成绩证明。", "sourceIds": refs, "degrees": ["MPhil"]},
            {"label": "英语", "text": "学术 IELTS 总分 6.5、各项至少 5.5；TOEFL iBT 在 2026 年 1 月 21 日前为 80，自该日起为 4.5。以单次成绩为准。",
             "action": "按考试日期、授课语言和校方豁免条件核对证明。", "sourceIds": refs},
        ]
        if "PhD" in update["degrees"]:
            route["requirements"].append(
                {"label": "PhD 学历", "text": "认可院校学士学位及优秀成绩，或至少一年全日制或两年兼读的合格研究生阶段学习。",
                 "action": "按申请路径准备学历证明。", "sourceIds": refs, "degrees": ["PhD"]}
            )
        route["finances"] = [
            {"id": pid + "-application-fee", "kind": "application_fee",
             "label": "申请费", "text": "180 港元。", "action": "提交前在申请系统核对付款。",
             "sourceIds": refs,
             "rates": [{"value": 180, "currency": "HKD", "unit": "application",
                        "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": pid + "-tuition", "kind": "tuition",
             "label": "学费", "text": update["tuitionNote"], "action": "查看教务处当前学年收费表。",
             "sourceIds": [tuition_source] + (extra if "PhD" in update["degrees"] else []),
             "rates": [{"value": tuition, "currency": "HKD", "unit": "academic_year",
                        "basis": "academic_year", "cycle": CYCLE, "condition": update["studyCondition"]}]},
        ]
        if update["degrees"] == ["MPhil"]:
            route["finances"].append(
                {"id": pid + "-studentship", "kind": "studentship", "label": "研究生助学金",
                 "text": "学部说明获录取并符合资格的 MPhil 学生通常可获助学金，资格和发放以校方文件为准。",
                 "action": "在研究院资助说明和录取文件中核对个人资格。", "sourceIds": extra, "rates": []}
            )
        catalog["programs"].append(route)
    # The official study pages list which modes each September route offers.
    polyu_fee_modes = {
        "sft": True, "sd": True, "so": True, "shtm": False, "chem": True,
        "fsn": True, "ls": True, "pm": True, "me": True, "beee": True,
    }
    polyu_fee_refs = ["polyu-eee-20261111-fee"]
    polyu_tuition_refs = ["polyu-eee-20261111-tuition"]
    for code, has_part_time in polyu_fee_modes.items():
        pid = f"polyu-{code}-rpg-sept-2027"
        route = next(row for row in catalog["programs"] if row["id"] == pid)
        assert route["cycle"] == CYCLE and not route.get("finances"), pid
        tuition_rates = [(99000, "全日制无助学金"), (49500, "全日制有助学金")]
        tuition_text = "2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元。"
        if has_part_time:
            tuition_rates.append((49500, "兼读"))
            tuition_text += "兼读每年 49,500 港元。"
        route["finances"] = [
            {"id": pid + "-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "在校方网申系统核对缴费。", "sourceIds": polyu_fee_refs,
             "rates": [{"value": 600, "currency": "HKD", "unit": "application",
                        "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": pid + "-tuition", "kind": "tuition", "label": "学费",
             "text": tuition_text + "录取后另有注册费及抵扣安排。",
             "action": "按学习模式、资助结果及录取通知核对费用。", "sourceIds": polyu_tuition_refs,
             "rates": [{"value": amount, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                        "cycle": CYCLE, "condition": condition} for amount, condition in tuition_rates]},
        ]
        route["sourceIds"] = list(dict.fromkeys(route["sourceIds"] + polyu_fee_refs + polyu_tuition_refs))
    shenzhen_fees = load("cuhksz-six-fees-20261116.json")
    for update in shenzhen_fees["programmes"]:
        route = next(row for row in catalog["programs"] if row["id"] == update["programId"])
        assert route["cycle"] == CYCLE and not route.get("finances"), route["id"]
        source = update["source"]
        catalog["sources"].append(source)
        refs = [source["id"]]
        route["sourceIds"].extend(refs)
        route["finances"] = [
            {"id": route["id"] + "-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "人民币 600 元，缴费后不退。",
             "action": "在项目网申系统核对付款金额。", "sourceIds": refs,
             "rates": [{"value": 600, "currency": "CNY", "unit": "application",
                        "basis": "intake", "cycle": CYCLE, "condition": "提交申请"}]},
            {"id": route["id"] + "-tuition", "kind": "tuition", "label": "学费",
             "text": "项目页列从 2027 年起，研究型硕士及博士学费每年人民币 162,000 元。",
             "action": "按录取年份和个人奖学金结果核对实际缴费。", "sourceIds": refs,
             "rates": [{"value": 162000, "currency": "CNY", "unit": "academic_year",
                        "basis": "academic_year", "cycle": CYCLE, "condition": "奖学金减免前"}]},
        ]
    stats = next(row for row in catalog["programs"] if row["id"] == "cuhk-statistics-rpg")
    assert not stats.get("finances")
    stats["finances"] = [
        {"id": "cuhk-statistics-2027-tuition", "kind": "tuition", "label": "学费",
         "text": "研究院收费表列 2027/28 学年研究学位学费每年 49,500 港元。个人学费豁免以资格和批准为准。",
         "action": "按入学学年及个人资格核对研究院收费表。", "sourceIds": ["cuhk-gs-fees"],
         "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year",
                    "basis": "academic_year", "cycle": CYCLE, "condition": "研究型学位"}]},
        {"id": "cuhk-statistics-application-fee", "kind": "application_fee", "label": "申请费",
         "text": "研究院费用页列每项目 500 港元，页面未单独标明这项费用的入学轮次。",
         "action": "提交前核对网申系统当前金额。", "sourceIds": ["cuhk-gs-fees"],
         "rates": [{"value": 500, "currency": "HKD", "unit": "application",
                    "basis": "page_reference", "cycle": None, "condition": "每项目"}]},
    ]
    stats["sourceIds"] = list(dict.fromkeys(stats["sourceIds"] + ["cuhk-gs-fees"]))
    dsa = next(row for row in catalog["programs"] if row["id"] == "hkustgz-dsa-phd-2027")
    assert not dsa.get("finances")
    central = next(row for row in catalog["programs"] if row["id"] == "hkust-gz-phd-entry")
    dsa["finances"] = [
        {**item, "id": f'{dsa["id"]}-{item["kind"].replace("_", "-")}'}
        for item in central["finances"]
    ]
    dsa["sourceIds"] = list(dict.fromkeys(dsa["sourceIds"] + ["gz-scholarships-fees"]))
    fellowship_source = load("polyu-cee-hkpfs-finances-20261117.json")
    catalog["sources"].append(fellowship_source)
    cee_fellowship = next(row for row in catalog["programs"] if row["id"] == "polyu-cee-hkpfs-2027")
    refs = [fellowship_source["id"]]
    fee_refs = ["polyu-eee-20261111-fee"]
    cee_fellowship["sourceIds"].extend(refs + fee_refs)
    cee_fellowship["finances"] = [
        {"id": "polyu-cee-hkpfs-2027-application-fee", "kind": "application_fee",
         "label": "港理工网申申请费", "text": "港理工研究生院列 2027/28 申请费为 600 港元，在提交校方网申时支付。",
         "action": "在港理工网申系统核对付款。", "sourceIds": fee_refs,
         "rates": [{"value": 600, "currency": "HKD", "unit": "application",
                    "basis": "intake", "cycle": CYCLE, "condition": "港理工研究学位网申"}]},
        {"id": "polyu-cee-hkpfs-2027-tuition", "kind": "tuition",
         "label": "获奖后的学费豁免", "text": "港理工 2027/28 HKPFS 获奖者在正常修读期内可享学费豁免。",
         "action": "按录取及奖学金通知核对豁免。", "sourceIds": refs, "rates": []},
        {"id": "polyu-cee-hkpfs-2027-studentship", "kind": "studentship",
         "label": "获奖后的津贴", "text": "港理工研究生院列 HKPFS 获奖者每年津贴 344,400 港元，适用于正常修读期。",
         "action": "按正式获奖通知核对津贴安排。", "sourceIds": refs,
         "rates": [{"value": 344400, "currency": "HKD", "unit": "year",
                    "basis": "intake", "cycle": CYCLE, "condition": "HKPFS获奖者"}]},
    ]
    ds_source = load("cityu-ds-phd-20261117.json")
    catalog["sources"].append(ds_source)
    refs = [ds_source["id"]]
    periods = ["cityu-steps"]
    cityu_ds = program(
        "cityu-ds-phd-2027", "cityu", "数据科学博士", ["PhD"],
        "香港城市大学数据科学学系，2027/28 博士申请。",
        "unknown", "从学系主页和申请系统核对本轮联系导师的要求。", refs,
        "通过初选者获邀面试。", refs,
        [deadline("校级主轮截止", "2026-12-01", periods, clock="23:59", degree="PhD")],
        refs + periods,
        "校级主轮后视余位受理。学系网站列有HKPFS说明，费用表仍标2026/27。"
    )
    cityu_ds["entryUrl"] = ds_source["url"]
    cityu_ds["requirements"] = [
        {"label": "PhD 学历", "text": "认可大学研究学位、硕士学位或一等荣誉学士及等同资格；也接受符合条件的城大在读MPhil申请转博。",
         "action": "按本人学历路径准备成绩、学位及相关证明。", "sourceIds": refs},
        {"label": "语言成绩", "text": "适用英语证明时，IELTS 总分至少 6.5；TOEFL iBT 在 2026 年 1 月 21 日前为 79，自该日起为 4.5。成绩在提交时须处于两年有效期内。",
         "action": "按考试日期核对成绩要求及适用的语言证明。", "sourceIds": refs},
        {"label": "材料与推荐", "text": "提交学术成绩与学历文件，并安排两位学术推荐人。涉及内地学历时按项目页核对学历验证材料。",
         "action": "核对推荐和中英文材料，再提交网申。", "sourceIds": refs},
    ]
    cityu_ds["finances"] = [
        {"id": "cityu-ds-phd-2027-hkpfs", "kind": "studentship", "label": "HKPFS 获奖后津贴",
         "text": "2027/28 HKPFS 获奖者每月津贴 28,700 港元。个人资助及适用时长以正式通知为准。",
         "action": "核对奖学金步骤及获奖通知。", "sourceIds": refs,
         "rates": [{"value": 28700, "currency": "HKD", "unit": "month",
                    "basis": "intake", "cycle": CYCLE, "condition": "HKPFS获奖者"}]},
    ]
    catalog["programs"].append(cityu_ds)
    mse_appointments = load("hku-mse-appointments-20261118.json")
    catalog["sources"].extend(mse_appointments["sources"])
    faculty_by_id = {person["id"]: person for person in catalog["faculty"]}
    for update in mse_appointments["existingUpdates"]:
        person = faculty_by_id[update["id"]]
        person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + update["sourceIds"]))
        person["academicUnitIds"] = list(dict.fromkeys(person.get("academicUnitIds", []) + ["hku-6"]))
        person["identityNote"] = " ".join(filter(None, (person.get("identityNote"), update["identityNote"])))
    catalog["faculty"].extend(mse_appointments["faculty"])
    tie = load("hkust-tie-2027-20261119.json")
    catalog["sources"].extend(tie["sources"])
    tie_program = next(row for row in catalog["programs"] if row["id"] == "hkust-tie-mphil-2027")
    tie_program["requirements"].extend(tie["requirements"])
    tie_program["sourceIds"].extend(source["id"] for source in tie["sources"])
    chu = load("gz-chu-research-20261119.json")
    catalog["sources"].extend(chu["sources"])
    person = next(row for row in catalog["faculty"] if row["id"] == chu["facultyId"])
    person["sourceIds"].extend(source["id"] for source in chu["sources"])
    person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + chu["researchKeywords"]))
    person["keywordSourceIds"].append("gz-chu-research-20261119")
    person["summary"] = chu["summary"]
    home_link = next(link for link in person["extraLinks"] if link["url"] == chu["sources"][0]["url"])
    home_link.update(bodyStatus="body_read", sourceId="gz-chu-home-20261119",
                     readNote="已核读主页、研究方向页及负责人身份段落；当期招募与余位仍未知。")
    provided_sites = load("gz-provided-sites-20261119.json")
    catalog["sources"].extend(provided_sites["sources"])
    site_sources = {source["id"]: source for source in provided_sites["sources"]}
    for update in provided_sites["updates"]:
        person = next(row for row in catalog["faculty"] if row["id"] == update["id"])
        person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + update["sourceIds"]))
        person["keywordSourceIds"] = list(dict.fromkeys(person["keywordSourceIds"] + update["keywordSourceIds"]))
        person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + update["researchKeywords"]))
        person["summary"] = update["summary"]
        person.setdefault("applicationNotes", []).extend(update.get("applicationNotes", []))
        source = site_sources[update["homeSourceId"]]
        link = next(row for row in person["extraLinks"] if row["url"] == source["url"])
        link.update(bodyStatus="body_read", sourceId=source["id"],
                    readNote="已读取所给主页及其迁移或研究链接；研究和未注明年份的招募分别核对。")
    han = next(row for row in catalog["faculty"] if row["id"] == "hkustgz-function-183")
    next(link for link in han["extraLinks"] if link["url"] == "https://weihan.people.ust.hk/")["readNote"] = \
        "2026-11-19两次读取均超时，未读到正文；保留原链接待核。"
    fsn = load("polyu-fsn-faculty-20261119.json")
    catalog["sources"].extend(fsn["sources"])
    catalog["faculty"].extend(fsn["faculty"])
    catalog["directories"].append(fsn["directory"])
    regular = next(source for source in catalog["sources"] if source["id"] == fsn["regularSourceId"])
    regular["discoveredLinks"] = list(dict.fromkeys(regular.get("discoveredLinks", []) + fsn["regularLinks"] +
                                                   [row["url"] for row in fsn["categories"]]))
    fsn_parent = next(unit for row in catalog["academicCoverage"] for unit in row["units"] if unit["id"] == "polyu-7")
    staff_entry = next((entry for entry in fsn_parent["staffEntries"] if entry["url"] == fsn["academicStaffEntry"]["url"]), None)
    if staff_entry is None:
        fsn_parent["staffEntries"].append(fsn["academicStaffEntry"])
    else:
        staff_entry.update(fsn["academicStaffEntry"])
    for category in fsn["categories"]:
        if not any(entry["url"] == category["url"] for entry in fsn_parent["staffEntries"]):
            fsn_parent["staffEntries"].append({"label": "食品科学及营养学系 · " + category["label"],
                                              "url": category["url"], "entryBodyStatus": "body_read",
                                              "sourceIds": [category["sourceId"]], "teacherProfilesTotal": None,
                                              "enumerationComplete": False, "profileLeads": []})
    fsn_links = load("polyu-fsn-links-20261119.json")
    catalog["sources"].extend(fsn_links["sources"])
    for update in fsn_links["updates"]:
        person = next(row for row in catalog["faculty"] if row["id"] == update["facultyId"])
        link = next(row for row in person["extraLinks"] if row["url"] == update["url"])
        link.update(bodyStatus=update["bodyStatus"], readNote=update["readNote"])
        if update["bodyStatus"] == "body_read":
            link["sourceId"] = update["sourceId"]
            person["sourceIds"].extend(update["sourceIds"])
        if update.get("applicationNote"):
            person.setdefault("applicationNotes", []).append(update["applicationNote"])
        for field in ["researchKeywords", "keywordSourceIds"]:
            person[field] = list(dict.fromkeys(person[field] + update.get(field, [])))
    fsn_admissions = load("polyu-fsn-admissions-20261122.json")
    catalog["sources"].append(fsn_admissions["source"])
    fsn_program = next(p for p in catalog["programs"] if p["id"] == "polyu-fsn-rpg-sept-2027")
    fsn_program["requirements"] = fsn_admissions["requirements"] + fsn_program["requirements"]
    fsn_program["sourceIds"].extend([fsn_admissions["source"]["id"], "polyu-rpg-requirements"])
    mae_evidence = load("cuhk-mae-2027-20261122.json")
    catalog["sources"].extend(mae_evidence["sources"])
    mae_gs, mae_dept, mae_about = (source["id"] for source in mae_evidence["sources"])
    mae_refs = [mae_gs, mae_dept, mae_about, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"]
    mae = program(
        "cuhk-mae-rpg-2027", "cuhk", "机械与自动化工程研究学位", ["MPhil", "PhD"],
        "港中文香港校本部工学院。研究方向包括机器人、先进制造、控制、力学与能源。",
        "unknown", "项目页未说明必须提前联系导师，可从学系名录了解研究方向。", [mae_gs, mae_dept],
        "系页称可能提前审理及面试，请以本轮通知为准。", [mae_dept],
        [
            deadline("常规主轮截止", "2026-12-01", [mae_gs]),
            deadline("清理轮截止，须仍有学额", "2027-03-31", [mae_gs]),
            deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [mae_gs], clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [mae_gs], clock="23:59", degree="PhD", route="HKPFS"),
        ],
        mae_refs, "常规主轮只读到日期，HKPFS 的具体时刻仅适用于博士奖学金路径。",
    )
    mae["entryUrl"] = mae_evidence["sources"][0]["url"]
    mae["requirements"] = mae_evidence["requirements"]
    mae["finances"] = [
        {"id": "cuhk-mae-2027-tuition", "kind": "tuition", "label": "2027/28 学费",
         "text": "项目页列每年港币 49,500，各学习模式金额相同。", "sourceIds": [mae_gs],
         "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
         "action": "核对当期学费与个人减免资格。"},
        {"id": "cuhk-mae-application-fee", "kind": "application_fee", "label": "网申申请费",
         "text": "研究院费用页列每项目港币 500，该金额未单独注明轮次。", "sourceIds": ["cuhk-gs-fees"],
         "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统核对当期金额"}],
         "action": "在网申系统核对实际缴费金额。"},
    ]
    catalog["programs"].append(mae)
    mae_directory = next(d for d in catalog["directories"] if d["id"] == "wide-dir-cuhk-mae")
    mae_directory.setdefault("reviewSourceIds", []).extend([mae_about, mae_dept])
    mae_staff = load("cuhk-mae-faculty-20261122.json")
    catalog["sources"].extend(mae_staff["sources"])
    catalog["faculty"].extend(mae_staff["faculty"])
    mae_directory["reviewSourceIds"].extend(mae_staff["directoryReviewSourceIds"])
    polyu_engineering = load("polyu-engineering-admissions-20261122.json")
    polyu_requirements = "polyu-rpg-requirements"
    polyu_fee = "polyu-eee-20261111-fee"
    polyu_tuition = "polyu-eee-20261111-tuition"
    polyu_entry_requirements = [
        {"label": "MPhil 学历", "degrees": ["MPhil"], "text": "校级通常要求二等荣誉学士或同等资格。",
         "action": "核对学士学历是否符合校级研究硕士要求。", "sourceIds": [polyu_requirements]},
        {"label": "PhD 学历", "degrees": ["PhD"],
         "text": "校级三年制通常要求研究型硕士及学士；四年制可按硕士加学士或一等荣誉学士等资格核对。",
         "action": "按拟申请的培养路径核对学历和学制。", "sourceIds": [polyu_requirements]},
        {"label": "英语证明",
         "text": "校级原文列 IELTS Academic 6.5 或 TOEFL iBT 80（两年内有效）。英语授课学历可核对替代证明。",
         "action": "核对英语证明方式和成绩有效期。", "sourceIds": [polyu_requirements]},
    ]
    for record in polyu_engineering["programmes"]:
        source = record["source"]
        catalog["sources"].append(source)
        source_id = source["id"]
        pid = record["id"]
        contact_recommended = record["contactRecommended"]
        row = program(
            pid, "polyu", record["name"], ["MPhil", "PhD"],
            f'{record["faculty"]}，2027 年 9 月，全日制或兼读。研究方向包括{record["topics"]}',
            "recommended" if contact_recommended else "unknown",
            "项目建议联系学系人员讨论研究机会。" if contact_recommended else "请从项目页查看研究方向与联系安排。",
            [source_id], "按校级网申提交指定研究计划和学系所列材料。", [source_id],
            [deadline("2027 年 9 月入学截止", "2027-05-31", [source_id])],
            [source_id, polyu_requirements, polyu_fee, polyu_tuition],
            "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。",
        )
        row["entryUrl"] = source["url"]
        row["requirements"] = polyu_entry_requirements + [
            {"label": "申请材料", "text": record["materials"],
             "action": "从项目原页打开研究计划表，逐项核对材料。", "sourceIds": [source_id]},
        ]
        row["finances"] = [
            {"id": f"{pid}-application", "kind": "application_fee", "label": "2027/28 申请费",
             "text": "校级网申提交时缴付，不退还或转移。",
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake",
                        "cycle": CYCLE, "condition": "每份研究学位网申"}],
             "action": "在正式网申核对缴费和收据。", "sourceIds": [polyu_fee]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "按修读模式和是否获助学金分列。接受录取后注册费可抵学费。",
             "rates": [{"value": amount, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                        "cycle": CYCLE, "condition": condition}
                       for amount, condition in [(99000, "全日制无助学金"), (49500, "全日制有助学金"), (49500, "兼读")]],
             "action": "核对修读模式、学费和个人资助条件。", "sourceIds": [polyu_tuition]},
        ]
        catalog["programs"].append(row)
    cee_may_sources = load("polyu-cee-may-2027-20261122.json")["sources"]
    catalog["sources"].extend(cee_may_sources)
    may_catalogue, may_timeline, may_calendar = (source["id"] for source in cee_may_sources)
    may_cycle = "2026/27"
    may_fees = "polyu-cee-rpg-3-20261029"
    cee_may = program(
        "polyu-cee-rpg-may-2027", "polyu", "土木与环境工程研究学位（2027 年 5 月）", ["MPhil", "PhD"],
        "港理工土木及环境工程学系，2026/27 学年五月入学，全日制或兼读。系页仅受理潜在导师提出的个别申请。",
        "required", "先联系潜在导师。五月入学由导师提出个别申请。请同时确认院系的提交期限。", [may_timeline],
        "系页写十二月底递交完整网申，未注明具体日期。校级五月项目页列 2027 年 1 月 31 日。",
        [may_timeline, may_catalogue],
        [deadline("校级项目页列五月入学截止", "2027-01-31", [may_catalogue], cycle=may_cycle)],
        [may_catalogue, may_timeline, may_calendar, polyu_requirements, may_fees],
        "系级递交时间和校级项目截止不同。准备五月入学时，请先请学系确认适用于你的期限。",
        cycle=may_cycle,
    )
    cee_may["entryUrl"] = cee_may_sources[0]["url"]
    cee_may["requirements"] = polyu_entry_requirements + [
        {"label": "先确认系级递交时间",
         "text": "学系网页列十二月底交表，校级五月项目页列 2027 年 1 月 31 日。先由意向导师确认可否提出申请及应遵守的期限。",
         "action": "联系意向导师和学系核对五月入学条件与递交期限。",
         "url": cee_may_sources[1]["url"], "sourceIds": [may_timeline, may_catalogue]},
        {"label": "推荐、研究计划和学历材料",
         "text": "准备两份学术推荐、指定表格的研究计划，以及已有学位和成绩证明。",
         "action": "按五月项目页准备材料，从系级流程页进入网申。", "sourceIds": [may_catalogue, may_timeline]},
    ]
    cee_may["finances"] = [
        {"id": "polyu-cee-may-2027-application", "kind": "application_fee", "label": "2026/27 申请费",
         "text": "学系费用页列在网申提交时缴付。",
         "rates": [{"value": 500, "currency": "HKD", "unit": "application", "basis": "intake",
                    "cycle": may_cycle, "condition": "2026/27 学年五月入学"}],
         "action": "在提交网申时核对实际收费。", "sourceIds": [may_fees]},
        {"id": "polyu-cee-may-2027-tuition", "kind": "tuition", "label": "2026/27 学费",
         "text": "按修读模式和是否获助学金分列。",
         "rates": [{"value": amount, "currency": "HKD", "unit": "academic_year", "basis": "academic_year",
                    "cycle": may_cycle, "condition": condition}
                   for amount, condition in [(94000, "全日制无助学金"), (47000, "全日制有助学金或兼读")]],
         "action": "核对五月入学的学费和个人资助条件。", "sourceIds": [may_fees]},
    ]
    catalog["programs"].append(cee_may)
    cma_sources = load("hkustgz-cma-admissions-20261122.json")["sources"]
    catalog["sources"].extend(cma_sources)
    cma_brochure, cma_programme, cma_thrust = (source["id"] for source in cma_sources)
    cma_dates = [cma_brochure, "gz-timeline"]
    cma_materials = "hkustgz-bsbe-materials-20261111"
    cma_phd = program(
        "hkustgz-cma-phd-2027", "hkustgz", "计算媒体与艺术博士", ["PhD"],
        "港科大广州信息枢纽，2027/28 秋季博士。方向包括互动媒体、计算艺术、视觉传播与数据可视化。",
        "unknown", "可先从学域目录了解研究方向，再按博士路线提交。", [cma_thrust],
        "在广州校区研究生院网申选择学域博士。创作作品集条款在简章中列于授课型 MFA。",
        [cma_brochure, cma_programme],
        [deadline("国际申请者校级截止", "2027-06-15", cma_dates, clock="23:59", degree="PhD"),
         deadline("中国申请者校级截止", "2027-07-15", cma_dates, clock="23:59", degree="PhD")],
        [cma_brochure, cma_programme, cma_thrust, "gz-timeline", "gz-central-requirements", cma_materials, "gz-scholarships-fees"],
        "计算媒体与艺术方向的研究型硕士由红鸟硕士 MPhil (General) 统一录取，入学后再确定学域。",
    )
    cma_phd["entryUrl"] = cma_sources[1]["url"]
    cma_phd["requirements"] = [
        {"label": "博士学历", "text": "认可学士且表现优异，或能证明至少一年全日制、两年非全日制研究生学习经历符合要求。",
         "action": "按适用学历路径准备成绩与学位证明。", "sourceIds": [cma_brochure, "gz-central-requirements"]},
        {"label": "英语成绩", "text": "IELTS Academic 总分至少 6.5、各项至少 5.5。TOEFL iBT 按考期分 80 与 4.5 两种尺度；2026 年 1 月 21 日起用新量表。单次有效成绩，居家考试不获接受。",
         "action": "对照考试日期和豁免条件核实英语证明。", "sourceIds": [cma_brochure, "gz-central-requirements"]},
        {"label": "博士申请材料", "text": "按研究生院准备身份证明、成绩和学位材料、英语证明、研究计划及研究经历，校级列 2 至 5 位推荐人。若系统列额外材料，请按博士项目要求准备。",
         "action": "从正式网申核对推荐人与材料要求。", "sourceIds": [cma_materials, cma_programme]},
    ]
    cma_phd["finances"] = [
        {"id": "hkustgz-cma-application-2027", "kind": "application_fee", "label": "研究型申请费", "text": "项目页列人民币 150 元。",
         "action": "从正式博士网申核实支付金额。", "sourceIds": [cma_programme],
         "rates": [{"value": 150, "currency": "CNY", "unit": "application", "basis": "page_reference", "cycle": None, "condition": "项目页列示"}]},
        {"id": "hkustgz-cma-tuition-2027", "kind": "tuition", "label": "2027/28 学费按资助情况核对",
         "text": "简章分列获 PGS 的全日制研究生与自费博士学费。",
         "action": "按正式录取和资助条件确定适用档位。", "sourceIds": [cma_brochure, "gz-scholarships-fees"],
         "rates": [{"value": amount, "currency": "CNY", "unit": "academic_year", "basis": "intake", "cycle": CYCLE, "condition": condition}
                   for amount, condition in [(60000, "获 PGS 的全日制博士"), (150000, "自费博士")]]},
        {"id": "hkustgz-cma-pgs-2027", "kind": "studentship", "label": "博士 PGS 月额",
         "text": "简章列全日制博士 PGS 最长四年；实际获批及发放按通知。",
         "action": "核对正式资助资格及条款。", "sourceIds": [cma_brochure, "gz-scholarships-fees"],
         "rates": [{"value": 15000, "currency": "CNY", "unit": "month", "basis": "intake", "cycle": CYCLE, "condition": "符合条件的全日制博士"}]},
    ]
    catalog["programs"].append(cma_phd)
    redbird = next(p for p in catalog["programs"] if p["id"] == "hkust-gz-rbm")
    redbird["sourceIds"].append(cma_brochure)
    redbird["requirements"].append(
        {"label": "对计算媒体与艺术感兴趣", "text": "2027/28 简章列计算媒体与艺术 MPhil 经红鸟硕士 MPhil (General) 统一录取。入学后按红鸟安排在秋季学期结束时申报学域。",
         "action": "在网申选择 MPhil (General)，了解入学后申报学域的要求。", "sourceIds": [cma_brochure, "gz-redbird"]})
    cma_directory = next(d for d in catalog["directories"] if d["id"] == "wide-directory-hkustgz-cma")
    cma_directory.setdefault("reviewSourceIds", []).extend([cma_brochure, cma_thrust])
    information_hub_admissions = load("hkustgz-ai-iot-admissions-20261122.json")["programmes"]
    for record in information_hub_admissions:
        source = record["source"]
        sid = source["id"]
        pid = f'hkustgz-{record["slug"]}-phd-2027'
        catalog["sources"].append(source)
        phd = program(
            pid, "hkustgz", record["name"], ["PhD"],
            f'港科大广州信息枢纽，2027/28 秋季博士。方向包括{record["text"]}',
            "unknown", "从学域官网了解研究方向，按广州校区博士流程提交。", [cma_brochure, sid],
            "在广州研究生院系统选学域博士，具体材料按申请系统核对。", [cma_brochure, sid],
            cma_phd["deadlines"],
            [cma_brochure, sid, "gz-timeline", "gz-central-requirements", cma_materials, "gz-scholarships-fees"],
            "相关研究型硕士通过红鸟 MPhil (General) 统一申请。",
        )
        phd["entryUrl"] = source["url"]
        phd["requirements"] = [{**row, "sourceIds": [sid if ref == cma_programme else ref for ref in row["sourceIds"]]}
                               for row in cma_phd["requirements"]]
        phd["finances"] = [{**row, "id": row["id"].replace("hkustgz-cma-", f'hkustgz-{record["slug"]}-'),
                            "sourceIds": [sid if ref == cma_programme else ref for ref in row["sourceIds"]]}
                           for row in cma_phd["finances"]]
        catalog["programs"].append(phd)
        redbird["requirements"].append(
            {"label": f'对{record["field"]}感兴趣',
             "text": f'2027/28 简章列{record["field"]} MPhil 经红鸟硕士 MPhil (General) 统一录取，入学后按秋季学期安排申报学域。',
             "action": "网申选择 MPhil (General)，并核对入学后的学域选择办法。", "sourceIds": [cma_brochure, "gz-redbird"]})
    society = load("hkustgz-society-admissions-20261128.json")
    brochure = society["brochure"]
    soc_brochure = brochure["id"]
    catalog["sources"].append(brochure)
    redbird["sourceIds"].append(soc_brochure)
    for record in society["programmes"]:
        source = record["source"]
        sid = source["id"]
        name = record["name"]
        slug = record["slug"]
        catalog["sources"].append(source)
        date_sources = [soc_brochure, "gz-timeline"]
        phd = program(
            f"hkustgz-{slug}-phd-2027", "hkustgz", name + "博士", ["PhD"],
            f'港科大广州社会枢纽，2027/28 秋季博士。研究方向包括{record["topics"]}',
            "unknown", "是否需要先联系导师，请按具体学域的网申说明核对。", [sid],
            "从广州研究生院网申选择学域博士。录取与资助按各自审核。", [sid, soc_brochure],
            [{**row, "sourceIds": date_sources} for row in cma_phd["deadlines"]],
            [sid, *date_sources, "gz-central-requirements", cma_materials, "gz-scholarships-fees"],
            "学域研究型硕士从红鸟硕士 MPhil (General) 申请。2027/28 学费区分是否获 PGS。",
        )
        phd["entryUrl"] = source["url"]
        source_replacements = {cma_brochure: soc_brochure, cma_programme: sid}
        phd["requirements"] = [{**row, "sourceIds": [source_replacements.get(ref, ref) for ref in row["sourceIds"]]}
                               for row in cma_phd["requirements"]]
        phd["finances"] = [{**row, "id": row["id"].replace("hkustgz-cma-", f"hkustgz-{slug}-"),
                            "sourceIds": [source_replacements.get(ref, ref) for ref in row["sourceIds"]]}
                           for row in cma_phd["finances"] if row["kind"] != "application_fee"]
        catalog["programs"].append(phd)
        redbird["sourceIds"].append(sid)
        redbird["requirements"].append(
            {"label": f"对{name}感兴趣",
             "text": f"{name}学域页面将 MPhil 申请者导向红鸟硕士。网申选择 MPhil (General)，入学后的学域申报按红鸟安排。",
             "action": "查看红鸟硕士申请入口和该学域的培养资料。", "sourceIds": [sid, "gz-redbird"]})
    cuhk_admissions = load("cuhk-science-admissions-20261122.json")["programmes"]
    cuhk_admissions += load("cuhk-architecture-admissions-20261128.json")["programmes"]
    for record in cuhk_admissions:
        source = record["source"]
        sid = source["id"]
        pid = f'cuhk-{record["key"]}-rpg-2027'
        catalog["sources"].append(source)
        science = program(
            pid, "cuhk", record["name"], ["MPhil", "PhD"], f'{record["scope"]} 2027/28 研究学位。',
            "unknown", "项目页未说明申请前必须联系导师，可按研究方向查看学部或学系的进一步安排。", [sid],
            record["selection"], [sid],
            [deadline("常规主轮截止", "2026-12-01", [sid]),
             deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
             deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
             deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS")],
            [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"],
            "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。",
        )
        science["entryUrl"] = source["url"]
        science["requirements"] = [
            {"label": "MPhil 学历", "degrees": ["MPhil"],
             "text": record.get("mphilQualifications", "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。"),
             "action": "核对学历和本项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "PhD 学历", "degrees": ["PhD"],
             "text": record.get("phdQualifications", "按研究院 MPhil–PhD 项目的博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。") + record.get("phdStudy", ""),
             "action": "核对博士路线的学历资格，再查项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "本项目学科背景", "text": record["background"],
             "action": "看项目官网的先修与申请要求。", "sourceIds": [sid]},
            {"label": "英语及申请材料",
             "text": "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。",
             "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]},
        ]
        science["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列学费港币 49,500，适用于所列修读模式。", "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE,
                        "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。", "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None,
                        "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(science)
    dsa_crosschecks = load("hkustgz-dsa-adjunct-crosschecks-20261124.json")
    catalog["sources"].extend(dsa_crosschecks["sources"])
    catalog["faculty"].extend(dsa_crosschecks["faculty"])
    dsa_adjunct_directory = next(directory for directory in catalog["directories"] if directory["id"] == "gz-dsa-adjunct-directory")
    dsa_adjunct_directory.setdefault("reviewSourceIds", []).extend(source["id"] for source in dsa_crosschecks["sources"])
    dsa_adjunct_entries = {entry["profileUrl"]: entry for entry in dsa_adjunct_directory["census"]["entries"]}
    for update in dsa_crosschecks["updates"]:
        entry = dsa_adjunct_entries[update["profileUrl"]]
        assert entry["reviewStatus"] == "not_read"
        entry.update(update)

    aae_academic = load("polyu-aae-academic-20261124.json")
    catalog["sources"].extend(aae_academic["sources"])
    catalog["faculty"].extend(aae_academic["faculty"])
    catalog["directories"].append(aae_academic["directory"])
    wenhua_chen = next(person for person in catalog["faculty"] if person["id"] == "polyu-wenhua-chen")
    wenhua_chen["directorySourceIds"] = list(dict.fromkeys(wenhua_chen.get("directorySourceIds", []) + aae_academic["directory"]["sourceIds"]))
    wenhua_chen["sourceIds"] = list(dict.fromkeys(wenhua_chen["sourceIds"] + aae_academic["directory"]["sourceIds"]))

    aae_other_roles = load("polyu-aae-other-roles-20261124.json")
    catalog["sources"].extend(aae_other_roles["sources"])
    catalog["faculty"].extend(aae_other_roles["faculty"])
    catalog["directories"].extend(aae_other_roles["directories"])
    aae_academic["directory"]["reviewSourceIds"] = aae_other_roles["supportSourceIds"]

    aae_rap = load("polyu-aae-research-assistants-20261124.json")
    catalog["sources"].extend(aae_rap["sources"])
    catalog["faculty"].extend(aae_rap["faculty"])
    catalog["directories"].append(aae_rap["directory"])

    mae_primary = load("hkust-mae-primary-20261124.json")
    catalog["sources"].extend(mae_primary["sources"])
    catalog["directories"].append(mae_primary["directory"])
    faculty_by_id = {person["id"]: person for person in catalog["faculty"]}
    for update in mae_primary["existingUpdates"]:
        person = faculty_by_id[update["id"]]
        assert person["universityId"] == "hkust"
        person["sourceIds"] = list(dict.fromkeys(person["sourceIds"] + update["sourceIds"]))
        person["directorySourceIds"] = list(dict.fromkeys(person.get("directorySourceIds", []) + [update["directorySourceId"]]))
        person["keywordSourceIds"] = list(dict.fromkeys(person["keywordSourceIds"] + [update["keywordSourceId"]]))
        person["researchKeywords"] = list(dict.fromkeys(person["researchKeywords"] + update["researchKeywords"]))
        note = "机械与航空航天工程系另列任职：" + update["role"] + "。"
        person["identityNote"] = (person.get("identityNote", "") + " " + note).strip()
    catalog["faculty"].extend(mae_primary["faculty"])

    mae_roles = load("hkust-mae-role-directories-20261124.json")
    catalog["sources"].extend(mae_roles["sources"])
    catalog["faculty"].extend(mae_roles["faculty"])
    catalog["directories"].extend(mae_roles["directories"])

    mae_rap = load("hkust-mae-research-assistants-20261124.json")
    catalog["sources"].extend(mae_rap["sources"])
    catalog["faculty"].extend(mae_rap["faculty"])
    catalog["directories"].append(mae_rap["directory"])

    mech_sources = load("hkust-mechanical-admissions-20261124.json")["sources"]
    catalog["sources"].extend(mech_sources)
    mech_catalogue, mech_department, mech_apply = (source["id"] for source in mech_sources)
    mech_tuition = "hkust-amc-2027-tuition"
    mech = program(
        "hkust-mech-rpg-2027", "hkust", "机械工程研究学位", ["MPhil", "PhD"],
        "港科大香港机械及航空航天工程学系，2027/28。方向包括设计与制造、精密工程、固体力学和能源。",
        "unknown", "所读项目页未交代申请前是否须联系导师。", [mech_catalogue, mech_department],
        "经香港校区网申。常规截止请核对学系或研究院的当期通知。", [mech_department, mech_apply],
        [], [mech_catalogue, mech_department, mech_apply, mech_tuition],
        "课程目录已列 2027/28 学位和资格；常规截止日期仍待核对。",
    )
    mech["entryUrl"] = mech_sources[0]["url"]
    mech["requirements"] = [
        {"label": "MPhil 学历与学制", "degrees": ["MPhil"],
         "text": "认可院校学士或同等资格。全日制通常两年，兼读四年。",
         "action": "核对学历和适用的修读方式。", "sourceIds": [mech_catalogue]},
        {"label": "PhD 学历与学制", "degrees": ["PhD"],
         "text": "获认可的学士学位且成绩优异，或至少一年全日制、两年兼读的研究生阶段合格学习经历。相关研究硕士通常对应全日制三年，其余通常四年；兼读六年。",
         "action": "按实际学历核对博士入学资格和学制。", "sourceIds": [mech_catalogue]},
        {"label": "英语证明", "text": "IELTS Academic 总分 6.5、各项至少 5.5。TOEFL iBT 以 2026 年 1 月 21 日为界，此前最低 80，自该日起最低 4.5。须为单次成绩，不接受居家考试。英语母语或英语授课学士可按原页核对豁免。",
         "action": "按考试日期核对分数与豁免条件。", "sourceIds": [mech_catalogue]},
        {"label": "香港校区网申", "text": "从研究院的网申入口核对项目、材料清单和实际截止。",
         "action": "打开香港校区网申页核对当前轮次。", "url": mech_sources[2]["url"], "sourceIds": [mech_apply, mech_department]},
    ]
    mech["finances"] = [
        {"id": "hkust-mech-tuition-2027", "kind": "tuition", "label": "2027/28 学费",
         "text": "校级标准为每学年港币 49,500，全日制与兼读均适用。", "sourceIds": [mech_tuition],
         "action": "核对校方收费和适用的资助办法。",
         "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "cycle": CYCLE,
                    "basis": "academic_year", "condition": "全日制或兼读"}]},
    ]
    catalog["programs"].append(mech)
    hkust_mech_lifs = load("hkust-mech-lifs-admissions-20261129.json")
    catalog["sources"].extend(hkust_mech_lifs["sources"])
    mech_dates_ref, lifs_dates_ref = (source["id"] for source in hkust_mech_lifs["sources"])
    fytgs_docs_ref = "hkust-fytgs-documents-20261129"
    mech.update(
        selection={
            "text": "经港科大霍英东研究生院网申，滚动审理。香港博士奖学金另有 RGC 与港科大两步申请。",
            "sourceIds": [mech_dates_ref, mech_department, mech_apply],
        },
        deadlines=[
            deadline("秋季非本地申请截止", "2027-06-01", [mech_dates_ref]),
            deadline("秋季本地申请截止", "2027-07-15", [mech_dates_ref]),
            deadline("HKPFS 第一步：研究资助局", "2026-12-01", [mech_dates_ref], clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 第二步：港科大", "2026-12-01", [mech_dates_ref], clock="23:59", degree="PhD", route="HKPFS"),
        ],
        evidenceNote="2026/27 春季入学另列，不能使用本卡的秋季截止日期；持学生签证或入境许可的非本地研究生不可兼读。",
    )
    mech["requirements"].append({
        "label": "申请材料与学术推荐",
        "text": "网申扫描上传身份证明、完整高等教育成绩单与学位证、学校评分制度说明、英语证明、研究计划与过往研究经历，并提名 2 至 5 位学术推荐人在线填报。申请阶段无须邮寄纸质正本，除非项目办公室另行要求。",
        "action": "按霍英东研究生院材料清单准备扫描件并提前联系 2 至 5 位推荐人。",
        "sourceIds": [fytgs_docs_ref, mech_apply],
    })
    mech["finances"].insert(0, {
        "id": "hkust-mech-application-fee-2027", "kind": "application_fee", "label": "申请费",
        "text": "180 港元。", "action": "在申请系统核对付款。",
        "sourceIds": [mech_dates_ref],
        "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "经网申缴付"}],
    })
    mech["sourceIds"] = list(dict.fromkeys(mech["sourceIds"] + [mech_dates_ref, fytgs_docs_ref]))

    lifs = next(row for row in catalog["programs"] if row["id"] == "hkust-life-science-rpg-2027")
    lifs.update(
        deadlines=[
            deadline("秋季非本地申请截止", "2027-06-01", [lifs_dates_ref]),
            deadline("秋季本地申请截止", "2027-07-15", [lifs_dates_ref]),
            deadline("HKPFS 第一步：研究资助局", "2026-12-01", [lifs_dates_ref], clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 第二步：港科大", "2026-12-01", [lifs_dates_ref], clock="23:59", degree="PhD", route="HKPFS"),
        ],
        evidenceNote="研究学位滚动审理，2026/27 春季入学另列；申请 Life Science - Scientific Computation Concentration 须在网申系统选对应项目选项，不套用授课型项目或广州校区要求。",
    )
    lifs["requirements"].append({
        "label": "申请材料与学术推荐",
        "text": "网申扫描上传身份证明、完整高等教育成绩单与学位证、学校评分制度说明、英语证明、研究计划与过往研究经历，并提名 2 至 5 位学术推荐人在线填报。申请阶段无须邮寄纸质正本，除非项目办公室另行要求。",
        "action": "按霍英东研究生院材料清单准备扫描件并提前联系 2 至 5 位推荐人。",
        "sourceIds": [fytgs_docs_ref],
    })
    lifs["finances"] = [
        {"id": "hkust-life-science-application-fee", "kind": "application_fee", "label": "申请费",
         "text": "180 港元。", "action": "在申请系统核对付款。",
         "sourceIds": ["hkust-life-science-programme-20261111", lifs_dates_ref],
         "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "经网申缴付"}]},
        {"id": "hkust-life-science-tuition", "kind": "tuition", "label": "学费",
         "text": "2027/28 学年每年 49,500 港元，全日制及兼读适用。", "action": "按入学学年核对教务处费率。",
         "sourceIds": [mech_tuition],
         "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
    ]
    lifs["sourceIds"] = list(dict.fromkeys(lifs["sourceIds"] + [lifs_dates_ref, fytgs_docs_ref, mech_tuition]))

    cuhk_bme_gs = load("cuhk-bme-polyu-fees-20261129.json")
    catalog["sources"].extend(cuhk_bme_gs["sources"])
    cuhk_bme_gs_id = cuhk_bme_gs["sources"][0]["id"]
    cuhk_bme = next(row for row in catalog["programs"] if row["id"] == "cuhk-bme-rpg")
    cuhk_bme["entryUrl"] = cuhk_bme_gs["sources"][0]["url"]
    cuhk_bme["requirements"].append({
        "label": "研究院项目页建议补充材料",
        "text": "研究院项目页另列建议或须备材料：个人简历（CV）、研究成果、约 500 词研究兴趣或学习目的陈述、获奖及证书复印件、班级排名。",
        "action": "在研究院网申系统中核对并补充上传上述材料。",
        "sourceIds": [cuhk_bme_gs_id],
    })
    cuhk_bme["finances"].extend([
        {"id": "cuhk-bme-2027-tuition", "kind": "tuition", "label": "学费",
         "text": "研究院项目页列 2027/28 学年学费每年 49,500 港元，不区分修读模式。",
         "action": "按入学学年核对港中文研究院学费标准。",
         "sourceIds": [cuhk_bme_gs_id],
         "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}]},
        {"id": "cuhk-bme-application-fee", "kind": "application_fee", "label": "申请费",
         "text": "研究院费用页列每项目 500 港元，该金额行未单独注明轮次。",
         "action": "在网申系统核对当期申请费实付金额。",
         "sourceIds": ["cuhk-gs-fees"],
         "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统核对当期金额"}]},
    ])
    cuhk_bme["sourceIds"] = list(dict.fromkeys(cuhk_bme["sourceIds"] + [cuhk_bme_gs_id, "cuhk-gs-fees"]))

    for pid, slug in (("polyu-ama-rpg", "ama"), ("polyu-dsai-rpg", "dsai")):
        polyu_route = next(row for row in catalog["programs"] if row["id"] == pid)
        polyu_route["entryUrl"] = f"https://www.polyu.edu.hk/study/pg/rpg/2027/{slug}"
        polyu_route["finances"].extend([
            {"id": f"{pid}-application-fee-2027", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "提交网申时核对当期申请费。",
             "sourceIds": ["polyu-eee-20261111-fee"],
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": f"{pid}-tuition-2027", "kind": "tuition", "label": "学费",
             "text": "2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元；兼读每年 49,500 港元。录取后另有注册费及抵扣安排。",
             "action": "按资助类别和修读模式核对校级学费。",
             "sourceIds": ["polyu-eee-20261111-tuition"],
             "rates": [
                 {"value": 99000, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制无助学金"},
                 {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制有助学金"},
                 {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "兼读"},
             ]},
        ])
        polyu_route["sourceIds"] = list(dict.fromkeys(polyu_route["sourceIds"] + ["polyu-eee-20261111-fee", "polyu-eee-20261111-tuition"]))

    for pid, title, ref_id, url, scope_prefix in (
        ("hkust-aes-rpg-2027", "大气环境科学研究学位", hkust_aes_ref,
         "https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-aes",
         "香港校区环境及可持续发展学部，2027/28 秋季；涵盖大气环境科学研究。全日制与兼读分开核对，持学生签证或入境许可的非本地学生不可兼读。"),
        ("hkust-espm-rpg-2027", "环境科学、政策与管理研究学位", hkust_espm_ref,
         "https://prog-crs.hkust.edu.hk/pgprog/2027-28/mphil-phd-espm",
         "香港校区环境及可持续发展学部，2027/28 秋季；跨学科环境科学、政策与管理研究。全日制与兼读分开核对，持学生签证或入境许可的非本地学生不可兼读。"),
    ):
        env_prog = program(
            pid, "hkust", title, ["MPhil", "PhD"], scope_prefix,
            "unknown", "课程目录未注明申请前必须先联系导师，请按学部主页与研究院网申指引核对。", [ref_id],
            "经港科大霍英东研究生院网申，滚动审理。香港博士奖学金另有 RGC 与港科大两步申请。", [ref_id],
            [
                deadline("秋季非本地申请截止", "2027-06-01", [ref_id]),
                deadline("秋季本地申请截止", "2027-07-15", [ref_id]),
                deadline("HKPFS 第一步：研究资助局", "2026-12-01", [ref_id], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 第二步：港科大", "2026-12-01", [ref_id], clock="23:59", degree="PhD", route="HKPFS"),
            ],
            [ref_id, fytgs_docs_ref, mech_tuition],
            "2026/27 春季入学另列，不能使用本卡的秋季截止日期；不套用授课型项目或广州校区要求。",
        )
        env_prog["entryUrl"] = url
        env_prog["requirements"] = [
            {"label": "MPhil 学历与学制", "degrees": ["MPhil"],
             "text": "认可院校学士学位或同等资格。标准修读年限为全日制 2 年、兼读 4 年。",
             "action": "准备学历与成绩证明并核对修读模式。", "sourceIds": [ref_id]},
            {"label": "PhD 学历与学制", "degrees": ["PhD"],
             "text": "认可院校学士且成绩优异，或在研究生阶段全日制至少一年、兼读至少两年并表现合格。具相关研究硕士通常全日制 3 年、其余 4 年；兼读 6 年。",
             "action": "按自己适用的学历路径准备证明并核对学制。", "sourceIds": [ref_id]},
            {"label": "英语成绩",
             "text": "IELTS 学术类总分至少 6.5、各项至少 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试须 80 分，自该日起须 4.5 分（亦列 pBT 550 / 修订纸笔 60）。须单次成绩且不接受居家考试；英语母语或英语授课学士豁免另核。",
             "action": "按实际考试日期、考试类型与适用豁免核对。", "sourceIds": [ref_id]},
            {"label": "申请材料与学术推荐",
             "text": "网申扫描上传身份证明、完整高等教育成绩单与学位证、学校评分制度说明、英语证明、研究计划与过往研究经历，并提名 2 至 5 位学术推荐人在线填报。申请阶段无须邮寄纸质正本，除非项目办公室另行要求。",
             "action": "按霍英东研究生院材料清单准备扫描件并提前联系 2 至 5 位推荐人。", "sourceIds": [fytgs_docs_ref]},
            {"label": "兼读与签证身份",
             "text": "本地与非本地的截止日期分别列出；持学生签证或入境许可的非本地学生不能在香港修读兼读研究学位。",
             "action": "按签证身份与修读模式核对申请安排。", "sourceIds": [ref_id]},
        ]
        env_prog["finances"] = [
            {"id": f"{pid}-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "180 港元。", "action": "在申请系统核对付款。",
             "sourceIds": [ref_id],
             "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "经网申缴付"}]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 学年每年 49,500 港元，全日制及兼读适用。", "action": "按入学学年核对教务处费率。",
             "sourceIds": [mech_tuition],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
        ]
        catalog["programs"].append(env_prog)

    cuhk_sls = load("cuhk-life-sciences-admissions-20261129.json")
    catalog["sources"].extend(cuhk_sls["sources"])
    for pid, title, src, scope_text, bg_text in (
        ("cuhk-biochemistry-rpg-2027", "生物化学研究学位", cuhk_sls["sources"][0],
         "香港中文大学理学院生命科学学部生物化学。方向包括癌症与细胞免疫、蛋白质与分子生物学、神经与内分泌及食品与中医药。2027/28 研究学位。",
         "项目页要求具备生物化学、生物学、化学或相关领域的认可大学学位。"),
        ("cuhk-biology-rpg-2027", "生物学研究学位", cuhk_sls["sources"][1],
         "香港中文大学理学院生命科学学部生物学。方向包括细胞与分子生物学、动植物及微生物生物技术、生理发育及海洋与环境科学。2027/28 研究学位。",
         "项目页要求具备生物学或相关领域的认可大学学位。"),
        ("cuhk-cmb-rpg-2027", "细胞及分子生物学研究学位", cuhk_sls["sources"][2],
         "香港中文大学理学院生命科学学部细胞及分子生物学。方向包括干细胞、神经细胞、发育生物学、细胞结构与功能及生物信息学。2027/28 研究学位。",
         "项目页要求具备细胞及分子生物学或相关领域的认可大学学位。"),
        ("cuhk-envsci-rpg-2027", "环境科学研究学位", cuhk_sls["sources"][3],
         "香港中文大学理学院生命科学学部环境科学。方向包括环境与分子毒理学、环境生物与化学、环境影响评价、海洋生态污染及废物处理。2027/28 研究学位。",
         "项目页要求具备环境科学、生物化学、生物学、化学或相关领域的认可大学学位。"),
    ):
        sid = src["id"]
        sls_prog = program(
            pid, "cuhk", title, ["MPhil", "PhD"], scope_text,
            "recommended", "项目页建议申请者在提交申请前先联系意向导师讨论研究兴趣。", [sid],
            "按港中文研究院要求在线提交申请，须完成课程、学位论文及口试。", [sid, "cuhk-gs-requirements"],
            [
                deadline("常规主轮截止", "2026-12-01", [sid]),
                deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ],
            [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"],
            "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。",
        )
        sls_prog["entryUrl"] = src["url"]
        sls_prog["requirements"] = [
            {"label": "MPhil 学历", "degrees": ["MPhil"],
             "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
             "action": "核对学历和本项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "PhD 学历", "degrees": ["PhD"],
             "text": "按研究院 MPhil–PhD 项目的博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
             "action": "核对博士路线的学历资格，再查项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "本项目学科背景", "text": bg_text,
             "action": "申请前联系意向导师并核对项目官网要求。", "sourceIds": [sid]},
            {"label": "英语及申请材料",
             "text": "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。",
             "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]},
        ]
        sls_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(sls_prog)

    relay6 = load("cuhk-sls-polyu-health-admissions-20261129.json")
    catalog["sources"].extend(relay6["sources"])
    for pid, title, src, scope_text, bg_text in (
        ("cuhk-fns-rpg-2027", "食品及营养科学研究学位", relay6["sources"][0],
         "香港中文大学理学院生命科学学部食品及营养科学。方向包括食品生物活性成分、功能性食品、食品毒理安全、风味品质及营养免疫。2027/28 研究学位。",
         "项目页要求具备食品科学、营养学或相关领域的认可大学学位。"),
        ("cuhk-mbt-rpg-2027", "分子生物技术学研究学位", relay6["sources"][1],
         "香港中文大学理学院生命科学学部分子生物技术学。方向包括动植物与微生物生物技术、基因组/蛋白质组与生信、蛋白质结构与基因工程及免疫神经科学。2027/28 研究学位。",
         "项目页要求具备分子生物技术、生物化学、生物学或相关领域的认可大学学位。"),
    ):
        sid = src["id"]
        sls_extra = program(
            pid, "cuhk", title, ["MPhil", "PhD"], scope_text,
            "recommended", "项目页建议申请者在提交申请前先联系意向导师讨论研究兴趣。", [sid],
            "按港中文研究院要求在线提交申请，须完成课程、学位论文及口试。", [sid, "cuhk-gs-requirements"],
            [
                deadline("常规主轮截止", "2026-12-01", [sid]),
                deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ],
            [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"],
            "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。",
        )
        sls_extra["entryUrl"] = src["url"]
        sls_extra["requirements"] = [
            {"label": "MPhil 学历", "degrees": ["MPhil"],
             "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
             "action": "核对学历和本项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "PhD 学历", "degrees": ["PhD"],
             "text": "按研究院 MPhil–PhD 项目的博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
             "action": "核对博士路线的学历资格，再查项目对相关专业的要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "本项目学科背景", "text": bg_text,
             "action": "申请前联系意向导师并核对项目官网要求。", "sourceIds": [sid]},
            {"label": "英语及申请材料",
             "text": "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。",
             "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]},
        ]
        sls_extra["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(sls_extra)

    polyu_base_reqs = [
        {"label": "MPhil 学历", "degrees": ["MPhil"],
         "text": "校级通常要求二等荣誉学士或同等资格。",
         "action": "核对学士学历是否符合校级研究硕士要求。", "sourceIds": ["polyu-rpg-requirements"]},
        {"label": "PhD 学历", "degrees": ["PhD"],
         "text": "校级三年制通常要求研究型硕士及学士；四年制可按硕士加学士或一等荣誉学士等资格核对。",
         "action": "按拟申请的培养路径核对学历和学制。", "sourceIds": ["polyu-rpg-requirements"]},
        {"label": "英语证明",
         "text": "校级原文列 IELTS Academic 6.5 或 TOEFL iBT 80（两年内有效）。英语授课学历可核对替代证明。",
         "action": "核对英语证明方式和成绩有效期。", "sourceIds": ["polyu-rpg-requirements"]},
    ]
    for pid, title, src, scope_text, contact_status, contact_text, selection_text, due_date, doc_text, doc_action in (
        ("polyu-best-rpg-sept-2027", "生物医学工程及体育科技研究学位", relay6["sources"][2],
         "港理工工程学院生物医学工程及体育科技学系（原 BME），2027 年 9 月，全日制或兼读。",
         "recommended", "项目页建议直接联系学系教研人员讨论研究机会。",
         "按校级网申提交标准表格研究计划和学系必交材料。",
         "2027-05-31",
         "必交两份学术推荐报告、简历、个人陈述、官网标准表格研究计划及成绩单与学历证书；雇主推荐为选交。",
         "联系两位学术推荐人并从项目页下载标准研究计划表。"),
        ("polyu-hti-rpg-sept-2027", "医疗科技及资讯学研究学位", relay6["sources"][3],
         "港理工医疗及社会科学院医疗科技及资讯学系（HTI），2027 年 9 月，全日制或兼读。含糖尿病与代谢疾病、免疫代谢等重点方向。",
         "unknown", "研究计划表须注明拟选主导师，具体提前联系要求请查看项目与导师页。",
         "按校级网申提交指定研究计划与官方学历成绩文件。",
         "2027-05-31",
         "须提名两位学术推荐人（须用大学或机构邮箱；拟任理大或合作院校导师及非学术人士不可担任），并交简历、注明拟选主导师的标准表格研究计划及含学分与等级的官方成绩单证书。",
         "提前确定拟选主导师与两位合规学术推荐人，并准备官方成绩单。"),
        ("polyu-rs-rpg-sept-2027", "康复治疗科学研究学位", relay6["sources"][4],
         "港理工医疗及社会科学院康复治疗科学系（RS），2027 年 9 月，全日制或兼读。涵盖神经科学、肌肉骨骼与运动科学、健康老龄化及基层医疗转化研究。",
         "unknown", "拟任主/副导师不可作为推荐人，申请前联系导师安排请以学系页面为准。",
         "按校级网申在 4 月 30 日前提交完整材料（早于校级 5 月底常规截止）。",
         "2027-04-30",
         "必交完整学位证/成绩单及官方评分说明、两份学术推荐（须官方工作邮箱，拟任主/副导师不可担任）、详列论文（含 DOI、最新 JCR 影响因子与分区）及奖项的简历、标准格式研究计划与个人陈述。",
         "注意 2027-04-30 较早截止，按清单补齐带 DOI/JCR 信息的简历和评分说明。"),
        ("polyu-sn-rpg-sept-2027", "护理学研究学位", relay6["sources"][5],
         "港理工医疗及社会科学院护理学院（SN），2027 年 9 月，全日制或兼读，聚焦循证护理与健康研究。",
         "unknown", "页面未单列强制提前联系导师要求，可电邮学院核对导师匹配。",
         "材料不齐的申请不予处理；合适申请者可能获邀参加面试。",
         "2027-04-09",
         "必交两份学术推荐报告、简历、标准表格研究计划，以及本科及硕士（如适用）成绩单与学历证明。",
         "注意 2027-04-09 较早截止，确保全部必交材料齐备后再提交。"),
    ):
        sid = src["id"]
        p_prog = program(
            pid, "polyu", title, ["MPhil", "PhD"], scope_text,
            contact_status, contact_text, [sid], selection_text, [sid],
            [deadline("2027 年 9 月入学截止", due_date, [sid])],
            [sid, "polyu-rpg-requirements", "polyu-eee-20261111-fee", "polyu-eee-20261111-tuition"],
            "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。",
        )
        p_prog["entryUrl"] = src["url"]
        p_prog["requirements"] = [
            *polyu_base_reqs,
            {"label": "申请材料与推荐人", "text": doc_text, "action": doc_action, "sourceIds": [sid]},
        ]
        p_prog["finances"] = [
            {"id": f"{pid}-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "提交网申时核对当期申请费。",
             "sourceIds": ["polyu-eee-20261111-fee"],
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元；兼读每年 49,500 港元。录取后另有注册费及抵扣安排。",
             "action": "按资助类别和修读模式核对校级学费。",
             "sourceIds": ["polyu-eee-20261111-tuition"],
             "rates": [
                 {"value": 99000, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制无助学金"},
                 {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制有助学金"},
                 {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "兼读"},
             ]},
        ]
        catalog["programs"].append(p_prog)

    cuhk_med = load("cuhk-medicine-admissions-20261130.json")
    catalog["sources"].extend(cuhk_med["sources"])
    for pid, title, src, scope_text, sel_text, extra_reqs in (
        ("cuhk-biomedsci-rpg-2027", "生物医学研究学位", cuhk_med["sources"][0],
         "香港中文大学医学院生物医学学部。方向包括肿瘤生物学与实验治疗、神经/血管与代谢生物学、发育与再生生物学。2027/28 研究学位。",
         "入围申请者将获邀赴香港中文大学参加面试。",
         [{"label": "学科背景与面试", "text": "优先考虑具生物医学或生命科学相关领域荣誉学士（优先二级甲等荣誉或以上）；入围者须参加面试。",
           "action": "准备相关学科成绩证明并留意面试通知。", "sourceIds": ["cuhk-biomedsci-gs-2027-20261130"]}]),
        ("cuhk-transgenomics-rpg-2027", "转化基因组学研究学位", cuhk_med["sources"][1],
         "香港中文大学医学院外科学部转化基因组学。方向涵盖基因组学、生物信息学、计算生物学、机器学习与深度学习。2027/28 研究学位。",
         "按港中文研究院要求在线提交申请，须完成课程、学位论文及口试。",
         []),
        ("cuhk-publichealth-rpg-2027", "公共卫生研究学位", cuhk_med["sources"][2],
         "香港中文大学医学院赛马会公共卫生及基层医疗学院。方向涵盖慢病与基层医疗、生信与医疗大数据机器学习、环境健康与传染病及全球卫生。2027/28 研究学位。",
         "按港中文研究院要求提交申请；硕博课程衔接，经学部批准可按规定互转。",
         []),
        ("cuhk-nursing-rpg-2027", "护理学研究学位", cuhk_med["sources"][3],
         "香港中文大学医学院那打素护理学院。方向包括肿瘤及纾缓护理、心血管代谢及中风护理、老龄化与心理健康。2027/28 研究学位。",
         "按港中文研究院要求提交申请，必要时须参加面试。",
         [{"label": "MPhil 英文研究陈述（600 词）", "degrees": ["MPhil"],
           "text": "MPhil 须提交 600 词英文书面研究兴趣陈述及简要研究计划大纲。标准学制全日制 2 年、兼读 3 年。",
           "action": "按 600 词要求撰写英文研究兴趣陈述与大纲。", "sourceIds": ["cuhk-nursing-gs-2027-20261130"]},
          {"label": "PhD 英文研究计划大纲（1,000 词）", "degrees": ["PhD"],
           "text": "PhD 须提交 1,000 词英文研究计划大纲并阐述所选研究方向依据。标准学制全日制 4 年（具认可研究硕士 3 年）、兼读 64 个月（具认可研究硕士 48 个月）。",
           "action": "按 1,000 词要求准备英文研究计划大纲及选题依据。", "sourceIds": ["cuhk-nursing-gs-2027-20261130"]}]),
        ("cuhk-ent-rpg-2027", "耳鼻咽喉与言语沟通科学研究学位", cuhk_med["sources"][4],
         "香港中文大学医学院耳鼻咽喉—头颈外科及沟通科学学部。方向涵盖微创手术、植入式助听装置、头颈肿瘤标志物、言语吞咽障碍与听力学。2027/28 研究学位。",
         "按港中文研究院要求在线提交申请及 4 页英文研究计划。",
         [{"label": "4 页英文研究计划", "text": "除研究院一般材料外，申请者须提交一份 4 页的英文研究计划。",
           "action": "按 4 页篇幅撰写英文研究计划后上传网申。", "sourceIds": ["cuhk-ent-gs-2027-20261130"]}]),
    ):
        sid = src["id"]
        med_prog = program(
            pid, "cuhk", title, ["MPhil", "PhD"], scope_text,
            "unknown", "项目页未注明强制提前联系导师，建议结合学部官网查看导师研究方向。", [sid],
            sel_text, [sid, "cuhk-gs-requirements"],
            [
                deadline("常规主轮截止", "2026-12-01", [sid]),
                deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ],
            [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"],
            "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。",
        )
        med_prog["entryUrl"] = src["url"]
        med_prog["requirements"] = [
            {"label": "MPhil 学历", "degrees": ["MPhil"],
             "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
             "action": "核对硕士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "PhD 学历", "degrees": ["PhD"],
             "text": "按研究院 MPhil–PhD 项目的博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
             "action": "核对博士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]},
            *extra_reqs,
            {"label": "英语及申请材料",
             "text": "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。",
             "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]},
        ]
        med_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(med_prog)

    cuhk_ba = load("cuhk-business-admissions-20261130.json")
    catalog["sources"].extend(cuhk_ba["sources"])
    for pid, title, src, phd_only, scope_text in (
        ("cuhk-dot-rpg-2027", "决策、运营与科技研究学位", cuhk_ba["sources"][0], False,
         "香港中文大学商学院决策、运营与科技学系。方向涵盖商业经济、管理信息系统、运营管理及量化方法（博弈论、计量与机器学习）。2027/28 研究学位。"),
        ("cuhk-finance-rpg-2027", "金融学研究学位（MPhil 暂停直接申请）", cuhk_ba["sources"][1], True,
         "香港中文大学商学院金融学系。方向涵盖行为金融、公司金融、衍生品、实证资产定价及金融市场与机构。项目页注明 MPhil 当前不接受入学申请。"),
        ("cuhk-accountancy-rpg-2027", "会计学研究学位（MPhil 暂停直接申请）", cuhk_ba["sources"][2], True,
         "香港中文大学商学院会计学院。方向涵盖财务会计、管理会计与信息系统、审计及国际与中国会计。项目页注明 MPhil 当前不接受入学申请。"),
        ("cuhk-management-rpg-2027", "管理学研究学位", cuhk_ba["sources"][3], False,
         "香港中文大学商学院管理学系。方向涵盖组织行为学、人力资源管理、战略管理、国际商务及创业学。2027/28 研究学位。"),
        ("cuhk-marketing-rpg-2027", "市场学研究学位", cuhk_ba["sources"][4], False,
         "香港中文大学商学院市场学系。方向涵盖消费者行为、结构计量与机器学习实证建模、博弈与实验分析建模。2027/28 研究学位。"),
    ):
        sid = src["id"]
        ba_note = ("研究院项目页备注 MPhil Stream 当前不接受入学申请，仅开放博士直接申请；普通轮次仅注明日期。"
                   if phd_only else "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。")
        ba_prog = program(
            pid, "cuhk", title, ["MPhil", "PhD"], scope_text,
            "unknown", "每位学生入读后由院系教师直接指导；申请前是否须先联系导师请核对商学院硕博项目网站。", [sid],
            "除港中文研究院一般要求外，须满足商学院规定的入学条件并完成书面资格考与论文答辩。", [sid, "cuhk-gs-requirements"],
            [
                deadline("常规主轮截止", "2026-12-01", [sid]),
                deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ],
            [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"],
            ba_note,
        )
        ba_prog["entryUrl"] = src["url"]
        ba_reqs = []
        if not phd_only:
            ba_reqs.append({"label": "MPhil 学历", "degrees": ["MPhil"],
                            "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
                            "action": "核对硕士路线的学历资格及商学院补充要求。", "sourceIds": ["cuhk-gs-requirements", sid]})
        ba_reqs.extend([
            {"label": "PhD 学历", "degrees": ["PhD"],
             "text": "按研究院 MPhil–PhD 项目的博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
             "action": "核对博士路线的学历资格及商学院补充要求。", "sourceIds": ["cuhk-gs-requirements", sid]},
            {"label": "商学院特定入学要求",
             "text": "除研究院一般条件外，须满足港中文商学院设定的具体入学要求（如标准化考试及背景材料，详见商学院项目网站）。",
             "action": "核对商学院官网公布的具体考试与材料细则。", "sourceIds": [sid]},
            {"label": "英语及申请材料",
             "text": "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。",
             "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]},
        ])
        ba_prog["requirements"] = ba_reqs
        ba_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(ba_prog)
        if phd_only:
            catalog["directApplicationRoutes"][pid] = {
                "cycle": CYCLE,
                "degrees": ["PhD"],
                "sourceId": sid,
                "checkedAt": "2026-11-30",
            }

    relay9 = load("cuhk-socsci-polyu-bus-admissions-20261130.json")
    catalog["sources"].extend(relay9["sources"])
    for pid, title, degs, src, scope_text, contact_text, sel_text, clearing_date, extra_reqs, note_text in (
        ("cuhk-esgs-rpg-2027", "地球系统与地理信息科学研究学位", ["MPhil", "PhD"], relay9["sources"][0],
         "香港中文大学跨学院地球系统与地理信息科学学部（ESGS）。方向涵盖卫星遥感、地理信息系统、社会/空间与环境及城市与都市区。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，可结合学部官网核对导师研究方向。",
         "按港中文研究院要求在线提交申请及学习计划，入读后须通过两项综合考试。",
         "2027-03-31",
         [{"label": "MPhil 学习计划", "degrees": ["MPhil"],
           "text": "除研究院一般要求外，MPhil 方向须提交学习计划（study plan）供评审。",
           "action": "撰写学习计划后随网申一并上传。", "sourceIds": ["cuhk-esgs-gs-2027-20261130"]},
          {"label": "PhD 学习计划与研究证明", "degrees": ["PhD"],
           "text": "PhD 方向须提交学习计划，并附强学术推荐或已发表论文等研究能力证明。",
           "action": "准备学习计划、过往论文及学术推荐材料。", "sourceIds": ["cuhk-esgs-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-econ-rpg-2027", "经济学研究学位", ["MPhil", "PhD"], relay9["sources"][1],
         "香港中文大学社会科学院经济学系。2027/28 研究学位，强调经济学与数学/统计基础，不设清理轮。",
         "项目页未注明强制提前联系导师，建议先核对经济学系招生页要求。",
         "须在主轮截止前提交完整扫描件；推荐信须于 2026 年 12 月 4 日（或系统更早日期）前送达；无清理轮。",
         None,
         [{"label": "学科与 GRE 要求",
           "text": "MPhil 须经济学或相关学士及良好数学/统计背景；PhD 通常须相关硕士（优秀本科具研究潜力亦可申请）。所有 PhD 及非本地 MPhil（除持香港院校学位之 MPhil）须考 GRE General（院校码 3153、系码 1801；缺 GRE 仍可考虑但处劣势）。",
           "action": "确认 GRE 考点送分（3153/1801）及 TOEFL 送分代码（0812/84）。", "sourceIds": ["cuhk-econ-gs-2027-20261130"]},
          {"label": "PhD 研究计划或工作论文", "degrees": ["PhD"],
           "text": "PhD 申请者须提交约 5 页研究计划及/或已完成的工作论文，并在文件名注明材料类型。",
           "action": "准备约 5 页研究计划或工作论文并明确标注文档类型。", "sourceIds": ["cuhk-econ-gs-2027-20261130"]},
          {"label": "推荐信与证明材料",
           "text": "须缴清申请费后由系统发送推荐邀请；推荐信提交截止为 2026 年 12 月 4 日（PhD 三封、MPhil 两封）。简历所列论文、奖项与实习均须按类合并为单一 PDF 上传证明。",
           "action": "尽早完成缴费并提醒推荐人于 12 月 4 日前提交。", "sourceIds": ["cuhk-econ-gs-2027-20261130"]}],
         "项目页明确注明无清理轮（No clearing round），仅设 2026-12-01 主轮；博士 HKPFS 具体时间仅适用于奖学金申请。"),
        ("cuhk-grm-rpg-2027", "地理与资源管理研究学位", ["MPhil", "PhD"], relay9["sources"][2],
         "香港中文大学社会科学院地理与资源管理学系。方向涵盖地理空间数据科学、自然环境与资源管理、城市与区域发展、智慧可持续城市及博士计算社会科学（CSS）专修。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，拟申博士 CSS 专修须在入学前提出。",
         "所有申请者须提交研究计划；PhD 申请者另须提供硕士论文或学术论文。",
         "2027-03-31",
         [{"label": "背景与研究计划",
           "text": "本科须具地理或其他相关学科基础训练；所有申请者均须提交研究计划。",
           "action": "准备研究计划并核对地理或相关学科课程背景。", "sourceIds": ["cuhk-grm-gs-2027-20261130"]},
          {"label": "PhD 硕士学位与论文样本", "degrees": ["PhD"],
           "text": "PhD 申请者须具地理或相关领域硕士学位，并提交硕士论文或学术论文。",
           "action": "准备硕士学位证明及硕士论文或代表性学术论文。", "sourceIds": ["cuhk-grm-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-psychology-rpg-2027", "心理学研究学位", ["MPhil", "PhD"], relay9["sources"][3],
         "香港中文大学社会科学院心理学系。涵盖认知、教育、健康与社区、工业组织、毕生发展、神经、知觉、人格、定量、社会心理及博士 CSS 专修。2027/28 研究学位。",
         "项目页备注：须在研究陈述标题中明确注明拟选意向导师（potential supervisor）。",
         "全部申请材料（含保密推荐信）须在截止日期当日或之前送达心理学学部。",
         "2027-03-31",
         [{"label": "MPhil 绩点与 750 词研究兴趣陈述", "degrees": ["MPhil"],
           "text": "须具心理学或相关学士且总 GPA ≥ 3.0；提交完整简历、750 词英文研究兴趣陈述与论证、职业目标与规划陈述，并在陈述标题注明意向导师。",
           "action": "核对 GPA ≥ 3.0，撰写 750 词英文陈述并在标题标明意向导师。", "sourceIds": ["cuhk-psychology-gs-2027-20261130"]},
          {"label": "PhD 绩点、论文背景与 2,500 词计划", "degrees": ["PhD"],
           "text": "须具心理学或相关学士、总 GPA ≥ 3.5 或二级甲等以上荣誉，并已完成个人指导研究论文；提交完整简历、2,500 词及以上英文研究计划与职业规划陈述，并在标题注明意向导师。",
           "action": "准备个人指导研究论文证明及 2,500 词以上英文研究计划。", "sourceIds": ["cuhk-psychology-gs-2027-20261130"]}],
         "普通轮次仅注明日期，且含推荐信在内的全部材料须在截止日前送达学部；HKPFS 具体时间仅适用于博士奖学金。"),
        ("cuhk-sociology-rpg-2027", "社会学研究学位", ["MPhil", "PhD"], relay9["sources"][4],
         "香港中文大学社会科学院社会学系。涵盖比较历史、经济、医学、迁移、组织、社会网络、社会分层、城市社会学及博士 CSS 专修。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，拟申博士 CSS 专修须在入学前提出。",
         "优先考虑社科基础扎实且研究兴趣明确者；所有申请者须交研究计划，PhD 须附研究能力证明。",
         "2027-03-31",
         [{"label": "学科背景与研究计划",
           "text": "优先具社会学、人类学或心理学等扎实社科背景者；所有申请者须提交研究计划；PhD 方向须附强学术推荐或过往论文等研究能力证明。",
           "action": "准备研究计划，博士申请者一并整理论文与推荐证明。", "sourceIds": ["cuhk-sociology-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-education-phd-2027", "教育学博士", ["PhD"], relay9["sources"][5],
         "香港中文大学教育学院。仅列博士（PhD）学位，方向涵盖课程与教学、教育行政与政策、教育心理学及体育运动科学。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，可结合教育学院官网核对各方向导师。",
         "须提交英文研究计划与研究能力证明，通过教育学部面试（必要时另设入学笔试）；清理轮较早为 1 月 31 日。",
         "2027-01-31",
         [{"label": "教育资历、研究计划与面试", "degrees": ["PhD"],
           "text": "建议具学位教师教育文凭（PGDE）或同等教育资历/相关经验；须交英文研究计划及过往论文、硕士论文或学术推荐等研究能力证明，并通过学部面试（必要时设笔试）。",
           "action": "注意 2027-01-31 较早清理轮，备齐英文研究计划并准备面试。", "sourceIds": ["cuhk-education-gs-2027-20261130"]}],
         "仅列 PhD 学位；清理轮早于多数院系（2027-01-31）；普通轮次仅注明日期，HKPFS 时间仅适用于奖学金申请。"),
    ):
        sid = src["id"]
        c_deadlines = [deadline("常规主轮截止", "2026-12-01", [sid])]
        if clearing_date:
            label_cl = "清理轮截止" if pid == "cuhk-education-phd-2027" else "清理轮截止，须仍有学额"
            c_deadlines.append(deadline(label_cl, clearing_date, [sid]))
        c_deadlines.extend([
            deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
        ])
        c_prog = program(
            pid, "cuhk", title, degs, scope_text,
            "unknown", contact_text, [sid], sel_text, [sid, "cuhk-gs-requirements"],
            c_deadlines, [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"], note_text,
        )
        c_prog["entryUrl"] = src["url"]
        c_reqs = []
        if "MPhil" in degs:
            c_reqs.append({"label": "MPhil 学历", "degrees": ["MPhil"],
                           "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
                           "action": "核对硕士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
        c_reqs.append({"label": "PhD 学历", "degrees": ["PhD"],
                       "text": "按研究院博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
                       "action": "核对博士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
        c_reqs.extend(extra_reqs)
        c_reqs.append({"label": "英语及申请材料",
                       "text": ("研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历成绩文件与三份推荐。"
                                if degs == ["PhD"] else
                                "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。"),
                       "action": "打开研究院当期材料和英语要求，按学位准备。", "sourceIds": ["cuhk-gs-requirements", "cuhk-gs-documents"]})
        c_prog["requirements"] = c_reqs
        c_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(c_prog)

    for pid, title, degs, full_time_only, src, scope_text, contact_text, sel_text, due_date, doc_text, doc_action, exam_req, note_text in (
        ("polyu-af-phd-sept-2027", "会计及金融博士", ["PhD"], True, relay9["sources"][6],
         "港理工工商管理学院会计及金融学院（AF），2027 年 9 月仅列全日制 PhD（3/4 年制）。方向涵盖会计与审计、公司金融与资产定价。",
         "拟任理大或合作院校导师及非学术人士不可担任学术推荐人；是否提前联系导师请核对商学院研究学位页。",
         "按校级网申于 2027 年 2 月 28 日前提交；页面注明优先考虑 12 月 1 日前以理大为首选申请 HKPFS 者。",
         "2027-02-28",
         "必交两份学术推荐（须大学或机构邮箱）、简历、个人陈述、标准表格研究计划、过往研究作品及全部本科及硕士（如适用）成绩单与证书。",
         "注意 2027-02-28 截止，准备过往研究作品、标准研究计划表及两位学术推荐人。",
         {"label": "GMAT 或 GRE（考点成绩）", "degrees": ["PhD"],
          "text": "须提交 GMAT Focus Edition / GMAT / GRE 成绩，有效期自考试日起 5 年；仅接受考点（test centre）考试成绩。",
          "action": "核对 5 年内有效的考点 GMAT/GRE 成绩并上传。", "sourceIds": ["polyu-af-phd-2027-20261130"]},
         "仅列全日制 PhD；2027-02-28 截止适用于 2027 年 9 月博士申请，HKPFS 截止 12 月 1 日并获优先考虑。"),
        ("polyu-lms-phd-sept-2027", "物流及航运博士", ["PhD"], True, relay9["sources"][7],
         "港理工工商管理学院物流及航运学系（LMS），2027 年 9 月仅列全日制 PhD（3/4 年制）。方向涵盖航空管理、海商法与航运金融、海事研究、运营与供应链及交通物流管理。",
         "拟任理大或合作院校导师及非学术人士不可担任学术推荐人；申请前联系导师安排请核对商学院页面。",
         "因学额有限，页面强烈建议于 2026 年 12 月 1 日前提交（之后除非首轮仍有余位，通常不予考虑）；系统截止 2027 年 4 月 30 日。",
         "2027-04-30",
         "必交两份学术推荐（须大学或机构邮箱）、简历、标准表格研究计划、过往研究作品及全部本科及硕士（如适用）成绩单与证书。",
         "尽量赶 2026-12-01 首轮提交，备齐标准研究计划表与过往研究作品。",
         {"label": "GMAT 或 GRE 分数线", "degrees": ["PhD"],
          "text": "须达 GMAT ≥ 600、GMAT Focus ≥ 575 或 GRE Verbal ≥ 150 且 Quantitative ≥ 162；网申时可暂不提交，但须在注册入学前满足。",
          "action": "按 GMAT 600 / Focus 575 / GRE V150+Q162 规划考试，确保注册前达标。", "sourceIds": ["polyu-lms-phd-2027-20261130"]},
         "仅列全日制 PhD；系统截止 2027-04-30，但学系强烈建议 2026-12-01 前递交首轮申请。"),
        ("polyu-mm-phd-sept-2027", "管理及市场博士", ["PhD"], True, relay9["sources"][8],
         "港理工工商管理学院管理及市场学系（MM），2027 年 9 月仅列全日制 PhD（3/4 年制）。方向涵盖战略管理、组织行为、管理信息系统、消费者行为及定量营销与战略。",
         "拟任理大或合作院校导师及非学术人士不可担任学术推荐人；申请前联系导师安排请核对商学院页面。",
         "因学额有限，强烈建议 2026 年 12 月 1 日前提交（之后仅视首轮余位考虑）；项目截止为 2027 年 1 月 31 日。",
         "2027-01-31",
         "必交两份学术推荐（须大学或机构邮箱）、简历、标准表格研究计划、过往研究作品及全部学历成绩单与证书；雇主推荐为选交。",
         "注意 2027-01-31 较早截止并尽量赶 12 月 1 日首轮，备齐标准研究计划表与过往研究作品。",
         {"label": "GMAT 或 GRE 分数线（考点成绩）", "degrees": ["PhD"],
          "text": "须提交 5 年内有效考点考试成绩：常规博士须 GMAT Focus ≥ 605 / GMAT ≥ 650 / 同等 GRE；双博士项目须 GMAT Focus ≥ 525 / GMAT ≥ 550 / 同等 GRE。",
          "action": "确认考点成绩达到对应轨道最低分数线并上传。", "sourceIds": ["polyu-mm-phd-2027-20261130"]},
         "仅列全日制 PhD；项目截止 2027-01-31 且强烈建议 2026-12-01 前递交首轮申请。"),
        ("polyu-apss-rpg-sept-2027", "应用社会科学研究学位", ["MPhil", "PhD"], False, relay9["sources"][9],
         "港理工医疗及社会科学院应用社会科学系（APSS），2027 年 9 月，全日制或兼读。涵盖家庭/儿童/青年与老龄化、性别/族群与劳动及社会政策等应用社科研究。",
         "项目页按方向列示多位教师邮箱，可按研究领域提前联系核对导师匹配。",
         "按校级网申于 2027 年 5 月 31 日前提交标准表格研究计划与必交材料。",
         "2027-05-31",
         "必交两份学术推荐、简历、个人陈述、官网标准表格研究计划及全部本科与硕士（如适用）成绩单证书；论文/奖项/执业资格及硕士含重要研究成分证明为选交。",
         "从项目页下载标准研究计划表，并联系两位学术推荐人。",
         None,
         "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。"),
    ):
        sid = src["id"]
        p_prog = program(
            pid, "polyu", title, degs, scope_text,
            "unknown", contact_text, [sid], sel_text, [sid],
            [deadline("2027 年 9 月入学截止", due_date, [sid], degree="PhD" if degs == ["PhD"] else None)],
            [sid, "polyu-rpg-requirements", "polyu-eee-20261111-fee", "polyu-eee-20261111-tuition"],
            note_text,
        )
        p_prog["entryUrl"] = src["url"]
        p_reqs = [req for req in polyu_base_reqs if not req.get("degrees") or set(req["degrees"]) <= set(degs)]
        if exam_req:
            p_reqs.append(exam_req)
        p_reqs.append({"label": "申请材料与推荐人", "text": doc_text, "action": doc_action, "sourceIds": [sid]})
        p_prog["requirements"] = p_reqs
        tuition_rates = [
            {"value": 99000, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制无助学金"},
            {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制有助学金"},
        ]
        if not full_time_only:
            tuition_rates.append({"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "兼读"})
        p_prog["finances"] = [
            {"id": f"{pid}-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "提交网申时核对当期申请费。",
             "sourceIds": ["polyu-eee-20261111-fee"],
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "学费",
             "text": ("2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元（本项目仅列全日制）。录取后另有注册费及抵扣安排。"
                      if full_time_only else
                      "2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元；兼读每年 49,500 港元。录取后另有注册费及抵扣安排。"),
             "action": "按资助类别和修读模式核对校级学费。",
             "sourceIds": ["polyu-eee-20261111-tuition"],
             "rates": tuition_rates},
        ]
        catalog["programs"].append(p_prog)

    relay10 = load("hkust-sbm-shss-polyu-fh-admissions-20261130.json")
    catalog["sources"].extend(relay10["sources"])
    for pid, title, src, sbm_phd_only, scope_text, dls, extra_reqs, note_text in (
        ("hkust-acct-rpg-2027", "会计学（硕博贯通，MPhil不单独招生）", relay10["sources"][0], True,
         "香港校区商学院会计学系，2027/28 秋季硕博贯通；MPhil 不开放单独申请，网申须直接选择 PhD。",
         [("秋季非本地申请截止", "2027-03-15"), ("秋季本地申请截止", "2027-07-15")],
         [{"label": "MPhil 不单独招生", "text": "课程目录明确：MPhil 仅设于硕博贯通培养方案内，不开放单独申请，网申系统须选择 PhD 项目。",
           "action": "在港科大网申系统选择 PhD 项目递交。", "sourceIds": ["hkust-acct-2027-20261130"]},
          {"label": "GMAT 或 GRE 要求", "text": "须提交合格 GMAT 或 GRE 成绩；持港科大商学院 MPhil 学位者可获豁免。",
           "action": "提前规划 GMAT 或 GRE 考试与送分。", "sourceIds": ["hkust-acct-2027-20261130"]}],
         "MPhil 仅经硕博贯通培养，不开放单独申请；普通秋季截止仅注明日期，HKPFS 两个具体时间仅适用于博士奖学金。"),
        ("hkust-econ-rpg-2027", "经济学（硕博贯通，MPhil不单独招生）", relay10["sources"][1], True,
         "香港校区商学院经济学系，2027/28 秋季硕博贯通；MPhil 不开放单独申请，网申须直接选择 PhD。",
         [("秋季常规截止（本地与非本地）", "2026-12-01")],
         [{"label": "MPhil 不单独招生", "text": "课程目录明确：MPhil 仅设于硕博贯通培养方案内，不开放单独申请，网申系统须选择 PhD 项目。",
           "action": "在港科大网申系统选择 PhD 项目递交。", "sourceIds": ["hkust-econ-2027-20261130"]},
          {"label": "GMAT 或 GRE 要求", "text": "须提交合格 GMAT 或 GRE 成绩；持港科大商学院 MPhil 学位者可获豁免。",
           "action": "提前规划 GMAT 或 GRE 考试并注意 2026-12-01 较早截止。", "sourceIds": ["hkust-econ-2027-20261130"]}],
         "MPhil 仅经硕博贯通培养，不开放单独申请；常规截止为 2026-12-01，HKPFS 两个具体时间仅适用于博士奖学金。"),
        ("hkust-mark-rpg-2027", "市场学（硕博贯通，MPhil不单独招生）", relay10["sources"][2], True,
         "香港校区商学院市场学系，2027/28 秋季硕博贯通；MPhil 不开放单独申请，网申须直接选择 PhD。",
         [("秋季常规截止（本地与非本地）", "2027-01-15")],
         [{"label": "MPhil 不单独招生", "text": "课程目录明确：MPhil 仅设于硕博贯通培养方案内，不开放单独申请，网申系统须选择 PhD 项目。",
           "action": "在港科大网申系统选择 PhD 项目递交。", "sourceIds": ["hkust-mark-2027-20261130"]},
          {"label": "GMAT 或 GRE 要求", "text": "须提交合格 GMAT 或 GRE 成绩；持港科大商学院 MPhil 学位者可获豁免。",
           "action": "提前规划 GMAT 或 GRE 考试并注意 2027-01-15 截止。", "sourceIds": ["hkust-mark-2027-20261130"]}],
         "MPhil 仅经硕博贯通培养，不开放单独申请；常规截止为 2027-01-15，HKPFS 两个具体时间仅适用于博士奖学金。"),
        ("hkust-mgmt-rpg-2027", "管理学（硕博贯通，MPhil不单独招生）", relay10["sources"][3], True,
         "香港校区商学院管理学系，2027/28 秋季硕博贯通；MPhil 不开放单独申请，且学系强烈倾向全日制修读。",
         [("秋季常规截止（本地与非本地）", "2026-12-01")],
         [{"label": "MPhil 不单独招生", "text": "课程目录明确：MPhil 仅设于硕博贯通培养方案内，不开放单独申请，网申系统须选择 PhD 项目。",
           "action": "在港科大网申系统选择 PhD 项目递交。", "sourceIds": ["hkust-mgmt-2027-20261130"]},
          {"label": "GMAT/GRE 与全日制偏好", "text": "须提交合格 GMAT 或 GRE 成绩（持港科大商学院 MPhil 学位者豁免）；页面另注明强烈倾向全日制修读。",
           "action": "准备 GMAT/GRE 成绩并优先按全日制规划。", "sourceIds": ["hkust-mgmt-2027-20261130"]}],
         "MPhil 仅经硕博贯通培养，不开放单独申请；常规截止为 2026-12-01，HKPFS 两个具体时间仅适用于博士奖学金。"),
        ("hkust-om-rpg-2027", "营运管理学（硕博贯通，MPhil不单独招生）", relay10["sources"][4], True,
         "香港校区商学院营运管理方向，2027/28 秋季硕博贯通；MPhil 不开放单独申请，分两轮审理。",
         [("秋季第一轮截止（本地与非本地）", "2026-12-31"), ("秋季第二轮截止（本地与非本地）", "2027-04-01")],
         [{"label": "MPhil 不单独招生", "text": "课程目录明确：MPhil 仅设于硕博贯通培养方案内，不开放单独申请，网申系统须选择 PhD 项目。",
           "action": "在港科大网申系统选择 PhD 项目递交。", "sourceIds": ["hkust-om-2027-20261130"]},
          {"label": "GMAT 或 GRE 要求", "text": "须提交合格 GMAT 或 GRE 成绩；持港科大商学院 MPhil 学位者可获豁免。",
           "action": "按第一轮 2026-12-31 或第二轮 2027-04-01 安排 GMAT/GRE 送分。", "sourceIds": ["hkust-om-2027-20261130"]}],
         "MPhil 仅经硕博贯通培养，不开放单独申请；设 2026-12-31 与 2027-04-01 两轮，HKPFS 时间仅适用于博士奖学金。"),
        ("hkust-huma-rpg-2027", "人文学研究学位", relay10["sources"][5], False,
         "香港校区人文社会科学学院人文学部，2027/28 秋季 MPhil/PhD。全日制与兼读分开核对，持学生签证非本地生不可兼读。",
         [("秋季常规截止（本地与非本地）", "2027-01-28")],
         [],
         "常规截止为 2027-01-28（滚动审理），仅注明日期；HKPFS 两个具体时间仅适用于博士奖学金。"),
        ("hkust-sosc-rpg-2027", "社会科学研究学位", relay10["sources"][6], False,
         "香港校区人文社会科学学院社会科学部，2027/28 秋季 MPhil/PhD。全日制与兼读分开核对，持学生签证非本地生不可兼读。",
         [("秋季常规截止（本地与非本地）", "2027-01-03")],
         [],
         "常规截止为 2027-01-03（滚动审理），仅注明日期；HKPFS 两个具体时间仅适用于博士奖学金。"),
    ):
        sid = src["id"]
        h_deadlines = [deadline(lbl, dt, [sid]) for lbl, dt in dls] + [
            deadline("HKPFS 第一步：研究资助局", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
            deadline("HKPFS 第二步：港科大", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
        ]
        h_prog = program(
            pid, "hkust", title, ["MPhil", "PhD"], scope_text,
            "unknown", "课程目录未注明申请前必须先联系导师，请按学系主页与研究院网申指引核对。", [sid],
            "经港科大霍英东研究生院网申，滚动审理。香港博士奖学金另有 RGC 与港科大两步申请。", [sid],
            h_deadlines, [sid, fytgs_docs_ref, mech_tuition], note_text,
        )
        h_prog["entryUrl"] = src["url"]
        h_reqs = []
        if not sbm_phd_only:
            h_reqs.append({"label": "MPhil 学历与学制", "degrees": ["MPhil"],
                           "text": "认可院校学士学位或同等资格。标准修读年限为全日制 2 年、兼读 4 年。",
                           "action": "准备学历与成绩证明并核对修读模式。", "sourceIds": [sid]})
        h_reqs.extend([
            {"label": "PhD 学历与学制", "degrees": ["PhD"],
             "text": "认可院校学士且成绩优异，或在研究生阶段全日制至少一年、兼读至少两年并表现合格。具相关研究硕士通常全日制 3 年、其余 4 年；兼读 6 年。",
             "action": "按自己适用的学历路径准备证明并核对学制。", "sourceIds": [sid]},
            *extra_reqs,
            {"label": "英语成绩",
             "text": "IELTS 学术类总分至少 6.5、各项至少 5.5。TOEFL iBT 在 2026 年 1 月 21 日前考试须 80 分，自该日起须 4.5 分（亦列 pBT 550 / 修订纸笔 60）。须单次成绩且不接受居家考试；英语母语或英语授课学士豁免另核。",
             "action": "按实际考试日期、考试类型与适用豁免核对。", "sourceIds": [sid]},
            {"label": "申请材料与学术推荐",
             "text": "网申扫描上传身份证明、完整高等教育成绩单与学位证、学校评分制度说明、英语证明、研究计划与过往研究经历，并提名 2 至 5 位学术推荐人在线填报。申请阶段无须邮寄纸质正本，除非项目办公室另行要求。",
             "action": "按霍英东研究生院材料清单准备扫描件并提前联系 2 至 5 位推荐人。", "sourceIds": [fytgs_docs_ref]},
            {"label": "兼读与签证身份",
             "text": "持学生签证或入境许可的非本地学生不能在香港修读兼读研究学位。",
             "action": "按签证身份与修读模式核对申请安排。", "sourceIds": [sid]},
        ])
        h_prog["requirements"] = h_reqs
        h_prog["finances"] = [
            {"id": f"{pid}-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "180 港元。", "action": "在申请系统核对付款。", "sourceIds": [sid],
             "rates": [{"value": 180, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "经网申缴付"}]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "学费",
             "text": "2027/28 学年每年 49,500 港元，全日制及兼读适用。", "action": "按入学学年核对教务处费率。",
             "sourceIds": [mech_tuition],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制或兼读"}]},
        ]
        catalog["programs"].append(h_prog)
        if sbm_phd_only:
            catalog["directApplicationRoutes"][pid] = {
                "cycle": CYCLE,
                "degrees": ["PhD"],
                "sourceId": sid,
                "checkedAt": "2026-11-30",
            }

    for pid, title, degs, full_time_only, src, scope_text, contact_text, sel_text, doc_text, doc_action, note_text in (
        ("polyu-engl-phd-sept-2027", "英文及传意博士", ["PhD"], True, relay10["sources"][7],
         "港理工人文学院英文及传意学系（ENGL），2027 年 9 月仅列全日制 PhD。方向涵盖应用语言学、社会语言学、专业传意、AI 与数据分析及话语分析。",
         "必交材料单列致意向导师自荐信（Cover Letter to Supervisor），建议申请前先确定研究匹配的导师。",
         "按校级网申于 2027 年 5 月 31 日前提交标准表格研究计划、致意向导师自荐信及必交材料。",
         "必交两份学术推荐报告、官网标准表格研究计划、含评分制度的成绩单及学位证书，以及致意向导师自荐信（Cover Letter to Supervisor）。",
         "准备致意向导师自荐信、官网标准研究计划表及带评分说明的成绩单。",
         "仅列全日制 PhD；2027-05-31 截止适用于九月博士申请，奖学金额外截止请按对应计划核对。"),
        ("polyu-chc-rpg-sept-2027", "中国历史及文化研究学位", ["MPhil", "PhD"], False, relay10["sources"][8],
         "港理工人文学院中国历史及文化学系（CHC），2027 年 9 月，全日制或兼读。聚焦中国历史、中国文化与跨文化研究。",
         "页面未单列强制提前联系导师要求，可按研究方向查看学系师资。",
         "按校级网申于 2027 年 5 月 31 日前提交标准表格研究计划与必交材料。",
         "必交两份学术推荐报告、官网标准表格研究计划及成绩单与学历证书。",
         "从项目页下载标准研究计划表，并联系两位学术推荐人。",
         "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。"),
        ("polyu-lst-rpg-sept-2027", "语言科学与技术研究学位", ["MPhil", "PhD"], False, relay10["sources"][9],
         "港理工人文学院语言科学与技术学系（LST），2027 年 9 月，全日制或兼读。结合核心语言学、认知神经与 AI/大数据计算方法，面向传意、教育及医疗应用。",
         "页面未单列强制提前联系导师要求，可结合学系跨学科研究方向查看导师。",
         "按校级网申于 2027 年 5 月 31 日前提交标准表格研究计划与必交材料。",
         "必交两份学术推荐报告、简历、官网标准表格研究计划，以及本科及硕士（如适用）成绩单与学历证书。",
         "从项目页下载标准研究计划表，备齐简历与两位学术推荐人。",
         "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。"),
        ("polyu-aih-rpg-sept-2027", "人工智能与人文研究学位", ["MPhil", "PhD"], False, relay10["sources"][10],
         "港理工人文学院人工智能与人文学科部（AIH，2026 年 1 月 1 日成立），2027 年 9 月，全日制或兼读。涵盖计算语言学、AI 语言神经科学、数字人文及 AI 教育传意。",
         "页面未单列强制提前联系导师要求，建议核对新设学部各方向师资。",
         "按校级网申于 2027 年 5 月 31 日前提交标准表格研究计划与必交材料。",
         "必交两份学术推荐报告、简历、官网标准表格研究计划，以及本科及硕士（如适用）成绩单与学历证书。",
         "从项目页下载标准研究计划表，备齐简历与两位学术推荐人。",
         "普通入学截止适用于此处的九月硕博申请。奖学金和推荐报告的额外截止请按对应计划核对。"),
    ):
        sid = src["id"]
        fh_prog = program(
            pid, "polyu", title, degs, scope_text,
            "unknown", contact_text, [sid], sel_text, [sid],
            [deadline("2027 年 9 月入学截止", "2027-05-31", [sid], degree="PhD" if degs == ["PhD"] else None)],
            [sid, "polyu-rpg-requirements", "polyu-eee-20261111-fee", "polyu-eee-20261111-tuition"],
            note_text,
        )
        fh_prog["entryUrl"] = src["url"]
        fh_prog["requirements"] = [
            *[req for req in polyu_base_reqs if not req.get("degrees") or set(req["degrees"]) <= set(degs)],
            {"label": "申请材料与推荐人", "text": doc_text, "action": doc_action, "sourceIds": [sid]},
        ]
        fh_rates = [
            {"value": 99000, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制无助学金"},
            {"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "全日制有助学金"},
        ]
        if not full_time_only:
            fh_rates.append({"value": 49500, "currency": "HKD", "unit": "academic_year", "basis": "academic_year", "cycle": CYCLE, "condition": "兼读"})
        fh_prog["finances"] = [
            {"id": f"{pid}-application-fee", "kind": "application_fee", "label": "申请费",
             "text": "2027/28 申请费为 600 港元，提交网申时支付。",
             "action": "提交网申时核对当期申请费。",
             "sourceIds": ["polyu-eee-20261111-fee"],
             "rates": [{"value": 600, "currency": "HKD", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "提交申请时缴付"}]},
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "学费",
             "text": ("2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元（本项目仅列全日制）。录取后另有注册费及抵扣安排。"
                      if full_time_only else
                      "2027/28 全日制无助学金每年 99,000 港元，有助学金每年 49,500 港元；兼读每年 49,500 港元。录取后另有注册费及抵扣安排。"),
             "action": "按资助类别和修读模式核对校级学费。",
             "sourceIds": ["polyu-eee-20261111-tuition"],
             "rates": fh_rates},
        ]
        catalog["programs"].append(fh_prog)

    relay11 = load("hku-faculties-cuhk-law-socsci-admissions-20261130.json")
    catalog["sources"].extend(relay11["sources"])
    r11 = {src["id"]: src for src in relay11["sources"]}

    # HKU Business School PhD (PhD-only, GMAT/GRE, higher English bar)
    hku_bus_sid = "hku-business-phd-2027-20261130"
    hku_bus = program(
        "hku-business-phd-2027", "hku", "经管学院博士", ["PhD"],
        "香港大学经管学院（HKU Business School）全日制 3 年/4 年制 PhD，覆盖六个商科与经济研究领域。2027/28 学年仅秋季入学。",
        "unknown", "学院招生页未强制要求提前联系导师，须直接经港大研究院网申系统递交。", [hku_bus_sid],
        "经港大研究院网申并于 2026 年 12 月 1 日前缴齐 GMAT/GRE、研究计划与两份学术推荐；逾期仅视主轮后余位考虑。",
        [hku_bus_sid],
        [
            deadline("经管学院主轮截止", "2026-12-01", [hku_bus_sid], degree="PhD"),
            deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [hku_bus_sid], clock="12:00", degree="PhD", route="HKPFS"),
        ],
        [hku_bus_sid, fees_source, phd3_source, phd4_source],
        "主轮 2026-12-01 仅注明日期，逾期仅视余位考虑；英语要求高于港大校级标准，且须提交 5 年内有效 GMAT/GRE。",
    )
    hku_bus["entryUrl"] = r11[hku_bus_sid]["url"]
    hku_bus["requirements"] = [
        {"label": "PhD 学历条件", "degrees": ["PhD"],
         "text": "须具认可大学一等荣誉学士学位（或同等资格），或荣誉学士加硕士学位；无研究型硕士者按 4 年制考虑，具研究型硕士者按 3 年制考虑。",
         "action": "按是否具研究型硕士核对 3 年/4 年制路径。", "sourceIds": [hku_bus_sid]},
        {"label": "GMAT 或 GRE（5 年内有效）", "degrees": ["PhD"],
         "text": "所有申请者须提交 5 年内有效的 GMAT（代码 FS2-WL-48）或 GRE（代码 2482）官方成绩并上传副本。",
         "action": "按代码 GRE 2482 / GMAT FS2-WL-48 安排官方送分并上传报告。", "sourceIds": [hku_bus_sid]},
        {"label": "经管学院英语要求（高于校级）", "degrees": ["PhD"],
         "text": "非英语授课境外高校毕业生须提交 2 年内有效成绩：TOEFL iBT ≥ 85（2026-01-21 前）或 ≥ 4.5（2026-01-21 起，院校码 9671 / 系码 99）；或 IELTS Academic ≥ 6.5 且单项 ≥ 6.0。",
         "action": "注意单项 ≥ 6.0 / TOEFL ≥ 85 均高于港大校级一般要求。", "sourceIds": [hku_bus_sid]},
        {"label": "申请材料", "degrees": ["PhD"],
         "text": "于主轮截止前提交完整网申、本硕成绩单与毕业证、研究计划、GMAT/GRE 与语言成绩及两份由推荐人直交的学术推荐报告。",
         "action": "提前确认两位学术推荐人能在 12 月 1 日前直交推荐报告。", "sourceIds": [hku_bus_sid]},
    ]
    hku_bus["finances"] = [{**item, "id": item["id"].replace("hku-dase-", "hku-business-")} for item in hku_common_finances]
    catalog["programs"].append(hku_bus)

    # HKU Faculty of Law (separate MPhil & PhD, Nov 15 Main Round ONLY, after_admission supervisor matching, higher English preference)
    for pid, title, deg, sid, deg_req, scope_text in (
        ("hku-law-mphil-2027", "法学研究型硕士", "MPhil", "hku-law-mphil-2027-20261130",
         "须具认可大学荣誉 LLB 或同等法学基础学历；全日制标准学制 2 年，须修读 1 门必修与 2 门选修研究方法课。",
         "香港大学法学院全日制 2 年 MPhil；2027/28 仅设主轮（2026 年 11 月 15 日已截止），委员会集体评审，不鼓励提前联系导师。"),
        ("hku-law-phd-2027", "法学博士", "PhD", "hku-law-phd-2027-20261130",
         "3 年制须荣誉 LLB 加法学研究型硕士；4 年制须荣誉 LLB 加法学授课型硕士，或一等荣誉 LLB/同等资格，并须具法学基础训练。",
         "香港大学法学院全日制 3/4 年 PhD；2027/28 仅设主轮（2026 年 11 月 15 日已截止），委员会集体评审，不鼓励提前联系导师。"),
    ):
        law_prog = program(
            pid, "hku", title, [deg], scope_text,
            "after_admission", "法学院由委员会集体评审，明确不鼓励申请前联系导师，亦不做预评估；获录取后再填报意向导师。", [sid],
            "须经港大研究院平台直申（禁止中介代申），于法学院专属主轮截止日前提交英文研究计划、简明简历及班级排名（如有）。", [sid],
            [deadline("法学院主轮截止（仅此一轮，已过）", "2026-11-15", [sid], clock="23:59", degree=deg)],
            [sid, fees_source],
            "法学院明确 2027/28 仅在主轮（2026-11-15 23:59 HKT）审理，不设补录；此处如实保留已过主轮日期。",
        )
        law_prog["entryUrl"] = r11[sid]["url"]
        law_prog["requirements"] = [
            {"label": f"{deg} 法学学历与学制", "degrees": [deg], "text": deg_req,
             "action": "核对荣誉法学学位与基础法学训练要求。", "sourceIds": [sid]},
            {"label": "法学院优先英语门槛", "degrees": [deg],
             "text": "非英语授课境外学历申请者除满足校级外，学院优先考虑 TOEFL iBT ≥ 97（2026-01-21 前）或 ≥ 5（2026-01-21 起），或 IELTS Academic ≥ 7.0 且单项 ≥ 6.5（两年有效）。",
             "action": "按 TOEFL 97/5 或 IELTS 7.0（6.5）准备语言成绩。", "sourceIds": [sid]},
            {"label": "法学院指定材料", "degrees": [deg],
             "text": "除研究院材料外，须以英文提交研究计划、简明简历，以及官方班级排名证明（如有）。",
             "action": "备齐英文研究计划、CV 与排名证明，留意下一学年 11 月中旬主轮。", "sourceIds": [sid]},
        ]
        law_prog["finances"] = [{**item, "id": item["id"].replace("hku-dase-", f"{pid}-")} for item in hku_common_finances]
        catalog["programs"].append(law_prog)

    # HKU remaining 6 faculties (Medicine, Social Sciences, Education, Architecture, Dentistry, Arts)
    for pid, title, sid, scope_text, contact_status, contact_text, extra_req, note_text in (
        ("hku-medicine-rpg-2027", "医学院研究学位", "hku-medicine-rpg-2027-20261130",
         "香港大学李嘉诚医学院（HKUMed）MPhil 与 PhD，覆盖生物医学、生医工、中医药、临床医学、护理、公共卫生及药理药剂等学院与学系。",
         "unknown", "医学院下设多学院与临床学系，申请前联系导师安排请按具体学院/研究组页面核对。",
         {"label": "医学院研究领域与单位", "text": "重点研究包括癌症、干细胞与再生医学、炎症与免疫、AI/数据科学/生物医学工程、公共卫生与传染病等，经各学院/学系及研究中心培养。",
          "action": "先在 HKUMed 学院/学系列表确认目标研究方向与导师。", "sourceIds": ["hku-medicine-rpg-2027-20261130"]},
         "医学院总览页未另列 2027/28 专属截止与收费，采用港大研究院校级轮次及费用口径；补录视主轮后学额。"),
        ("hku-socsc-rpg-2027", "社会科学学院研究学位", "hku-socsc-rpg-2027-20261130",
         "香港大学社会科学学院 MPhil 与 PhD，聚焦人口福祉、城市治理、文化公平及 AI 社会动态四大主题，涵盖地理、政治、心理、社工、社会学等学系。",
         "unknown", "学院总览页按各学系列出招生顾问（Admissions Advisor），可按目标学系核对导师与联系要求。",
         {"label": "社科院下属学系与联合博士", "text": "涵盖地理、政治与公共行政、心理、社会工作及社会行政、社会学等学系，另设与马普人口研究所联合博士路径。",
          "action": "按目标学系专页核对额外写作样本或研究计划要求。", "sourceIds": ["hku-socsc-rpg-2027-20261130"]},
         "学院页未另列 2027/28 专属截止与收费，采用港大研究院校级轮次及费用口径；补录视主轮后学额。"),
        ("hku-education-rpg-2027", "教育学院研究学位", "hku-education-rpg-2027-20261130",
         "香港大学教育学院全日制与兼读 MPhil 及 3/4 年制 PhD，涵盖语言读写、人类沟通与学习发展、数理科技及教育政策四大学部。",
         "unknown", "学院页未注明强制提前联系导师，请结合四大学部师资与申请文件指引核对。",
         {"label": "学制分流说明", "text": "无研究型硕士者按 MPhil 或 4 年制 PhD 考虑；具研究型硕士者按 3 年制 PhD 考虑，均提供全日制与兼读模式。",
          "action": "对照既有学历选择 MPhil / 3 年或 4 年 PhD 路径。", "sourceIds": ["hku-education-rpg-2027-20261130"]},
         "采用港大研究院 2027/28 校级申请轮次与费用口径；补录视主轮后学额。"),
        ("hku-architecture-rpg-2027", "建筑学院研究学位", "hku-architecture-rpg-2027-20261130",
         "香港大学建筑学院 MPhil 与 PhD，涵盖建筑系、房地产及建设系、城市规划及设计系、园境建筑学部及 Design+。",
         "unknown", "学院下设多个学系与实验室，申请前联系导师与作品集/计划细则请按目标学系专页核对。",
         {"label": "学院下属系所范围", "text": "涵盖建筑、房地产及建设、城市规划及设计、园境建筑及 Design+ 的 MPhil/PhD 研究路线。",
          "action": "进入对应学系 MPhil/PhD 专页核对研究方向与申请材料。", "sourceIds": ["hku-architecture-rpg-2027-20261130"]},
         "采用港大研究院 2027/28 校级申请轮次与费用口径；补录视主轮后学额。"),
        ("hku-dentistry-rpg-2027", "牙医学院研究学位", "hku-dentistry-rpg-2027-20261130",
         "香港大学牙医学院 MPhil 与 PhD，向各学科毕业生开放，涵盖五大跨学科研究主题，另设伦敦国王学院/深圳湾实验室联合博士。",
         "recommended", "学院页明确强烈鼓励申请者直接联系意向导师讨论课题与申请机会。",
         {"label": "跨学科背景与 2027/28 课题组奖学金", "text": "向任意学科毕业生开放；页面注明获 2026 年 GRF/ECS 资助的导师面向 2027/28 学年提供奖学金机会（须核对对应课题组背景偏好）。",
          "action": "先浏览五大研究主题并直接电邮意向导师沟通课题。", "sourceIds": ["hku-dentistry-rpg-2027-20261130"]},
         "采用港大研究院 2027/28 校级申请轮次与费用口径；联合博士另按合作项目核对。"),
        ("hku-arts-rpg-2027", "文学院研究学位", "hku-arts-rpg-2027-20261130",
         "香港大学文学院（HKUArts）MPhil 与 PhD，覆盖中文学院、英文学院、人文学院及现代语言与文化学院多学科方向。",
         "unknown", "文学院下设四大学院多学科方向，联系导师与各系写作样本要求请按具体学科页面核对。",
         {"label": "学科范围与奖学金自动参评", "text": "涵盖中文、翻译、英文与应用语言学、历史、哲学、语言学、音乐、比较文学及区域研究等；全日制 PhD 申请者自动参评 HKU-PS。",
          "action": "在目标学院/学科页面确认研究方向与写作样本要求。", "sourceIds": ["hku-arts-rpg-2027-20261130"]},
         "文学院页面所列日期仍为 2026/27 示例，本卡 2027/28 轮次与费用严格采用港大研究院校级官方口径。"),
    ):
        hf_prog = program(
            pid, "hku", title, ["MPhil", "PhD"], scope_text,
            contact_status, contact_text, [sid],
            "经港大研究院（Graduate School）统一网申并按研究院与学院流程审核。", [sid, *chem_period],
            hku_central_deadlines,
            [sid, *chem_period, fees_source, *language, mphil_source, phd3_source, phd4_source],
            note_text,
        )
        hf_prog["entryUrl"] = r11[sid]["url"]
        hf_prog["requirements"] = [*hku_science_base_reqs, extra_req]
        hf_prog["finances"] = [{**item, "id": item["id"].replace("hku-dase-", f"{pid}-")} for item in hku_common_finances]
        catalog["programs"].append(hf_prog)

    # CUHK Law (separate MPhil & PhD with higher English bar IELTS 7.5 / TOEFL 100) + CUHK GPA, Social Welfare, Linguistics
    for pid, title, degs, sid, scope_text, contact_text, sel_text, custom_eng, extra_reqs, note_text in (
        ("cuhk-law-mphil-2027", "法律研究型硕士", ["MPhil"], "cuhk-law-mphil-2027-20261130",
         "香港中文大学法律学院 2027/28 法律研究型硕士（MPhil in Laws）。英语门槛显著高于校级一般标准（IELTS 7.5 / TOEFL 100）。",
         "项目页未注明强制提前联系导师，可结合法律学院官网核对研究领域与师资。",
         "须提交不超过 3,000 词研究计划、不超过 1,500 词个人陈述及简明简历。",
         "法学院专属高标准：须持英语授课/香港或英语国家学位，或 2 年内有效 IELTS ≥ 7.5，或 TOEFL iBT（含居家版）≥ 100/120 或 5/6。",
         [{"label": "法学 MPhil 学历与材料", "degrees": ["MPhil"],
           "text": "须具一等或二级甲等荣誉 LLB、累计 GPA ≥ 3.0 的 JD/LLM，或同等学历（含非法学）；须交 ≤ 3,000 词研究计划（含文献综述与方法）、≤ 1,500 词个人陈述及简历。",
           "action": "核对 IELTS 7.5 / TOEFL 100 并撰写 ≤ 3,000 词法学研究计划。", "sourceIds": ["cuhk-law-mphil-2027-20261130"]}],
         "仅列 MPhil 学位；普通轮次仅注明日期，英语要求高于港中文校级一般标准。"),
        ("cuhk-law-phd-2027", "法律博士", ["PhD"], "cuhk-law-phd-2027-20261130",
         "香港中文大学法律学院 2027/28 法律博士（PhD in Laws）。英语门槛显著高于校级一般标准（IELTS 7.5 / TOEFL 100）。",
         "项目页未注明强制提前联系导师，可结合法律学院官网核对研究领域与师资。",
         "须提交不超过 5,000 词研究计划、不超过 1,500 词个人陈述及简明简历。",
         "法学院专属高标准：须持英语授课/香港或英语国家学位，或 2 年内有效 IELTS ≥ 7.5，或 TOEFL iBT（含居家版）≥ 100/120 或 5/6。",
         [{"label": "法学 PhD 学历与材料", "degrees": ["PhD"],
           "text": "须具累计 GPA ≥ 3.0 的 JD/LLM 或同等学历（含非法学）；须交 ≤ 5,000 词研究计划（含文献综述、方法与预期贡献）、≤ 1,500 词个人陈述及简历。",
           "action": "核对 IELTS 7.5 / TOEFL 100 并撰写 ≤ 5,000 词博士研究计划。", "sourceIds": ["cuhk-law-phd-2027-20261130"]}],
         "仅列 PhD 学位；普通轮次仅注明日期，HKPFS 时间仅适用于博士奖学金，英语要求高于校级一般标准。"),
        ("cuhk-gpa-rpg-2027", "政治与行政学研究学位", ["MPhil", "PhD"], "cuhk-gpa-gs-2027-20261130",
         "香港中文大学社会科学院政治与行政学系。涵盖大中华研究、比较政治、公共行政、国际关系与政治理论。2027/28 研究学位。",
         "项目页要求在 2–3 页目的陈述中明确列出意向导师（identify potential supervisors）。",
         "所有申请者须提交 2–3 页目的陈述与研究计划；PhD 另须提交写作样本（硕士论文或研究论文）。",
         None,
         [{"label": "目的陈述与研究计划",
           "text": "MPhil 与 PhD 均须提交 2–3 页目的陈述（阐明研究兴趣并注明意向导师）及含研究问题与设计的研究计划。",
           "action": "在 2–3 页目的陈述中明确写出意向导师并附上研究计划。", "sourceIds": ["cuhk-gpa-gs-2027-20261130"]},
          {"label": "PhD 写作样本", "degrees": ["PhD"],
           "text": "PhD 申请者须另行提交硕士论文或研究论文作为写作样本，以证明研究与写作能力。",
           "action": "整理硕士论文或代表性研究论文随网申上传。", "sourceIds": ["cuhk-gpa-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-swk-rpg-2027", "社会福利研究学位", ["MPhil", "PhD"], "cuhk-swk-gs-2027-20261130",
         "香港中文大学社会科学院社会工作学系。涵盖儿童青少年、长者服务、心理健康、社会政策与保障、中国社会福利及博士 CSS 专修。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，拟申博士 CSS 专修须在入学前提出。",
         "通常须社工或相关学位，须在线提交英文个人陈述与研究计划。",
         None,
         [{"label": "学科背景与申请材料",
           "text": "通常须具社会工作或相关领域学位，并在网申系统提交英文个人陈述及研究计划。",
           "action": "准备英文个人陈述与研究计划后上传网申。", "sourceIds": ["cuhk-swk-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-linguistics-rpg-2027", "语言学研究学位", ["MPhil", "PhD"], "cuhk-ling-gs-2027-20261130",
         "香港中文大学文学院语言学及现代语言系。涵盖理论语言学、汉语语言学、语言习得、手语语言学与语言认知神经科学。2027/28 研究学位。",
         "项目页未注明强制提前联系导师，入围者须参加面试及笔试。",
         "分学位提交限页英文研究计划与两份写作样本；入围申请者须参加面试与笔试。",
         None,
         [{"label": "MPhil 限 5 页计划与 2 份写作样本", "degrees": ["MPhil"],
           "text": "须交申请目的陈述、不超过 5 页单倍行距英文研究计划，以及 2 份写作样本（如课程论文或项目报告）。",
           "action": "控制英文研究计划在 5 页内并备齐 2 份写作样本。", "sourceIds": ["cuhk-ling-gs-2027-20261130"]},
          {"label": "PhD 限 10 页计划与 2 份写作样本", "degrees": ["PhD"],
           "text": "须交申请目的陈述、不超过 10 页单倍行距英文研究计划，以及 2 份写作样本（如硕士论文与代表性研究论文）；入围须面试与笔试。",
           "action": "控制英文研究计划在 10 页内，备齐两份写作样本并准备笔面试。", "sourceIds": ["cuhk-ling-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
    ):
        c11_dls = [
            deadline("常规主轮截止", "2026-12-01", [sid]),
            deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
        ]
        if "PhD" in degs:
            c11_dls.extend([
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ])
        c11_prog = program(
            pid, "cuhk", title, degs, scope_text,
            "unknown", contact_text, [sid], sel_text, [sid, "cuhk-gs-requirements"],
            c11_dls, [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"], note_text,
        )
        c11_prog["entryUrl"] = r11[sid]["url"]
        c11_reqs = []
        if not custom_eng:
            if "MPhil" in degs:
                c11_reqs.append({"label": "MPhil 学历", "degrees": ["MPhil"],
                                 "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
                                 "action": "核对硕士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
            if "PhD" in degs:
                c11_reqs.append({"label": "PhD 学历", "degrees": ["PhD"],
                                 "text": "按研究院博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
                                 "action": "核对博士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
        c11_reqs.extend(extra_reqs)
        c11_reqs.append({
            "label": "法学院英语与推荐材料" if custom_eng else "英语及申请材料",
            "text": (custom_eng + (" 另按研究院准备学历成绩文件与两份推荐。" if degs == ["MPhil"] else " 另按研究院准备学历成绩文件与三份推荐。")
                     if custom_eng else
                     "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。"),
            "action": "打开项目与研究院当期材料和英语要求，按学位准备。",
            "sourceIds": [sid, "cuhk-gs-requirements", "cuhk-gs-documents"] if custom_eng else ["cuhk-gs-requirements", "cuhk-gs-documents"],
        })
        c11_prog["requirements"] = c11_reqs
        c11_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(c11_prog)

    relay12 = load("cuhk-socsci-arts-admissions-20261130.json")
    catalog["sources"].extend(relay12["sources"])
    r12 = {src["id"]: src for src in relay12["sources"]}
    for pid, title, degs, sid, scope_text, contact_text, sel_text, custom_eng, extra_reqs, note_text in (
        ("cuhk-comm-mphil-2027", "传播学研究型硕士", ["MPhil"], "cuhk-comm-mphil-2027-20261130",
         "香港中文大学社会科学院新闻与传播学院 2027/28 两年制传播学 MPhil（须修至少 21 学分与论文）。英语门槛高于校级（TOEFL 92 / IELTS 7.0）。",
         "项目页未注明强制提前联系导师，建议结合新闻与传播学院师资研究方向准备申请。",
         "不限专业背景（优先具社科基础与明确传播研究兴趣），须提交研究计划、三份学术推荐信及良好本科成绩记录。",
         "新闻与传播学院高标准：所有申请者须达 TOEFL ≥ 92/120 或 5/6（iBT/居家版），或 IELTS Academic ≥ 7.0（考点/在线版）。",
         [{"label": "传播学 MPhil 材料与三份推荐", "degrees": ["MPhil"],
           "text": "须提交研究计划、三份学术推荐信（高于研究院 MPhil 默认两份）及良好本科成绩记录。",
           "action": "提前联系三位学术推荐人并备妥研究计划及 TOEFL 92 / IELTS 7.0 成绩。", "sourceIds": ["cuhk-comm-mphil-2027-20261130"]}],
         "仅列 MPhil 学位；普通轮次仅注明日期，英语要求与推荐信份数均高于港中文校级一般标准。"),
        ("cuhk-comm-phd-2027", "传播学博士", ["PhD"], "cuhk-comm-phd-2027-20261130",
         "香港中文大学社会科学院新闻与传播学院 2027/28 传播学 PhD（含计算社会科学 CSS 专修）。英语门槛高于校级（TOEFL 92 / IELTS 7.0）。",
         "项目页未注明强制提前联系导师；拟报计算社会科学（CSS）专修者须在入学前申请。",
         "须具传播/媒介或相关人文社科硕士学位，提交研究计划、硕士论文（如有）或期刊/会议发表、三份学术推荐信及本硕成绩单。",
         "新闻与传播学院高标准：所有申请者须达 TOEFL ≥ 92/120 或 5/6（iBT/居家版），或 IELTS Academic ≥ 7.0（考点/在线版）。",
         [{"label": "传播学 PhD 学历、论文与发表材料", "degrees": ["PhD"],
           "text": "须具传播/媒介或相关人文社科硕士学位；须提交研究计划、硕士论文（如有）及/或学术会议期刊发表代表作、三份学术推荐信及本硕成绩单。",
           "action": "整理硕士论文或代表作与研究计划，按 TOEFL 92 / IELTS 7.0 核对语言成绩。", "sourceIds": ["cuhk-comm-phd-2027-20261130"]}],
         "仅列 PhD 学位；普通轮次仅注明日期，HKPFS 时间仅适用于博士奖学金，英语要求高于港中文校级一般标准。"),
        ("cuhk-gdrs-rpg-2027", "性别研究学位", ["MPhil", "PhD"], "cuhk-gdrs-gs-2027-20261130",
         "香港中文大学跨学院性别研究 2027/28 MPhil–PhD。由性别研究与申请者拟属学系（如人类学、传播、文化、历史、心理、社会学等）联合评审。",
         "通常由挂靠学系教授级教师指导，申请表须注明拟属学科方向。",
         "须具一定性别研究基础与拟属学科背景，研究计划须用对应学科方法探讨性别议题，由两单位联合审核。",
         None,
         [{"label": "跨学院挂靠学科与研究计划",
           "text": "申请表必须注明拟考虑的学科方向；研究计划须说明研究主题、目标与方法，并运用拟属学科的学术方法探讨性别议题。",
           "action": "在网申中选定拟挂靠学系并按该学科范式撰写研究计划。", "sourceIds": ["cuhk-gdrs-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-iop-phd-2027", "工业与组织心理学博士（兼读制）", ["PhD"], "cuhk-iop-gs-2027-20261130",
         "香港中文大学社会科学院心理学系工业与组织心理学 2027/28 PhD（正文仅列兼读制，至少 42 学分课程、资格考与论文口试）。",
         "项目页未注明强制提前联系导师；含保密推荐信在内的全部材料须于截止日或之前送达学部。",
         "须具心理学学士或同等学历、GPA ≥ 3.5（或二级甲等荣誉）、独立指导研究论文及 8 门先修课，并交英文计划与职业陈述。",
         None,
         [{"label": "心理学学历、GPA 3.5 与 8 门先修课", "degrees": ["PhD"],
           "text": "须具心理学学士或同等学历、总 GPA ≥ 3.5 或二级甲等荣誉以上、完成独立指导研究论文，并修毕 PSYC5510/6520/6530/6540/6550/6560/6570/6580 等 8 门先修课或同等课程。",
           "action": "逐项核对 8 门先修课程等效证明及研究论文记录。", "sourceIds": ["cuhk-iop-gs-2027-20261130"]},
          {"label": "2,500 词计划、750 词陈述与推荐信截止", "degrees": ["PhD"],
           "text": "须交不少于 2,500 词英文研究计划及 750 词英文职业志向与研究兴趣陈述；含保密推荐信在内的全部支持材料须于截止日或之前送达学部。",
           "action": "备妥 2,500 词计划与 750 词陈述并提醒推荐人在截止日前送达。", "sourceIds": ["cuhk-iop-gs-2027-20261130"]}],
         "项目原名含 MPhil-PhD，但 2027/28 官方正文仅列兼读制 PhD Stream 与对应要求；普通轮次仅注明日期，HKPFS 仅适用于博士奖学金。"),
        ("cuhk-clinpsy-phd-2027", "临床心理学博士", ["PhD"], "cuhk-clinpsy-gs-2027-20261130",
         "香港中文大学社会科学院心理学系 2027/28 临床心理学 PhD（全日制及兼读制），面向硕士级临床心理学家。",
         "项目页未注明强制提前联系导师，须满足临床心理学专业执业/会员资格及粤语中文授课要求。",
         "须具临床心理学硕士、香港心理学会临床心理学组会员资格、粤语口语与中文书面能力，并交 2,500 词以上英文论文计划。",
         None,
         [{"label": "临床心理学硕士、会员资格与粤语要求", "degrees": ["PhD"],
           "text": "须具临床心理学硕士学位及香港心理学会临床心理学组会员资格，并掌握粤语口语与中文书面语（课程以粤语及英语授课）。",
           "action": "核对临床心理学硕士资格、学会会员资格及粤语授课要求。", "sourceIds": ["cuhk-clinpsy-gs-2027-20261130"]},
          {"label": "2,500 词以上英文论文计划", "degrees": ["PhD"],
           "text": "所有申请者须提交不少于 2,500 词的英文论文计划（thesis proposal）。",
           "action": "撰写不少于 2,500 词英文论文计划随网申上传。", "sourceIds": ["cuhk-clinpsy-gs-2027-20261130"]}],
         "仅列 PhD 学位；普通轮次仅注明日期，HKPFS 时间仅适用于博士奖学金。"),
        ("cuhk-culs-rpg-2027", "文化研究学位", ["MPhil", "PhD"], "cuhk-culs-gs-2027-20261130",
         "香港中文大学文学院文化研究 2027/28 MPhil–PhD。涵盖当代文化、创意产业、文化政治、数字人文新媒体、电影、性别、STS 与视觉文化。",
         "项目页未注明强制提前联系导师，入围申请者须参加面试。",
         "须具相关领域良好荣誉学位，按学位提交研究计划与写作样本；入围者须面试。",
         None,
         [{"label": "MPhil 研究计划与写作样本", "degrees": ["MPhil"],
           "text": "须提交研究计划及写作样本（优先研究论文，本科课程论文亦可接受）；入围须面试。",
           "action": "备妥研究计划与代表性论文并留意面试通知。", "sourceIds": ["cuhk-culs-gs-2027-20261130"]},
          {"label": "PhD 研究计划与写作样本", "degrees": ["PhD"],
           "text": "须提交研究计划及写作样本（如硕士论文或代表性研究论文）；入围须面试。",
           "action": "备妥博士研究计划与硕士论文/代表作并准备面试。", "sourceIds": ["cuhk-culs-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-rels-rpg-2027", "宗教研究学位", ["MPhil", "PhD"], "cuhk-rels-gs-2027-20261130",
         "香港中文大学文学院宗教研究 2027/28 MPhil–PhD。涵盖中国宗教、佛学、道教、圣经、基督教、伊斯兰及宗教教育与社会。",
         "项目页未注明强制提前联系导师，建议结合宗教学系师资方向准备研究计划。",
         "须具宗教或神学主修学士（相关领域个案考虑），MPhil 交附参考文献计划，PhD 另交中英文学术论文。",
         None,
         [{"label": "MPhil 附参考文献研究计划", "degrees": ["MPhil"],
           "text": "须具宗教或神学主修学士（相关专业个案考虑），并提交附充分参考文献的研究计划。",
           "action": "撰写带完整参考文献书目的研究计划。", "sourceIds": ["cuhk-rels-gs-2027-20261130"]},
          {"label": "PhD 计划与中/英文学术论文", "degrees": ["PhD"],
           "text": "须提交附充分参考文献的研究计划，以及一篇英文或中文学术论文。",
           "action": "备妥附参考文献研究计划及一篇中/英文学术论文。", "sourceIds": ["cuhk-rels-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-chart-rpg-2027", "中国艺术研究学位", ["MPhil", "PhD"], "cuhk-chart-gs-2027-20261130",
         "香港中文大学文学院艺术系中国艺术 2027/28 MPhil–PhD（博士分艺术史专修与艺术创作专修）。",
         "项目页未注明强制提前联系导师，请按艺术史或艺术创作专修核对材料清单。",
         "MPhil 交 1,000 词以上学习计划；PhD 交约 3,000 词计划与 5,000 词以上写作样本/硕士论文，创作专修另交作品集 PDF。",
         None,
         [{"label": "MPhil 学习计划（≥1,000 词）", "degrees": ["MPhil"],
           "text": "MPhil 申请者须提交不少于 1,000 词的学习计划（study plan）。",
           "action": "撰写不少于 1,000 词学习计划随网申提交。", "sourceIds": ["cuhk-chart-gs-2027-20261130"]},
          {"label": "PhD 计划、5,000 词样本及创作作品集（≤5MB）", "degrees": ["PhD"],
           "text": "艺术史与艺术创作两专修均须交约 3,000 词博士研究计划及 ≥5,000 词写作样本（或硕士论文）；艺术创作专修另须交 ≤5 个艺术项目记录或 15–20 张原创作品集（单个 PDF ≤5 MB）。",
           "action": "按所选专修准备计划、论文样本及不超过 5 MB 的单文件作品集 PDF。", "sourceIds": ["cuhk-chart-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
        ("cuhk-jpn-rpg-2027", "日本研究学位", ["MPhil", "PhD"], "cuhk-jpn-gs-2027-20261130",
         "香港中文大学文学院日本研究 2027/28 MPhil–PhD，聚焦中日关系的历史与社会文化研究，主要面向以攻读博士为目标者。",
         "项目页未注明强制提前联系导师，申请者或须参加面试；日语要求由委员会按研究方向审定。",
         "须提交 5 页英文研究计划（含选题、摘要、前人研究、方法与参考文献），鼓励附 1–2 份英/中/日文写作样本。",
         None,
         [{"label": "5 页英文研究计划与日语/写作样本",
           "text": "须交 5 页英文研究计划（含选题、摘要、前人研究、方法与参考文献），或须面试；日语能力由委员会依方向与计划审定；鼓励提交 1–2 份英/中/日文学术写作样本。",
           "action": "撰写 5 页英文研究计划并整理 1–2 份英/中/日文写作样本。", "sourceIds": ["cuhk-jpn-gs-2027-20261130"]}],
         "普通轮次仅注明日期。博士奖学金的两个具体时间只适用于对应奖学金申请。"),
    ):
        c12_dls = [
            deadline("常规主轮截止", "2026-12-01", [sid]),
            deadline("清理轮截止，须仍有学额", "2027-03-31", [sid]),
        ]
        if "PhD" in degs:
            c12_dls.extend([
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向港中文提交完整申请", "2026-12-01", [sid], clock="23:59", degree="PhD", route="HKPFS"),
            ])
        c12_prog = program(
            pid, "cuhk", title, degs, scope_text,
            "unknown", contact_text, [sid], sel_text, [sid, "cuhk-gs-requirements"],
            c12_dls, [sid, "cuhk-gs-requirements", "cuhk-gs-documents", "cuhk-gs-fees"], note_text,
        )
        c12_prog["entryUrl"] = r12[sid]["url"]
        c12_reqs = []
        if "MPhil" in degs:
            c12_reqs.append({"label": "MPhil 学历", "degrees": ["MPhil"],
                             "text": "按研究院硕士要求核认可学士、二等荣誉或 B 平均成绩等适用条件及同等资格。",
                             "action": "核对硕士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
        if "PhD" in degs and pid not in ("cuhk-comm-phd-2027", "cuhk-iop-phd-2027", "cuhk-clinpsy-phd-2027"):
            c12_reqs.append({"label": "PhD 学历", "degrees": ["PhD"],
                             "text": "按研究院博士路线核认可硕士、符合条件的荣誉学士或同等专业资格。",
                             "action": "核对博士路线的学历资格。", "sourceIds": ["cuhk-gs-requirements", sid]})
        c12_reqs.extend(extra_reqs)
        c12_reqs.append({
            "label": "学院英语与推荐材料" if custom_eng else "英语及申请材料",
            "text": (custom_eng + " 另按研究院准备学历成绩文件与三份学术推荐。"
                     if custom_eng else
                     "研究院列英语授课学历等途径，另有 IELTS Academic 6.5、TOEFL 79/120 或 4.5/6。准备学历和成绩文件；MPhil 两份推荐、PhD 三份。"),
            "action": "打开项目与研究院当期材料和英语要求，按学位准备。",
            "sourceIds": [sid, "cuhk-gs-requirements", "cuhk-gs-documents"] if custom_eng else ["cuhk-gs-requirements", "cuhk-gs-documents"],
        })
        c12_prog["requirements"] = c12_reqs
        c12_prog["finances"] = [
            {"id": f"{pid}-tuition", "kind": "tuition", "label": "2027/28 学费",
             "text": "项目页列 2027/28 学年学费港币 49,500，适用于所列修读模式。",
             "sourceIds": [sid],
             "rates": [{"value": 49500, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "academic_year", "condition": "2027/28 学年"}],
             "action": "确认学习模式和实际费用。"},
            {"id": f"{pid}-application", "kind": "application_fee", "label": "网申申请费",
             "text": "研究院费用页列每项目港币 500，金额行未注明学年。",
             "sourceIds": ["cuhk-gs-fees"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "cycle": None, "basis": "page_reference", "condition": "按网申系统确认"}],
             "action": "核对网申缴费金额。"},
        ]
        catalog["programs"].append(c12_prog)
    sds_affiliated = load("cuhksz-sds-affiliated-20261124.json")
    catalog["sources"].extend(sds_affiliated["sources"])
    catalog["directories"].append(sds_affiliated["directory"])
    catalog["faculty"].extend(sds_affiliated["faculty"])
    catalog["facultyAliases"] = sds_affiliated["aliases"]
    sds_faculty = {faculty["id"]: faculty for faculty in catalog["faculty"] if faculty["universityId"] == "cuhksz"}
    for update in sds_affiliated["existingUpdates"]:
        faculty = sds_faculty[update["id"]]
        faculty["sourceIds"] = list(dict.fromkeys(faculty["sourceIds"] + update["sourceIds"]))
        faculty["directorySourceIds"] = list(dict.fromkeys(faculty.get("directorySourceIds", []) + sds_affiliated["directory"]["sourceIds"]))
        faculty["identityNote"] = " ".join(filter(None, (faculty.get("identityNote"), update["identityNote"])))

    for sds_source in ("cuhksz-sds-observed-faculty-20261124.json", "cuhksz-sds-page3-20261124.json"):
        sds_observed = load(sds_source)
        catalog["sources"].extend(sds_observed["sources"])
        catalog["directories"].append(sds_observed["directory"])
        catalog["faculty"].extend(sds_observed["faculty"])
        for update in sds_observed["existingUpdates"]:
            faculty = sds_faculty[update["id"]]
            faculty["sourceIds"] = list(dict.fromkeys(faculty["sourceIds"] + update["sourceIds"]))
            faculty["directorySourceIds"] = list(dict.fromkeys(faculty.get("directorySourceIds", []) + sds_observed["directory"]["sourceIds"]))
            faculty["identityNote"] = " ".join(filter(None, (faculty.get("identityNote"), update["identityNote"])))

    sds = load("cuhksz-sds-admissions-20261124.json")
    catalog["sources"].extend(sds["sources"])
    for item in sds["programmes"]:
        pid = "cuhksz-sds-" + item["key"]
        admissions = [pid + "-application-2027"]
        tuition = [pid + "-fees-2027"]
        entry = program(pid + "-rpg-2027", "cuhksz", item["name"], ["MPhil", "PhD"],
            "港中文（深圳）数据科学学院，2027/28 学年入学，滚动审理。",
            "recommended", "建议提前联系意向导师。拟选联合导师时，在网申中一并注明。", admissions,
            "按项目清单提交 PDF 材料；学院可视情况安排面试。", admissions,
            [deadline("2027 入学滚动申请截止", "2027-05-31", admissions)],
            admissions + tuition, "学院按项目分别列硕博学历、材料和费用。")
        entry["entryUrl"] = item["application"]
        mphil_degree = "认可大学学士，通常须二等荣誉或以上，或荣誉学士课程平均 B 或以上；也可用等同荣誉学位的专业资格。"
        entry["requirements"] = [
            {"label": "MPhil 学历", "degrees": ["MPhil"], "text": mphil_degree,
             "action": "核对学士成绩或同等专业资格。", "sourceIds": admissions},
            {"label": "PhD 学历", "degrees": ["PhD"], "text": "认可大学硕士可申请。走学士或专业资格路线时：" + mphil_degree,
             "action": "按硕士或学士路径核对学历条件。", "sourceIds": admissions},
            {"label": "英语证明", "text": "TOEFL 79/120 或 4.5/6，接受机考或居家版。IELTS Academic 6.5，接受考点或在线版；两类成绩有效期两年。香港或英语国家认可的专业资格也可按原页核对。",
             "action": "核对成绩单的考试形式、分数及有效期。", "sourceIds": admissions},
            {"label": "申请材料", "text": "英文简历与个人陈述、学历证书及相应认证、盖章成绩单、英语证明、身份证或护照、两位推荐人。成绩单缺累计绩点时另附证明。" + item["ranking"],
             "action": "整理文件，并在提交后提醒两位推荐人留意系统邮件。", "sourceIds": admissions},
            {"label": "进入网申", "text": "在研究生申请系统选择本项目并上传 PDF。",
             "action": "打开研究生申请系统核对项目。", "url": "https://pgapply.cuhk.edu.cn/", "sourceIds": admissions},
        ]
        entry["finances"] = [
            {"id": pid + "-fee-2027", "kind": "application_fee", "label": "网申申请费",
             "text": "每次申请人民币 600 元，不予退还。", "action": "提交网申时核对付款方式。", "sourceIds": admissions,
             "rates": [{"value": 600, "currency": "CNY", "unit": "application", "basis": "intake", "cycle": CYCLE, "condition": "研究学位申请"}]},
            {"id": pid + "-tuition-2027", "kind": "tuition", "label": "2027/28 硕博学费",
             "text": "学费每年人民币 162,000 元。", "action": "按预计学制估算学费。", "sourceIds": tuition,
             "rates": [{"value": 162000, "currency": "CNY", "unit": "academic_year", "basis": "intake", "cycle": CYCLE, "condition": "MPhil 或 PhD"}]},
            {"id": pid + "-funding-2027", "kind": "studentship", "label": "2027/28 博士资助",
             "degrees": ["PhD"], "text": "资助依据学业和综合表现评定，续发须经年度审核，获资助期间须按安排担任助教。", "action": "核对奖助和助教义务。", "sourceIds": tuition, "rates": []},
        ]
        catalog["programs"].append(entry)

    reviewed_entries = load("unit-entry-reconciliation-20261124.json")["entries"]
    source_by_id = {source["id"]: source for source in catalog["sources"]}
    units_by_id = {unit["id"]: unit for school in catalog["academicCoverage"] for unit in school["units"]}
    for entry in reviewed_entries:
        source = source_by_id[entry["sourceId"]]
        unit = units_by_id[entry["parentId"]]
        child = next(row for row in unit["children"] if row["name"] == entry["name"] and row["url"] == entry["url"])
        assert child["entryBodyStatus"] == "not_read"
        original = urlsplit(source.get("originalUrl", source["url"]))
        expected = urlsplit(child["url"])
        assert original._replace(path=original.path.rstrip("/")) == expected._replace(path=expected.path.rstrip("/"))
        assert source["evidenceLevel"] == "official_scoped_body_read" and source.get("responseKind") != "access_challenge"
        assert source["checkedAt"] == entry["originalCheckedAt"]
        child.update(entryBodyStatus="body_read", checkedAt=source["checkedAt"],
                     retrievedUrl=source["retrievedUrl"], bodySha256=source["bodySha256"],
                     readMethod=source["readMethod"],
                     sourceIds=list(dict.fromkeys([*child.get("sourceIds", []), source["id"]])))
    source_by_id = {source["id"]: source for source in catalog["sources"]}
    active_programs = {project["id"]: project for project in catalog["programs"]}
    for programme_id, source_id in load("programme-entry-sources-20261201.json").items():
        project = active_programs[programme_id]
        assert not project.get("entryUrl"), f"Entry URL already supplied: {programme_id}"
        project["entryUrl"] = source_by_id[source_id]["url"]
        if source_id not in project["sourceIds"]:
            project["sourceIds"].append(source_id)

    cityu_stem = load("cityu-stem-energy-admissions-20261201.json")
    catalog["sources"].extend(cityu_stem["sources"])
    c_stem_src = {src["id"]: src for src in cityu_stem["sources"]}
    for pid, title, sid, extra_sids, contact_status, contact_text, sel_text, scope_text, note_text, extra_reqs, extra_fin, has_hkpfs_2027 in (
        ("cityu-mne-rpg-2027", "机械工程研究学位", "cityu-mne-rpg-20261201", [],
         "recommended",
         "学系页强烈建议提交完整网申前先直接联系对应研究方向老师讨论课题与资助支持。",
         "须具研究潜质，并须在网申经由意向导师支持后交学院及研究生院研究学位委员会按学业、名额与经费决定。",
         "香港城市大学工学院机械工程学系 MPhil（全日制 2 年/兼读制 4 年）与 PhD（全日制 4 年/兼读制 8 年）。",
         "学系页含 2026-08-12 修订；保留系页英语（含 CET-6 490 栏）与 2027/28 校级托福新分制并列核对。",
         [{"label": "MNE 培养学分与考核",
           "text": "MPhil 修 7 学分；PhD 修 14 学分加 SG8001 与 CITI 诚信培训，全日制 12 个月内交 Qualifying Report 并于 10–24 个月内通过资格考（最多两次）。",
           "action": "在“看院系目录”或“找相关老师”查看城大机械工程老师主页，先联系意向导师。", "sourceIds": ["cityu-mne-rpg-20261201"]},
          {"label": "MNE 英语栏说明（含 CET-6 490）",
           "text": "系页列非英语授课政府资助名额一般须 TOEFL 550 PBT / 213 CBT / 79 iBT、IELTS 6.5 或 CET-6 490（成绩须于申请期开始前两年内）。HKPFS 等以校级与学院最新细则为准。",
           "action": "同时核对校级 2026-01-21 起 TOEFL 4.5 新尺度及考试有效日期。", "sourceIds": ["cityu-mne-rpg-20261201"]}],
         [], False),
        ("cityu-mse-rpg-2027", "材料科学与工程研究学位", "cityu-mse-rpg-20261201", ["cityu-rpg-research-areas-20261201"],
         "unknown",
         "学系专页未说明强制前置联系导师，研究领域页列系内研究学位协调人 Prof. ZHANG Qichun（qiczhang@cityu.edu.hk）。",
         "按研究生院统一网申与院系评估，名额与资助依学业与经费情况审定；分政府资助（UGC）与自费路径。",
         "香港城市大学工学院材料科学与工程学系 MPhil（全日制 2 年/兼读制 3 年）与 PhD（全日制 4 年/兼读制 6 年），涵计算/功能/结构材料与表征四方向。",
         "系网未单列推荐信份数与独立截止日期，日常流程与日期参照研究生院 2027/28 统一入口。",
         [{"label": "MSE 研究集群与资助身份区分",
           "text": "涵计算材料（DFT/MD）、功能材料、结构材料及先进表征四集群；网申须选择政府资助或自费意向，自费生不可申政府基金研究生津贴或会议补助。",
           "action": "按目标集群浏览 MSE 教师页面，并确认政府资助或自费申报类别。", "sourceIds": ["cityu-mse-rpg-20261201", "cityu-rpg-research-areas-20261201"]}],
         [], False),
        ("cityu-ace-rpg-2027", "建筑学及土木工程研究学位", "cityu-ace-rpg-20261201", ["cityu-rpg-research-areas-20261201"],
         "unknown",
         "系页未单列前置联系导师规定，研究领域页列系内研究学位协调人 Prof. HUANG Gongsheng（gonhuang@cityu.edu.hk）。",
         "经周亦卿研究生院统一系统申请并由学系及学院评审；详情可电邮 acedept@cityu.edu.hk。",
         "香港城市大学工学院建筑学及土木工程学系 MPhil 与 PhD，涵土木工程、建筑工程、建筑学与测量及城市规划四方向。",
         "学系研究学位专页指向周亦卿研究生院统一入口，材料、英语与截止日期均按校级及系内确认。",
         [{"label": "ACE 研究集群方向",
           "text": "涵盖土木工程（结构/岩土/交通/智能建造）、建筑工程（低碳建筑/消防）、建筑设计与历史、测量与城市气候等集群。",
           "action": "联系 acedept@cityu.edu.hk 或研究学位协调人确认细分方向与导师空缺。", "sourceIds": ["cityu-ace-rpg-20261201", "cityu-rpg-research-areas-20261201"]}],
         [], False),
        ("cityu-sye-rpg-2027", "系统工程研究学位", "cityu-sye-rpg-20261201", [],
         "recommended",
         "学系页 Contact Us 明确鼓励申请前联系意向导师但非强制（How to Apply 段同时建议联系并征得同意）；协调人 Prof. Min XIE。",
         "评审综合考虑学术成绩、研究能力与潜质、文化多元性、沟通及领导力；须交 2 份学术推荐报告与研究计划。",
         "香港城市大学工学院系统工程学系 MPhil（7 学分）与 PhD（16 学分），涵智能制造、半导体制造、运筹、可靠性、供应链与人因工程。",
         "2026-10-30 更新；注意 PhD 须修 16 学分（高于常见 14 学分），明确拒收在线/居家语言考及 HKPFS 拒认 CET。",
         [{"label": "SYE 必交材料与内地学历认证",
           "text": "须交 2 份学术推荐报告、中英文官方成绩单与毕业学位证（内地学历须备学信网在线学籍/OVRD/OVRT/备案表或留服认证）、CV、个人陈述、研究计划、英语证明及绩点说明。",
           "action": "按 SYE 表格准备全套 PDF 与学信网/CSSD 中英文验证报告。", "sourceIds": ["cityu-sye-rpg-20261201"]},
          {"label": "SYE 英语限制与 PhD 16 学分",
           "text": "TOEFL iBT 79（2026-01-21 前）/ 4.5（自该日起）或 IELTS 6.5；明确不认 TOEFL Home Edition/MyBest、IELTS Indicator/OSR/Online；HKPFS 不认 CET；PhD 须修 16 学分。",
           "action": "确认持有线下正式托福或雅思成绩，并留意 PhD 16 学分课程要求。", "sourceIds": ["cityu-sye-rpg-20261201"]}],
         [{"id": "cityu-sye-tuition-table-ref", "kind": "tuition", "label": "SYE 学费表参考",
           "text": "系页列全日制 UGC 学费 HK$46,992/年，非本地自费直接申请全日制 HK$190,000/年、兼读制 HK$95,000/年（注明适用 2026/27 及后续自费新生口径）。",
           "sourceIds": ["cityu-sye-rpg-20261201"],
           "rates": [{"value": 46992, "currency": "HKD", "unit": "year", "cycle": None, "basis": "page_reference", "condition": "UGC 资助全日制；每年 9 月可能调整"},
                     {"value": 190000, "currency": "HKD", "unit": "year", "cycle": None, "basis": "page_reference", "condition": "非本地自费直接申请全日制"}],
           "action": "结合城大研究生院当年公布费率确认具体入学学费。"}],
         False),
        ("cityu-phy-rpg-2027", "物理学研究学位", "cityu-phy-rpg-20261201", [],
         "recommended",
         "学系页明确建议申请前先联系意向导师并取得其同意（研究学位协调人 Prof. LI Haixing）。",
         "综合审核科研经历与学历背景；2023/24 起入学之 PhD 毕业前须有至少 1 篇发表/录用/在审论文证明。",
         "香港城市大学理学院物理学系 PhD（4 年 FT/6 年 PT）与 MPhil（2 年 FT/3 年 PT），覆盖量子材料、AMO、计算物理、软物质与天体物理。",
         "系页列 2025/26 学年津贴作参考；英语列 TOEFL 79/4.5、IELTS 6.5 或 CET-6 490，仍受学院及 HKPFS 具体规定约束。",
         [{"label": "PHY PhD 毕业发表与 14 学分",
           "text": "2019/20 起 PhD 须修 14 学分（含 9 核心 + 5 研究方法与伦理）加 SG8001 与 CITI、10–24 个月内通过 QE；2023/24 起入学之 PhD 毕业须有 ≥1 篇发表/录用/在审论文。",
           "action": "核对理学院英语细节与毕业发表门槛。", "sourceIds": ["cityu-phy-rpg-20261201"]},
          {"label": "PHY 英语选项（含 CET-6 490）",
           "text": "非英语授课背景列 TOEFL 79（2026-01-21 前）/ 4.5（自该日起）、IELTS 6.5 或 CET-6 490；须同时满足大学及理学院要求。",
           "action": "以理学院及 HKPFS 规则核对 CET-6 适用范围。", "sourceIds": ["cityu-phy-rpg-20261201"]}],
         [{"id": "cityu-phy-studentship-2025-26-ref", "kind": "studentship", "label": "PHY 津贴参考（2025/26）",
           "degrees": ["PhD"],
           "text": "系页列 2025/26 政府资助全职研究生月津贴 Basic Rate HK$19,100、Advance Rate（通过 QE 后）HK$19,600（研究生院页 2026/27 口径相同；每年 9 月调整）。",
           "sourceIds": ["cityu-phy-rpg-20261201"],
           "rates": [{"value": 19100, "currency": "HKD", "unit": "month", "cycle": "2025/26", "basis": "academic_year", "condition": "2025/26 学年基础月津贴"},
                     {"value": 19600, "currency": "HKD", "unit": "month", "cycle": "2025/26", "basis": "academic_year", "condition": "2025/26 学年通过资格考后月津贴"}],
           "action": "结合当年入学资助标准与每周最多 10 小时教研支持职责确认。"}],
         False),
        ("cityu-chem-rpg-2027", "化学研究学位", "cityu-chem-rpg-20261201", ["cityu-rpg-research-areas-20261201"],
         "unknown",
         "专页附化学系师资名录供选择意向导师，但未明写是否强制提前取得导师同意；协调人 Prof. Guangyu ZHU。",
         "按城大 MPhil/PhD 门槛及课程/资格考考核；2023/24 起入学之 CHEM PhD 毕业须至少 1 篇第一作者或共同第一作者论文证明。",
         "香港城市大学理学院化学系 MPhil（全日制 2 年/兼读制 4 年）与 PhD（全日制 4 年/兼读制 8 年），涵合成、材料、生物、计算与环境化学。",
         "专页重点列培养要求与一作发表门槛；英语分数、申请费及主轮日期参照城大研究生院统一页。",
         [{"label": "CHEM 学分与 PhD 一作发表门槛",
           "text": "MPhil 修 7 学分；PhD 修 14 学分（含 9 核心 + 2 方法伦理）加 SG8001、CITI 与书面 QE；2023/24 起入学之 PhD 毕业须 ≥1 篇第一或共同第一作者论文。",
           "action": "在化学系教师页确认导师方向并核对毕业一作论文规定。", "sourceIds": ["cityu-chem-rpg-20261201"]}],
         [], False),
        ("cityu-ma-rpg-2027", "数学研究学位", "cityu-ma-rpg-20261201", ["cityu-ma-phd-leaflet-2027-20261201"],
         "unknown",
         "系页及 2027 简章未写明强制前置联系导师，简章列研究学位协调人 Prof. Shun ZHANG 及各方向 30 位教员研究专长（marpgs@cityu.edu.hk）。",
         "须完成规定学分且累计 GPA ≥ 3.0；获城大提名且获录取之 HKPFS 申请者即使未中奖学金仍可获常规津贴录取。",
         "香港城市大学理学院数学系 MPhil（2 年 FT/3 年 PT）与 PhD（4 年 FT/6 年 PT），2027 应用数学博士简章涵分析、计算数学、建模与概率统计。",
         "兼含网页总览与 2026-10 版《2027 Entry》博士简章；简章仅写 2027/28 HKPFS 截止与英语，常规轮仍用校级日期。",
         [{"label": "MA 2027 方向、3.0 GPA 与英语",
           "text": "2027 简章覆盖应用分析、计算数学、数学建模与概率统计，毕业累计 GPA 须 ≥3.0；英语列 TOEFL iBT 79（读听写三项之和）、IELTS 6.5 或 CET-6 490（请同步核对新分制 4.5）。",
           "action": "查看 2027 简章中对应导师专长并核对个人英语考试有效分制。", "sourceIds": ["cityu-ma-rpg-20261201", "cityu-ma-phd-leaflet-2027-20261201"]}],
         [{"id": "cityu-ma-hkpfs-2027", "kind": "studentship", "label": "2027/28 HKPFS 资助（数学简章）",
           "degrees": ["PhD"],
           "text": "2027 入学简章列 HKPFS 月津贴 HK$28,700（最多 3 年 + 第四年城大同级月津贴）、年度会议差旅 HK$14,400 及周亦卿入学奖学金 HK$111,300（首年学费与住宿）。",
           "sourceIds": ["cityu-ma-phd-leaflet-2027-20261201"],
           "rates": [{"value": 28700, "currency": "HKD", "unit": "month", "cycle": CYCLE, "basis": "intake", "condition": "2027/28 HKPFS 得奖者月津贴（含第 4 年校方同级续拨）"},
                     {"value": 14400, "currency": "HKD", "unit": "year", "cycle": CYCLE, "basis": "intake", "condition": "2027/28 HKPFS 年度会议及科研差旅补助"}],
           "action": "核对 HKPFS 截止及常规津贴保底录取条款。"}],
         True),
        ("cityu-see-rpg-2027", "能源及环境研究学位", "cityu-see-rpg-20261201", [],
         "required",
         "学院页明文要求申请前联系 SEE 对应方向教师讨论课题，且必须在网申表填写拟任导师姓名。",
         "须随网申提交一页研究计划（one-page research proposal）并填报拟任导师；博士须于 10–24 个月内通过书面 QE（最多两次）。",
         "香港城市大学能源及环境学院 MPhil（7 学分）与 PhD（14 学分），涵能源、环境、可持续发展与气候科学方向；列明 2027-28 HKPFS。",
         "宣传折页与官网招生页对研究计划页数表述不同，本目录采官网招生正文页“一页研究计划”要求。",
         [{"label": "SEE 一页计划、英语禁网考与流别核心课",
           "text": "随网申必交一页研究计划并填报拟任导师；英语 TOEFL 79/4.5 或 IELTS 6.5，不接受 TOEFL Home Edition 与 IELTS Indicator；PhD 须修 SEE8003/8212、所属流别 6 学分核心课及 SG8001。",
           "action": "提交前先与 SEE 教师确认课题并完成一页研究计划。", "sourceIds": ["cityu-see-rpg-20261201"]}],
         [{"id": "cityu-see-hkpfs-2027-28", "kind": "studentship", "label": "2027/28 HKPFS 资助（SEE 专页）",
           "degrees": ["PhD"],
           "text": "学院页 2027-2028 HKPFS 段列月津贴 HK$28,700（最多 3 年 + 第四年城大同级月津贴）及入学奖学金约 HK$108,000（首年全日制学费与校内住宿）。",
           "sourceIds": ["cityu-see-rpg-20261201"],
           "rates": [{"value": 28700, "currency": "HKD", "unit": "month", "cycle": CYCLE, "basis": "intake", "condition": "2027/28 能源及环境 HKPFS 月津贴"}],
           "action": "先与 SEE 意向导师对齐选题后再递交 HKPFS 与城大申请。"}],
         True),
        ("cityu-bme-rpg-2027", "生物医学工程研究学位", "cityu-bme-rpg-20261201", ["cityu-rpg-research-areas-20261201"],
         "recommended",
         "系页明确建议递交完整网申前先联系对应方向教师讨论课题与经费（研究学位协调人 Prof. DONG Lixin）。",
         "由拟任导师推荐后经学院及研究生院研究学位委员会审定，须提交 12 个月 Qualifying Report 并于 10–24 月（FT）/ 20–48 月（PT）通过 QE。",
         "香港城市大学生物医学院生物医学工程学系 MPhil（2 年 FT/3 年 PT）与 PhD（4 年 FT/6 年 PT），涵成像仪器、细胞组织工程、生物医用机器人 AI 与生物传感。",
         "学系专页更新于 2026-06-15；学费表标为 2026-27，英语栏未单列托福 4.5 新分制，已并接 2027/28 校级细则。",
         [{"label": "BME 四大方向与 QE 时限",
           "text": "覆盖成像与仪器、细胞组织工程、医用机器人 AI 与生物传感信息学；全日制 12 个月交 Qualifying Report，PhD 资格考 FT 10–24 月 / PT 20–48 月（最多两次）。",
           "action": "在 BME 师资页选择方向并联系导师后再递交网申。", "sourceIds": ["cityu-bme-rpg-20261201", "cityu-rpg-research-areas-20261201"]}],
         [], False),
    ):
        all_sids = list(dict.fromkeys([sid, *extra_sids, "cityu-rpg-steps-20261201", "cityu-rpg-entrance-20261201", "cityu-rpg-apply-fee-20261201", "cityu-rpg-fees-20261201"]))
        c15_dls = [deadline("校级常规主轮截止", "2026-12-01", ["cityu-rpg-steps-20261201"], clock="23:59")]
        if has_hkpfs_2027:
            c15_dls.extend([
                deadline("HKPFS 向 RGC 初步申请", "2026-12-01", [sid, *extra_sids], clock="12:00", degree="PhD", route="HKPFS"),
                deadline("HKPFS 向城大提交完整申请", "2026-12-01", [sid, *extra_sids], clock="23:59", degree="PhD", route="HKPFS"),
            ])
        c15_prog = program(
            pid, "cityu", title, ["MPhil", "PhD"], scope_text,
            contact_status, contact_text, [sid], sel_text, [sid],
            c15_dls, all_sids, note_text,
        )
        c15_prog["entryUrl"] = c_stem_src[sid]["url"]
        c15_prog["requirements"] = list(extra_reqs)
        if extra_fin:
            c15_prog["finances"] = list(extra_fin)
        catalog["programs"].append(c15_prog)

    cbm_research_degrees = load("cityu-cbm-research-degrees-20261203.json")
    catalog["sources"].extend(cbm_research_degrees["sources"])
    programme_pages = {source["url"]: source for source in cbm_research_degrees["sources"]}
    research_navigation = next(group for group in cityu_cbm["relatedNavigationGroups"]
                               if group["kind"] == "research_degree_navigation")
    for entry in research_navigation["entries"]:
        source = programme_pages[entry["url"]]
        research_navigation["sourceIds"].append(source["id"])
        entry["sourceIds"].append(source["id"])
        entry.update(
            entryBodyStatus="body_read", retrievedUrl=source["url"],
            **{key: source[key] for key in ("readMethod", "receiptKind", "receiptScope", "readReceiptSha256")},
        )
    research_navigation["note"] = "三个学院入口均已核读。学位、材料和申请轮次可在对应项目卡查看。"
    bms_page = programme_pages["https://www.cityu.edu.hk/bms/pg/rpg.htm"]
    bms_checklist = programme_pages["https://www.cityu.edu.hk/bms/doc/pg/rpg/adm-checksheet.pdf"]
    bms_sources = [bms_page["id"], bms_checklist["id"]]
    bms_phd = program(
        "cityu-bms-phd-2027", "cityu", "生物医学科学博士", ["PhD"],
        "生物医学科学系博士（BMS2/P），涵盖癌症生物学、基因组学、代谢与再生生物学及感染与免疫。",
        "required", "博士申请清单要求上传意向导师的同意邮件。", [bms_checklist["id"]],
        "提交学系申请清单、支持文件及两份学术推荐报告。", [bms_checklist["id"]],
        [deadline("学系博士主轮截止", "2026-12-01", [bms_page["id"]], clock="23:59", degree="PhD")],
        bms_sources,
        "学系页面列有全年不同开学时间。主轮已过，逾期申请视剩余名额考虑。",
    )
    bms_phd["entryUrl"] = bms_page["url"]
    bms_phd["requirements"] = [
        {"label": "博士申请清单与导师同意邮件", "degrees": ["PhD"],
         "text": "填写 BMS2/P 清单，将意向导师的同意邮件、清单和适用支持文件传到网申系统。",
         "action": "打开学系清单，联系意向导师并取得同意邮件。",
         "url": bms_checklist["url"], "sourceIds": [bms_checklist["id"]]},
        {"label": "两份学术推荐报告", "degrees": ["PhD"],
         "text": "在网申列两位学术推荐人。经香港博士研究生奖学金计划申请者，还须把推荐报告表发给推荐人。",
         "action": "确认两位学术推荐人，并按对应申请途径准备推荐报告。",
         "sourceIds": [bms_checklist["id"]]},
    ]
    catalog["programs"].append(bms_phd)

    neuro_page = programme_pages["https://www.cityu.edu.hk/neuro/edu/rpg.htm"]
    neuro_research = programme_pages["https://www.cityu.edu.hk/cbm/research-programmes-ns.htm"]
    neuro_program = program(
        "cityu-neuro-rpg", "cityu", "神经科学研究学位", ["MPhil", "PhD"],
        "神经科学系设 MPhil 和 PhD。方向涵盖记忆与学习、感觉知觉、神经回路及神经损伤等。",
        "unknown", "学系研究学位页列有师资入口。申请前是否必须联系导师仍待核对。", [neuro_page["id"]],
        "该页提供课程、师资和研究生院入口。具体要求请核对当期网申。", [neuro_page["id"]],
        [], [neuro_page["id"], neuro_research["id"]],
        "学系页列学位名称，入学轮次、截止和附加申请条件待核。",
        cycle=None,
    )
    neuro_program.update(entryUrl=neuro_page["url"], cycleVerified=False)
    catalog["programs"].append(neuro_program)

    computing_admission_id = computing_entrances["researchNavigationSourceId"]
    bios_page = next(source for source in computing_entrances["sources"] if source["id"] == "cityu-bios-rpg-20261203")
    bios_program = program(
        "cityu-bios-rpg", "cityu", "生物统计学研究学位", ["MPhil", "PhD"],
        "生物统计学系 MPhil 和 PhD。全日制学制分别为 2 年和 4 年，兼读制分别为 4 年和 8 年。",
        "unknown", "学系页提供研究学位联络和研究生院入口，申请前是否必须联络导师待核。", [bios_page["id"]],
        "博士生入学后须在全日制 10–24 个月或兼读制 20–48 个月内通过资格考试。", [bios_page["id"]],
        [], [bios_page["id"]],
        "学系官网列学位和培养安排，当期申请轮次、截止及具体材料待核。",
        cycle=None,
    )
    bios_program.update(entryUrl=bios_page["url"], cycleVerified=False)
    catalog["programs"].append(bios_program)
    for project in catalog["programs"]:
        if project["id"] in {"cityu-cs-rpg", "cityu-ds-phd-2027", bios_program["id"]}:
            project["sourceIds"].append(computing_admission_id)
            project.setdefault("requirements", []).append({
                "label": "计算学院英语与六级适用范围",
                "text": "学院列 IELTS 总分 6.5，或 TOEFL iBT 于 2026-01-21 前考得 79、该日起考得 4.5。托福和雅思成绩在提交时须仍处于两年有效期内。常规申请可个案考虑 CET-6 490，香港博士研究生奖学金计划不接受 CET。",
                "action": "按考试日期与申请途径核对成绩，使用六级成绩前向学院确认适用条件。",
                "sourceIds": [computing_admission_id],
            })

    jcc_routes = (
        ("cityu-ph-phd", "传染病及公共卫生学系博士", "required",
         "学系要求申请前联系相应学科的意向导师讨论拟研究课题，并在申请表填写拟任导师姓名。",
         "学系列博士培养要求为 14 学分及 SG8001，包括资格报告、资格考试与年度进度评估。",
         "先联系相关学科的导师，准备课题说明，并按学系要求填写拟任导师姓名。"),
        ("cityu-vcs-phd", "临床兽医学博士", "unknown",
         "已核读的学系博士项目页主要列培养安排。申请前是否必须联系导师待核。",
         "学系列博士培养要求为 14 学分及 SG8001。书面资格考试安排在全日制入学后 10–24 个月或兼读制 20–48 个月，最多可考两次。",
         "查看学系培养要求，并向学系与研究生院核对申请材料和当期安排。"),
    )
    jcc_sources = {source["id"]: source for source in jcc_entrances["sources"]}
    for pid, name, status, contact, training, action in jcc_routes:
        source = jcc_sources[pid + "-20261203"]
        source_ids = [source["id"]]
        route = program(
            pid, "cityu", name, ["PhD"], name + "。学系列全日制与兼读制。",
            status, contact, source_ids, training, source_ids, [], source_ids,
            "学系官网已确认博士项目，入学轮次与当期名额待核。", cycle=None,
        )
        route.update(entryUrl=source["url"], cycleVerified=False, requirements=[dict(
            label="学系博士培养安排", text=training, action=action, sourceIds=source_ids,
        )])
        catalog["programs"].append(route)

    scm_source = standalone_sources["cityu-scm-phd-20261203"]
    scm_ids = [scm_source["id"]]
    scm = program(
        "cityu-scm-phd", "cityu", "创意媒体博士", ["PhD"],
        "创意媒体学院博士，分人文与社会科学、艺术与研究、计算机图形学与人机交互三个方向。",
        "required", "先联系意向导师并取得同意，在研究计划信息表填写其姓名。", scm_ids,
        "按方向准备履历、研究方向说明，以及写作样本或作品集等材料。", scm_ids, [], scm_ids,
        "学院页面提供申请步骤，当前申请轮次待核。", cycle=None,
    )
    scm.update(entryUrl=scm_source["url"], cycleVerified=False, requirements=[
        dict(label="导师同意与研究计划信息表", text="学院要求先取得意向导师同意，并在研究计划信息表写明导师姓名。",
             action="选定研究方向后向意向导师提交对应材料。", sourceIds=scm_ids),
        dict(label="按研究方向准备材料",
             text="人文与社会科学方向需写作样本，艺术与研究方向需作品集。计算机图形学与人机交互方向的材料见学院原表。",
             action="打开学院申请页，按对应方向逐项核对。", url=scm_source["url"], sourceIds=scm_ids),
    ], finances=[
        {"id": "cityu-scm-phd-funding", "kind": "studentship", "label": "博士资助途径",
         "text": "学院页面说明，全日制博士生通过香港博士研究生奖学金计划（HKPFS）或研究生助学金（studentships）获得资助；该页未列当期具体金额。",
         "action": "打开创意媒体学院博士页及城大研究生院页面核对当期金额与资助条件。",
         "sourceIds": scm_ids, "rates": []},
    ])
    catalog["programs"].append(scm)

    law_source = standalone_sources["cityu-law-degree-20261203"]
    law_ids = [law_source["id"]]
    law = program(
        "cityu-law-rpg-2027", "cityu", "法律研究学位", ["MPhil", "PhD"],
        "香港城市大学法律学院 2027 入学。MPhil 和 PhD 分别包含研究项目、课程和论文答辩。",
        "recommended", "学院强烈建议申请前联系意向导师。", law_ids,
        "申请 MPhil 或 PhD 均须提交研究计划。", law_ids,
        [deadline("法学院研究学位申请截止", "2026-12-01", law_ids, clock="23:59"),
         deadline("HKPFS 初步申请截止", "2026-12-01", law_ids, clock="12:00", degree="PhD", route="HKPFS")],
        law_ids, "2027 入学主轮已过。请查看校级申请系统及学院当前安排。",
    )
    law.update(entryUrl=law_source["url"], requirements=[
        dict(label="法学院研究计划", text="MPhil 和 PhD 均须提交研究计划。已发表作品最多可附三项，非英语作品须附英文摘要。",
             action="查看学院给出的研究计划指引并准备材料。", url=law_source["url"], sourceIds=law_ids),
        dict(label="法学院专属高标准英语要求",
             text="适用于入学资格来自非英语授课院校的申请人。学院列 IELTS 7、TOEFL iBT 97（2026-01-21 前）或 5（该日起），以及三年内 CET-6 520。雅思和托福须在提交时仍处于两年有效期。",
             action="申请香港博士研究生奖学金计划时核对其单独语言规则。学院页列托福或雅思，符合英语授课证明的申请人可按说明办理。",
             sourceIds=law_ids),
    ])
    catalog["programs"].append(law)

    for project in catalog["programs"]:
        if project["universityId"] != "cityu" or project.get("cycleVerified") is False:
            continue
        refs = ["cityu-rpg-steps-20261201", "cityu-rpg-entrance-20261201",
                "cityu-rpg-apply-fee-20261201", "cityu-rpg-fees-20261201"]
        project["sourceIds"] = list(dict.fromkeys(project["sourceIds"] + refs))
        project.setdefault("requirements", []).extend([
            {"label": "校级学历要求", "degrees": [degree], "text": text,
             "action": action, "sourceIds": ["cityu-rpg-entrance-20261201"]}
            for degree, text, action in [
                ("MPhil", "研究院列相关本科学位，通常须一等或二等荣誉或认可等同资格。院系可另设要求。",
                 "按本人学历路径核对学系附加条件。"),
                ("PhD", "研究院列校内 MPhil 转读、研究型高等学位、硕士学位或一等荣誉学士等申请路径，按对应学历证明。院系可另设要求。",
                 "确认本人符合的博士学历路径，并核对学系附加条件。"),
            ] if degree in project["degrees"]
        ] + [
            {"label": "校级英语最低要求", "text": "适用英语成绩要求时，校级列 IELTS 总分 6.5，或 TOEFL iBT 于 2026-01-21 前考得 79、该日起考得 4.5，或认可等同资格。成绩须在申请时仍有效，院系可提高门槛。",
             "action": "按考试日期和目标院系复核英语门槛、成绩有效期及豁免。",
             "sourceIds": ["cityu-rpg-entrance-20261201"]},
            {"label": "2027/28 校级申请轮次", "text": "校级主轮截止列为 2026-12-01 香港时间 23:59。全年接受申请，主轮后只在有学额时考虑。该校级日期不代表院系余位。",
             "action": "立即查看目标院系及申请系统当前状态。",
             "sourceIds": ["cityu-rpg-steps-20261201"]},
            {"label": "支持文件", "text": "网申步骤要求支持文件并提名学术推荐人、提交推荐报告。具体学历、成绩单、研究计划和语言证明以申请页面及目标院系清单为准。",
             "action": "按目标院系清单整理材料并提前联系推荐人。",
             "sourceIds": ["cityu-rpg-steps-20261201", "cityu-rpg-apply-fee-20261201"]},
        ])
        project.setdefault("finances", []).extend([
            {"id": project["id"] + "-application-fee-reference-2026-27", "kind": "application_fee",
             "label": "申请费参考（2026/27）", "text": "网申页列研究学位 2026/27 申请费为 HK$500；该学年金额不确认 2027/28 收费。",
             "action": "提交前在网申系统确认本轮收费。", "sourceIds": ["cityu-rpg-apply-fee-20261201"],
             "rates": [{"value": 500, "currency": "HKD", "unit": "application", "basis": "page_reference",
                        "cycle": None, "condition": "2026/27 研究学位网申；2027/28 金额待核"}]},
            {"id": project["id"] + "-tuition-reference-2026-27", "kind": "tuition",
             "label": "学费参考（2026/27）", "text": "研究院学费表标为 2026/27，按学位、资助类别和修读模式分列。官网未在本次读取中确认 2027/28 金额。",
             "action": "按入学学年、资助类别和修读模式向研究院确认学费。",
             "sourceIds": ["cityu-rpg-fees-20261201"], "rates": []},
        ])

    for entrance in load("seven-school-support-entrances-20261203.json"):
        overview = next(row for row in catalog["academicCoverage"]
                        if row["universityId"] == entrance["universityId"])
        unit = next(item for item in overview["units"] if item["id"] == entrance["unitId"])
        source = entrance["source"]
        assert unit["id"] in overview["listReview"]["supportUnitIds"]
        assert unit["url"] == source["originalUrl"] == source["url"]
        assert unit["entryBodyStatus"] != "body_read"
        catalog["sources"].append(source)
        unit.update(entryBodyStatus="body_read", readMethod=source["readMethod"])
        unit.pop("accessNote", None)
        unit["sourceIds"].append(source["id"])
        if entrance["navigation"]:
            assert unit["kind"] == "graduate_school"
            unit.setdefault("relatedNavigationGroups", []).append(dict(
                kind="research_degree_navigation", title="研究学位申请入口",
                note="这些链接由研究生院首页提供。申请资格、材料和日期以学校和目标项目的页面为准。",
                sourceIds=[source["id"]],
                entries=[dict(entry, kind="research_degree_navigation", sourceIds=[source["id"]],
                              entryBodyStatus="not_read", availability="unknown",
                              supervisionEligibility="unknown") for entry in entrance["navigation"]],
            ))

    business = load("hkust-business-department-entrances-20261203.json")
    hkust = next(row for row in catalog["academicCoverage"] if row["universityId"] == "hkust")
    college = next(unit for unit in hkust["units"] if unit["id"] == business["collegeUnitId"])
    assert {child["url"] for child in college["children"]} == {row["url"] for row in business["followups"]}
    add_unit_followups(catalog, business)

    arts = load("cuhk-arts-recovered-entrances-20261203.json")
    cuhk = next(row for row in catalog["academicCoverage"] if row["universityId"] == "cuhk")
    arts_unit = next(unit for unit in cuhk["units"] if unit["id"] == arts["collegeUnitId"])
    assert {row["url"] for row in arts["followups"]} <= {
        child["url"] for child in arts_unit["children"] if child["entryBodyStatus"] == "access_failed"
    }
    catalog["sources"].extend(arts["sources"])
    catalog["academicEntryFollowups"].extend(arts["followups"])

    divisions = load("two-school-division-entrances-20261203.json")
    pending_division_urls = {
        child["url"]
        for overview in catalog["academicCoverage"]
        for unit in overview["units"] if unit["id"] in divisions["collegeUnitIds"]
        for child in unit["children"]
        if child.get("kind") == "division" and child["entryBodyStatus"] == "not_read"
    }
    assert {row["url"] for row in divisions["followups"]} == pending_division_urls
    catalog["sources"].extend(divisions["sources"])
    catalog["academicEntryFollowups"].extend(divisions["followups"])

    cuhk_recovered = load("cuhk-other-department-entrances-20261203.json")
    assert {row["url"] for row in cuhk_recovered["followups"]} <= {
        child["url"] for unit in cuhk["units"] if unit["id"] in cuhk_recovered["collegeUnitIds"]
        for child in unit["children"] if child["entryBodyStatus"] == "access_failed"
    }
    add_unit_followups(catalog, cuhk_recovered)

    gz_units = load("hkustgz-unit-entrances-20261203.json")
    gz_overview = next(row for row in catalog["academicCoverage"] if row["universityId"] == "hkustgz")
    assert {row["url"] for row in gz_units["followups"]} <= {
        child["url"] for unit in gz_overview["units"] if unit["id"] in gz_units["collegeUnitIds"]
        for child in unit["children"] if child["entryBodyStatus"] in {"not_read", "access_failed"}
    }
    add_unit_followups(catalog, gz_units)

    hku_units = load("hku-ece-business-entrances-20261203.json")
    hku_overview = next(row for row in catalog["academicCoverage"] if row["universityId"] == "hku")
    assert {row["url"] for row in hku_units["followups"]} <= {
        child["url"] for unit in hku_overview["units"] if unit["id"] in hku_units["collegeUnitIds"]
        for child in unit["children"] if child["entryBodyStatus"] in {"not_read", "access_failed"}
    }
    area_review = next(row for row in hku_units["followups"] if row.get("bodyScope") == "shared_academic_areas")
    area_names = [entry["academicAreaName"] for entry in area_review["nextEntries"] if "academicAreaName" in entry]
    business_unit = next(unit for unit in hku_overview["units"] if unit["id"] == "hku-3")
    listed_areas = [child["name"] for child in business_unit["children"]
                    if child["kind"] == "academic_area" and child["url"] == area_review["url"]]
    assert sorted(area_names) == sorted(listed_areas), "One direct faculty link is required for each listed area"
    add_unit_followups(catalog, hku_units)

    hku_socsc = load("hku-socsc-unit-entrances-20261203.json")
    socsc_unit = next(unit for unit in hku_overview["units"] if unit["id"] == hku_socsc["collegeUnitId"])
    for supplied in hku_socsc["providedEntries"]:
        assert supplied["unitId"] == hku_socsc["collegeUnitId"]
        child = next(c for c in socsc_unit["children"] if c["name"] == supplied["childName"])
        entries = child.setdefault("providedEntries", [])
        assert not any(e["url"] == supplied["entry"]["url"] for e in entries), "Duplicate supplied entrance"
        entries.append(supplied["entry"])
    assert {row["url"] for row in hku_socsc["followups"]} == {
        supplied["entry"]["url"] for supplied in hku_socsc["providedEntries"]
    }
    add_unit_followups(catalog, hku_socsc)

    hku_aem = load("hku-arts-edu-med-entrances-20261203.json")
    for supplied in hku_aem["providedEntries"]:
        assert supplied["unitId"] in hku_aem["collegeUnitIds"]
        unit = next(u for u in hku_overview["units"] if u["id"] == supplied["unitId"])
        child = next(c for c in unit["children"] if c["name"] == supplied["childName"])
        entries = child.setdefault("providedEntries", [])
        assert not any(e["url"] == supplied["entry"]["url"] for e in entries), "Duplicate supplied entrance"
        entries.append(supplied["entry"])
    assert {row["url"] for row in hku_aem["followups"]} <= {
        supplied["entry"]["url"] for supplied in hku_aem["providedEntries"]
    }
    add_unit_followups(catalog, hku_aem)

    hku_dc = load("hku-dentistry-cds-entrances-20261203.json")
    for supplied in hku_dc["providedEntries"]:
        assert supplied["unitId"] in hku_dc["collegeUnitIds"]
        unit = next(u for u in hku_overview["units"] if u["id"] == supplied["unitId"])
        child = next(c for c in unit["children"] if c["name"] == supplied["childName"])
        entries = child.setdefault("providedEntries", [])
        assert not any(e["url"] == supplied["entry"]["url"] for e in entries), "Duplicate supplied entrance"
        entries.append(supplied["entry"])
    add_unit_followups(catalog, hku_dc)

    hku_ppa = load("hku-ppa-faculty-20261203.json")
    catalog["sources"].extend(hku_ppa["sources"])
    catalog["directories"].extend(hku_ppa["directories"])
    catalog["faculty"].extend(hku_ppa["faculty"])
    socsc_unit["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in hku_ppa["staffEntries"]
    )

    hku_swsa = load("hku-swsa-faculty-20261203.json")
    catalog["sources"].extend(hku_swsa["sources"])
    catalog["directories"].extend(hku_swsa["directories"])
    catalog["faculty"].extend(hku_swsa["faculty"])
    socsc_unit["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in hku_swsa["staffEntries"]
    )

    buddhist = load("hku-buddhist-centre-20261203.json")
    add_unit_followups(catalog, buddhist)

    materials = load("hkust-materials-entrance-20261203.json")
    engineering = next(unit for unit in hkust["units"] if unit["id"] == materials["unitId"])
    department = next(child for child in engineering["children"] if child["name"] == materials["childName"])
    assert department["kind"] == "department"
    department.setdefault("providedEntries", []).append(materials["entry"])
    add_unit_followups(catalog, materials)

    hku_psych = load("hku-psych-faculty-20261203.json")
    catalog["sources"].extend(hku_psych["sources"])
    catalog["directories"].extend(hku_psych["directories"])
    catalog["faculty"].extend(hku_psych["faculty"])
    socsc_unit["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in hku_psych["staffEntries"]
    )

    add_unit_followups(catalog, load("cuhk-sgps-recovered-20261203.json"))

    hku_nursing = load("hku-nursing-faculty-20261203.json")
    catalog["sources"].extend(hku_nursing["sources"])
    catalog["directories"].extend(hku_nursing["directories"])
    catalog["faculty"].extend(hku_nursing["faculty"])
    med_unit = next(unit for unit in hku_overview["units"] if unit["id"] == hku_nursing["collegeUnitId"])
    med_unit["staffEntries"].extend(
        dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
        for entry in hku_nursing["staffEntries"]
    )

    ces = load("hkustgz-ces-shared-roster-20261203.json")
    college = next(unit for unit in gz_overview["units"] if unit["id"] == ces["unitId"])
    roster = ces["sources"][1]
    assert roster["listedNames"] == ces["scopeNames"]
    for name in ces["scopeNames"]:
        pillar = next(child for child in college["children"]
                      if child["kind"] == "education_pillar" and child["name"].endswith(f"（{name}）"))
        assert pillar["url"] is None
        pillar.setdefault("providedEntries", []).append(ces["entry"])
    previous_review = college["organizationReview"]
    college.setdefault("organizationReviewHistory", []).append(previous_review)
    college["organizationReview"] = dict(
        previous_review, checkedAt=roster["checkedAt"],
        sourceIds=previous_review["sourceIds"] + [source["id"] for source in ces["sources"]],
        summary="学院介绍列四个教育基柱，另列教学实验室、体育中心和学院办公室。"
                "校级介绍与学院介绍的列举范围有所不同。认知科学、通识教育和数理教育在学院共用名录中分别列组。",
    )
    add_unit_followups(catalog, ces)

    medical_evidence = load("medical-unit-organization-evidence-20261203.json")
    for record in medical_evidence:
        school = next(unit for overview in catalog["academicCoverage"] for unit in overview["units"]
                      if unit["id"] == record["unitId"])
        catalog["sources"].append(record["source"])
        for proof in record["children"]:
            child = next(item for item in school["children"] if item["name"] == proof["name"])
            child["organizationEvidence"] = {key: proof[key] for key in ("sourceId", "label", "note")}

    by_id_now = {person["id"]: person for person in catalog["faculty"]}
    for fname in ("polyu-ise-faculty-20261203.json", "polyu-ls-faculty-20261203.json",
                  "cuhk-math-faculty-20261203.json", "cuhk-sta-faculty-20261203.json",
                  "polyu-lsgs-faculty-20261203.json",
                  "hkust-ece-faculty-20261203.json", "cityu-cs-faculty-20261203.json",
                  "hku-sbms-faculty-20261203.json", "hku-sbme-faculty-20261203.json",
                  "cuhk-ee-faculty-20261203.json", "hku-biosch-faculty-20261203.json",
                  "hkust-ece-research-faculty-20261203.json", "cityu-cs-research-faculty-20261203.json",
                  "polyu-best-faculty-20261203.json", "cuhk-mae-faculty-20261203.json",
                  "polyu-arch-faculty-20261203.json", "hku-ischool-faculty-20261203.json",
                  "cuhksz-sds-faculty-20261203.json",
                  "cuhk-sbs-faculty-20261203.json",
                  "hku-sph-faculty-20261203.json", "cuhk-mic-faculty-20261203.json",
                  "polyu-hti-faculty-20261203.json", "polyu-so-faculty-20261203.json",
                  "polyu-rs-faculty-20261203.json", "polyu-lst-faculty-20261203.json",
                  "polyu-aih-faculty-20261203.json",
                  "hkustgz-infohub-faculty-20261203.json",
                  "polyu-sd-faculty-20261203.json", "polyu-sft-faculty-20261203.json",
                  "hku-pharma-faculty-20261203.json", "polyu-lms-faculty-20261203.json",
                  "polyu-apss-faculty-20261203.json", "polyu-af-faculty-20261203.json",
                  "polyu-mm-faculty-20261203.json", "polyu-engl-faculty-20261203.json",
                  "hkustgz-cft-faculty-20261203.json",
                  "hku-geog-faculty-20261203.json", "hkustgz-society-faculty-20261203.json",
                  "cuhk-bus-dot-faculty-20261203.json", "cuhk-bus-fin-faculty-20261203.json",
                  "cuhk-bus-acc-faculty-20261203.json", "cuhk-bus-mgt-faculty-20261203.json",
                  "cuhk-bus-mkt-faculty-20261203.json", "cuhk-bus-htm-faculty-20261203.json",
                  "hkust-sbm-isom-faculty-20261203.json", "hkust-sbm-econ-faculty-20261203.json",
                  "hkust-sbm-acct-faculty-20261203.json", "hkust-sbm-fina-faculty-20261203.json",
                  "hkust-sosc-faculty-20261203.json", "hkust-huma-faculty-20261203.json",
                  "hku-law-faculty-20261203.json", "cuhk-soc-faculty-20261203.json",
                  "cuhk-swk-faculty-20261203.json",
                  "hkustgz-ces-faculty-20261203.json",
                  "hku-arch-arch-faculty-20261204.json", "hku-arch-la-faculty-20261204.json",
                  "hku-arch-rec-faculty-20261204.json", "hku-arch-upad-faculty-20261204.json",
                  "cuhksz-spp-faculty-20261204.json", "cuhksz-music-faculty-20261204.json",
                  "cityu-scm-faculty-20261204.json", "hku-edu-faculty-20261204.json",
                  "hku-bs-faculty-20261204.json",
                  "cuhk-arts-his-faculty-20261204.json", "cuhk-arts-chi-faculty-20261204.json",
                  "hku-arts-chi-faculty-20261204.json", "hku-dent-faculty-20261204.json", "cuhk-edu-cri-faculty-20261204.json",
                  "cuhk-eco-faculty-20261204.json", "cuhk-grm-faculty-20261204.json",
                  "cuhk-com-faculty-20261204.json", "cuhk-spe-faculty-20261204.json",
                  "cuhk-eap-faculty-20261204.json",
                  "polyu-chc-faculty-20261203.json", "polyu-shtm-faculty-20261203.json",
                  "hku-arts-phil-faculty-20261204.json", "hku-arts-hist-faculty-20261204.json",
                  "hku-arts-smlc-faculty-20261204.json",
                  "cuhk-med-nurs-faculty-20261204.json", "hku-soc-soci-faculty-20261204.json",
                  "hku-soc-jmsc-faculty-20261204.json",
                  "cuhk-med-scm-faculty-20261204.json", "cuhk-med-pharm-faculty-20261204.json",
                  "hku-soc-psy-faculty-20261204.json", "hku-soc-ppa-faculty-20261204.json",
                  "cuhk-soc-arch-faculty-20261204.json",
                  "cuhk-med-sbs-faculty-20261204.json", "cuhk-med-clo-faculty-20261204.json",
                  "cuhk-med-surg-faculty-20261204.json",
                  "cuhk-med-mect-faculty-20261204.json",
                  "hku-med-surg-faculty-20261204.json", "cuhk-med-pae-faculty-20261204.json",
                  "hku-med-sbms-faculty-20261204.json", "hku-med-patho-faculty-20261204.json",
                  "hku-med-ortho-faculty-20261204.json", "hku-med-psych-faculty-20261204.json",
                  "hku-med-medic-faculty-20261204.json", "hku-med-pharma-faculty-20261204.json",
                  "hku-med-sph-faculty-20261204.json",
                  "hku-med-nurs-faculty-20261204.json",
                  "cuhk-law-faculty-20261204.json", "cuhksz-hss-faculty-20261204.json",
                  "cityu-class-faculty-20261204.json"):
        batch = load(fname)
        catalog["sources"].extend(batch["sources"])
        catalog["directories"].extend(batch["directories"])
        catalog["faculty"].extend(batch["faculty"])
        for person in batch["faculty"]:
            by_id_now[person["id"]] = person
        for update in batch.get("facultyUpdates", []):
            old = by_id_now[update["id"]]
            for field in ("sourceIds", "directorySourceIds", "keywordSourceIds", "researchKeywords", "topics", "academicUnitIds"):
                old[field] = list(dict.fromkeys(old.get(field, []) + update.get(field, [])))
            if update.get("directoryRole"):
                old["directoryRole"] = update["directoryRole"]
        target_unit = next(u for row in catalog["academicCoverage"] for u in row["units"] if u["id"] == batch["collegeUnitId"])
        target_unit["staffEntries"].extend(
            dict(entry, enumerationComplete=False, teacherProfilesTotal=None, profileLeads=[])
            for entry in batch["staffEntries"]
        )

    apply_application_review(catalog, load("application-review-20261227.json"))
    return catalog


def validate_read_receipt(record):
    """A web-reader receipt is not the server's raw response body."""
    if "readReceiptSha256" in record:
        assert "bodySha256" not in record, "Do not label tool text as a raw HTTP body"
        assert record.get("readMethod") in {"web_reader", "web_tool_actual_body"}
        if record["readMethod"] == "web_reader":
            assert record.get("receiptKind") == "web_reader_returned_text"
            assert record.get("receiptScope") in {"batched_tool_response", "single_page_response"}
        assert re.fullmatch("[a-f0-9]{64}", record["readReceiptSha256"])
    else:
        assert re.fullmatch("[a-f0-9]{64}", record["bodySha256"])


def application_degrees(catalog, program):
    route = catalog.get("directApplicationRoutes", {}).get(program["id"])
    return route["degrees"] if route and route["cycle"] == program["cycle"] else program["degrees"]


def validate(catalog):
    assert catalog["schemaVersion"] == 1 and catalog["checkedDate"] == CHECKED
    unis = {u["id"] for u in catalog["universities"]}
    assert unis == {"hku", "cuhk", "hkust", "polyu", "cityu", "cuhksz", "hkustgz"}
    sources = {s["id"]: s for s in catalog["sources"]}
    assert len(sources) == len(catalog["sources"]) and len(sources) >= 34
    programmes = {p["id"]: p for p in catalog["programs"]}
    assert len(programmes) == len(catalog["programs"]), "Duplicate programme id in catalog"
    shared_multi_program_entry_urls = {
        "https://pcc.hkust-gz.edu.cn/postgraduate/program-catalog",
    }
    seen_entry_urls = {}
    for programme in catalog["programs"]:
        entry_url = programme.get("entryUrl")
        assert entry_url and entry_url.startswith("https://"), f"Missing official entry URL: {programme['id']}"
        if entry_url not in shared_multi_program_entry_urls:
            key = (programme["universityId"], entry_url)
            assert key not in seen_entry_urls, f"Duplicate programme entryUrl {key}: {seen_entry_urls[key]} vs {programme['id']}"
            seen_entry_urls[key] = programme["id"]
    for pid, route in catalog.get("directApplicationRoutes", {}).items():
        programme = programmes[pid]
        assert route["cycle"] == programme["cycle"]
        assert route["degrees"] and set(route["degrees"]) < set(programme["degrees"])
        assert route["sourceId"] in programme["sourceIds"] and route["sourceId"] in sources
        assert date.fromisoformat(sources[route["sourceId"]]["checkedAt"]) <= date.fromisoformat(route["checkedAt"]) <= date.fromisoformat(CHECKED)
    for source in sources.values():
        if source.get("navigationEvidence"):
            navigation = source["navigationEvidence"]
            assert navigation["kind"] == "html_meta_refresh"
            original = sources.get(navigation["sourceId"])
            assert original and original["evidenceLevel"] == "official_profile_redirect"
            assert navigation["bodySha256"] == original["bodySha256"]
            assert source["originalUrl"] == original["originalUrl"]
            assert navigation["documentUrl"] == original["url"]
            assert source["parentSourceId"] == original["parentSourceId"]
            assert navigation["declaredTarget"] == source["url"]
            assert source["url"] in original["discoveredLinks"], "A declared refresh cannot invent another target"
        if "readReceiptSha256" in source:
            validate_read_receipt(source)
        if source.get("bodySha256") == "d02032286070b4dd9d8fbd985a7bdca8af8edf52b89ff177db3bfcb2c8a9c43d":
            assert source["evidenceLevel"] == "official_entry_access_failed" and source.get("responseKind") == "access_challenge", "A known access-check response is not verified institutional content"
        if source["url"].startswith("http://"):
            # Keep actual supplied legacy HTTP evidence without silently upgrading it.
            # The web link policy remains HTTPS-only.
            assert source.get("transportScope") == "read_only_http_source_not_clickable"
            assert source.get("retrievedUrl") == source["url"]
            assert source.get("readMethod") == "anonymous_HTTP"
            assert re.fullmatch("[a-f0-9]{64}", source.get("bodySha256", ""))
            assert source.get("originalUrl", "").startswith("http://")
        else:
            assert source["url"].startswith("https://")
        assert source["claims"]
        checked = source["checkedAt"]
        assert isinstance(checked, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", checked), "Record the actual source verification date"
        assert datetime.fromisoformat(checked).date().isoformat() == checked and checked <= catalog["checkedDate"], "Source verification cannot be after the catalogue version"
        assert isinstance(source["knownIssues"], list)
    def refs(ids):
        assert ids and set(ids) <= sources.keys(), ids
    seen = set()
    finance_ids = set()
    for p in catalog["programs"]:
        assert p["id"] not in seen and p["universityId"] in unis
        seen.add(p["id"])
        assert p["degrees"] and set(p["degrees"]) <= {"MPhil", "PhD"}
        if p.get("cycleVerified") is False:
            assert p["cycle"] is None and not p["deadlines"], "An undated route must not acquire an intake or deadline"
        assert p["contact"]["status"] in {"recommended", "required", "not_required", "after_admission", "unknown"}
        refs(p["sourceIds"]); refs(p["contact"]["sourceIds"]); refs(p["selection"]["sourceIds"])
        for item in p.get("requirements", []):
            assert item["label"] and item["text"]
            refs(item["sourceIds"])
            if "degrees" in item:
                assert item["degrees"] and set(item["degrees"]) <= set(p["degrees"])
            if "action" in item:
                assert 0 < len(item["action"]) <= 300
            if "url" in item:
                assert item["url"].startswith("https://")
        for item in p.get("finances", []):
            assert item["id"] not in finance_ids
            finance_ids.add(item["id"])
            assert item["kind"] in {"tuition", "studentship", "application_fee"}
            assert item["label"] and item["text"] and 0 < len(item["action"]) <= 300
            refs(item["sourceIds"])
            assert "degrees" not in item or (item["degrees"] and set(item["degrees"]) <= set(p["degrees"]))
            for rate in item["rates"]:
                assert type(rate["value"]) is int and rate["value"] > 0
                assert rate["currency"] in {"HKD", "CNY"} and rate["unit"] in {"academic_year", "year", "month", "application"}
                assert rate["basis"] in {"academic_year", "intake", "page_reference"} and rate["condition"]
                if rate["basis"] == "page_reference":
                    assert rate["cycle"] is None
                else:
                    assert re.fullmatch(r"\d{4}/\d{2}( Spring)?", rate["cycle"])
        for d in p["deadlines"]:
            refs(d["sourceIds"])
            assert d["cycle"] and d["degree"] in {None, "MPhil", "PhD"}
            assert d["degree"] is None or d["degree"] in p["degrees"]
            if d["at"] is not None:
                assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:00\+08:00", d["at"])
                datetime.fromisoformat(d["at"])
            else:
                assert "官网未说明具体时间" in d["label"] and re.fullmatch(r"\d{4}-\d\d-\d\d", d["date"])
    by_id = {p["id"]: p for p in catalog["programs"]}
    assert by_id["hku-cs-rpg"]["contact"]["status"] == "unknown"
    assert by_id["cityu-cs-rpg"]["contact"]["status"] == "unknown"
    assert by_id["hku-cds-early-2027"]["deadlines"][0]["at"] < CHECKED
    assert by_id["hkust-gz-rbm"]["degrees"] == ["MPhil"]
    assert any(d["at"] is None for p in catalog["programs"] for d in p["deadlines"])
    faculty_ids, profile_keys = set(), set()
    directory_by_source = {sid: d for d in catalog.get("directories", []) for sid in d["sourceIds"]}
    for f in catalog["faculty"]:
        assert f["id"] not in faculty_ids
        faculty_ids.add(f["id"])
        if f.get("recordKind") == "directory_research":
            assert f["profileUrl"] is None, "Do not invent an unprovided individual profile URL"
            sid = f["directoryEvidenceSourceId"]
            assert sid in f["directorySourceIds"] and sid in f["sourceIds"]
            directory = directory_by_source[sid]
            assert directory["universityId"] == f["universityId"] and directory["url"] == sources[sid]["url"]
            assert any(row.get("facultyId") == f["id"] and row["name"] == f["name"] for row in directory["census"].get("unlinkedEntries", [])), "Bind directory-only research to its actual named card"
            key = (f["universityId"], "directory_research", sid, f["name"])
        else:
            assert isinstance(f.get("profileUrl"), str) and f["profileUrl"], "An individual profile needs its actual supplied URL"
            key = (f["universityId"], f["profileUrl"].rstrip("/").lower())
        assert key not in profile_keys, "Duplicate official faculty profile"
        profile_keys.add(key)
        assert f["universityId"] in unis and f["topics"] and set(f["topics"]) <= set(TAGS)
        refs(f["sourceIds"]); refs(f["availability"]["sourceIds"])
        assert f["researchKeywords"] and len(f["researchKeywords"]) == len(set(f["researchKeywords"]))
        assert all(isinstance(term, str) and 1 < len(term) <= 200 for term in f["researchKeywords"])
        refs(f["keywordSourceIds"])
        for link in f.get("extraLinks", []):
            parent = sources[link["parentSourceId"]]
            from_profile = parent["url"] in {f["profileUrl"], f.get("reviewedProfileUrl")}
            from_directory = parent["id"] in f.get("directorySourceIds", []) and link["url"] in parent.get("teacherLinksByProfile", {}).get(f["profileUrl"], [])
            assert link["parentSourceId"] in f["sourceIds"] and (from_profile or from_directory)
            assert link["url"] in parent["discoveredLinks"]
            assert link["bodyStatus"] in {"not_read", "body_read"}
            if link.get("linkIssue"):
                assert link["linkIssue"] == "malformed_href" and link["bodyStatus"] == "not_read" and link["readNote"]
            if link["bodyStatus"] == "body_read":
                target = sources[link["sourceId"]]
                if target["url"] != link["url"]:
                    assert target["evidenceLevel"] == "teacher_page_linked_from_official_profile"
                    assert target["originalUrl"] == link["url"] and target["retrievedUrl"] == target["url"]
                    assert target["parentSourceId"] == parent["id"] and target["id"] in f["sourceIds"]
                    if not target["url"].startswith("https://"):
                        # Retained HTTP redirects are evidence only; the UI still rejects HTTP.
                        assert link["url"].startswith("http://")
                        assert target.get("transportScope") == "read_only_http_source_not_clickable"
        for note in f.get("applicationNotes", []):
            assert note["kind"] in {"official_supervisor_list", "teacher_statement", "page_conflict"}
            assert note["label"] and note["text"]
            refs(note["sourceIds"])
            assert set(note["sourceIds"]) <= set(f["sourceIds"])
            if "degrees" in note:
                assert note["degrees"] and set(note["degrees"]) <= {"MPhil", "PhD"}
            for intake in note.get("mentionedIntakes", []):
                assert re.fullmatch(r"\d{4}/\d{2}( Spring)?", intake["cycle"])
                assert re.fullmatch(r"\d{4} (Spring|Fall)", intake["intake"])
        for sid in f.get("directorySourceIds", []):
            assert sid in directory_by_source and directory_by_source[sid]["universityId"] == f["universityId"]
        assert f["availability"]["state"] in {"unknown", "advertised"}
        if f["id"] == "lingjie-duan":
            assert f["availability"]["state"] == "advertised" and "2027/28" not in f["availability"]["cycle"]
        elif f["availability"]["state"] == "unknown":
            assert f["availability"]["state"] == "unknown" and f["availability"]["cycle"] is None
        elif f["availability"].get("noticeKind") == "dated_teacher_statement":
            notice = f["availability"]
            assert re.fullmatch(r"\d{4}/\d{2}", notice["cycle"])
            assert notice["intake"] == notice["cycle"][:4] + " Fall"
            assert notice["degrees"] and set(notice["degrees"]) <= {"PhD", "MPhil"}
            assert all(sources[sid]["evidenceLevel"] == "teacher_page_linked_from_official_profile" for sid in notice["sourceIds"])
        else:
            assert f["availability"]["sourceIds"] and f["availability"]["text"]
            assert f["availability"].get("degrees") == ["PhD"]
            assert f["availability"]["cycle"] is None, "An undated notice must not acquire a current intake"
    for former, canonical in catalog.get("facultyAliases", {}).items():
        assert former not in faculty_ids and canonical in faculty_ids, "Faculty aliases must target an existing profile"
    directory_ids = set()
    for d in catalog.get("directories", []):
        assert d["id"] not in directory_ids and d["universityId"] in unis
        directory_ids.add(d["id"])
        assert d["unit"] and d["url"].startswith("https://") and d["coverageComplete"] is False
        refs(d["sourceIds"])
        if d.get("reviewSourceIds"):
            refs(d["reviewSourceIds"])
        if "applicationGuideSourceId" in d:
            guide_id = d["applicationGuideSourceId"]
            assert guide_id in d["sourceIds"], "An application guide must be one of the directory's sources"
            assert sources[guide_id]["evidenceLevel"] == "official_scoped_body_read"
            validate_read_receipt(sources[guide_id])
        if "census" in d:
            census = d["census"]
            if "observedNamedCards" in d:
                assert d["enumerationScope"] == "saved_body_cards_only"
                observed = census["entries"] + census.get("unlinkedEntries", [])
                assert d["observedNamedCards"] == len(observed), "Named-card count must exclude filters and navigation"
                actual = [card for sid in d["sourceIds"] for card in sources[sid].get("observedStaffCards", [])]
                projection = lambda row: {key: row[key] for key in ("name", "directoryPosition", "profileUrl", "providedLinks")}
                assert sorted(map(projection, observed), key=lambda r: (r["name"], r["profileUrl"] or "")) == sorted(actual, key=lambda r: (r["name"], r["profileUrl"] or "")), "Every named card must retain its own observed identity, role and links"
                for row in observed:
                    for link in row["providedLinks"]:
                        assert link["bodyStatus"] == "not_read"
                        assert any(link["url"] in sources[sid]["discoveredLinks"] for sid in d["sourceIds"])
            assert census["observedTotal"] == len(census["entries"])
            assert len({e["profileUrl"] for e in census["entries"]}) == census["observedTotal"]
            assert sum(e["profileRead"] for e in census["entries"]) == census["profilesRead"]
            assert census["profilesRead"] + census["profilesFailed"] == census["observedTotal"]
            assert all(e["reviewStatus"] in {"body_read", "network_timeout", "not_read", "access_failed"} for e in census["entries"])
            assert all(e["profileRead"] == (e["reviewStatus"] == "body_read") for e in census["entries"])
            if "pendingReasonCounts" in census:
                assert all(type(n) is int and n >= 0 for n in census["pendingReasonCounts"].values())
                assert sum(census["pendingReasonCounts"].values()) == census["profilesFailed"]
            for row in census.get("unlinkedEntries", []):
                assert row["name"] and row["reason"] and not row.get("profileUrl"), "Never invent an unprovided profile URL"
                if row.get("facultyId"):
                    assert row["facultyId"] in faculty_ids
    for fund in catalog["funding"]:
        refs(fund["sourceIds"])
        assert fund["degree"] == "PhD" and set(fund["universities"]) == {"hku", "cuhk", "hkust", "polyu", "cityu"}
        assert "cuhksz" not in fund["universities"] and "hkustgz" not in fund["universities"]
    maps = catalog.get("academicCoverage", [])
    assert len(maps) == len(unis) and {m["universityId"] for m in maps} == unis
    child_urls = {child.get("url") for row in maps for unit in row["units"] for child in unit["children"]}
    child_urls.update(entry["url"] for row in maps for unit in row["units"] for child in unit["children"] for entry in child.get("providedEntries", []))
    followed_urls = set()
    for followup in catalog.get("academicEntryFollowups", []):
        assert followup["url"] in child_urls and followup["url"] not in followed_urls
        followed_urls.add(followup["url"])
        assert followup["organizationComplete"] is followup["facultyComplete"] is False
        if followup["bodyStatus"] == "read_failed":
            assert followup["failureKind"] in {"certificate_verification_failed", "http_403"} and not followup["sourceIds"]
            if followup["failureKind"] == "http_403":
                assert followup["httpStatus"] == 403 and followup["retrievedUrl"] is None
            assert "bodySha256" not in followup, "Failed handshake has no response body receipt"
            continue
        assert followup["bodyStatus"] == "body_read"
        if prior := followup.get("priorReadAttempt"):
            assert prior["url"] == followup["url"] and prior["checkedAt"] <= followup["checkedAt"]
            assert prior["bodyStatus"] == "read_failed" and not prior["sourceIds"]
            assert prior["failureKind"] in {"certificate_verification_failed", "http_403"}
            assert "bodySha256" not in prior and "readReceiptSha256" not in prior, "Failed handshake has no response body receipt"
        validate_read_receipt(followup)
        receipt_key = "readReceiptSha256" if "readReceiptSha256" in followup else "bodySha256"
        refs(followup["sourceIds"])
        for sid in followup["sourceIds"]:
            source = sources[sid]
            validate_read_receipt(source)
            assert source["originalUrl"] == followup["url"] and source["retrievedUrl"] == followup["retrievedUrl"], "Unit follow-up must bind its own original and actual URL"
            assert source.get(receipt_key) == followup[receipt_key] and source["checkedAt"] == followup["checkedAt"], "Unit follow-up must retain its actual receipt and date"
            if provider_id := source.get("providedBySourceId"):
                requested_url = source.get("requestedUrl", source["retrievedUrl"])
                assert provider_id in sources and requested_url in sources[provider_id]["discoveredLinks"], "Unit URL must be supplied by its parent"
                if requested_url.rstrip("/") != source["retrievedUrl"].rstrip("/"):
                    origin = urlsplit(requested_url)
                    destination = urlsplit(source["retrievedUrl"])
                    assert (
                        source.get("navigationKind") == "reader_reported_redirect"
                        and source.get("receiptScope") == "single_page_response"
                        and origin.scheme == destination.scheme == "https"
                        and origin.netloc == destination.netloc
                    ), "A changed path needs an observed same-origin redirect"
        chain = followup.get("unitNavigationChain", [])
        if chain:
            assert sources[chain[0]["sourceId"]]["originalUrl"] == followup["url"]
            for index, hop in enumerate(chain):
                stub = sources[hop["sourceId"]]
                assert stub["evidenceLevel"] == "official_navigation_stub_read"
                validate_read_receipt(stub)
                assert hop["declaredTarget"] == stub["declaredTarget"] and hop["declaredTarget"] in stub["discoveredLinks"], "Unit refresh must use the page's actual declared target"
                assert urljoin(stub["retrievedUrl"], hop["suppliedHref"]) == hop["declaredTarget"]
                final_source = sources[followup["sourceIds"][0]]
                next_original = sources[chain[index+1]["sourceId"]]["originalUrl"] if index+1 < len(chain) else final_source.get("requestedUrl", followup["retrievedUrl"])
                assert hop["declaredTarget"] == next_original, "Unit refresh chain must retain every supplied hop"
        for entry in followup["nextEntries"]:
            assert entry["bodyStatus"] in {"not_read", "body_read"} and entry["availability"] == entry["supervisionEligibility"] == "unknown"
            assert any(entry["url"] in sources[sid]["discoveredLinks"] for sid in followup["sourceIds"]), "Next entry must be provided by the actual unit body"
            if area := entry.get("academicAreaName"):
                assert followup["bodyScope"] == "shared_academic_areas"
                assert {"name": area, "url": entry["url"]} in sources[followup["sourceIds"][0]]["academicAreaFacultyLinks"], "Faculty links must match their own academic areas"
            if entry["bodyStatus"] == "body_read":
                refs(entry["sourceIds"])
                for sid in entry["sourceIds"]:
                    validate_read_receipt(sources[sid])
                    assert sources[sid].get("originalUrl", sources[sid]["url"]) == entry["url"]
                    if "checkedAt" in entry:
                        assert entry["checkedAt"] == sources[sid]["checkedAt"], "Reused body must retain its own original verification date"
                if entry.get("directoryId"):
                    directory = next(d for d in catalog["directories"] if d["id"] == entry["directoryId"])
                    assert directory["sourceIds"] == entry["sourceIds"] and directory["url"] == entry["url"]
                if entry.get("contentScope") == "embedded_directory_shell":
                    failure = entry["embeddedRead"]
                    assert failure["bodyStatus"] == "read_failed" and failure["namesRead"] == 0 and failure["failureKind"] == "redirect_limit_exceeded"
                    assert any(failure["url"] in sources[sid]["discoveredLinks"] for sid in entry["sourceIds"])
    parents = {u["id"]: u for overview in maps for u in overview["units"]}
    for document in catalog.get("academicChildDocuments", []):
        parent = parents[document["parentUnitId"]]
        child = next(child for child in parent["children"] if child["url"] == document["childUrl"])
        source = sources[document["sourceId"]]
        validate_read_receipt(source)
        assert source["evidenceLevel"] == "official_scoped_body_read"
        assert source["url"] == source["originalUrl"] == source["retrievedUrl"]
        assert source["url"] != child["url"], "A related page must keep its own URL and body receipt"
        if "providedBySourceId" in document:
            provider_id = document["providedBySourceId"]
            assert source["url"] in sources[provider_id]["discoveredLinks"]
            assert any(provider_id in followup["sourceIds"] and followup["url"] == child["url"]
                       for followup in catalog["academicEntryFollowups"]) or any(
                           old["sourceId"] == provider_id and old["childUrl"] == child["url"]
                           and old["parentUnitId"] == parent["id"]
                           for old in catalog["academicChildDocuments"])
        else:
            assert urlsplit(source["url"]).netloc == urlsplit(child["url"]).netloc
        if "bodySha256" in source:
            assert child.get("bodySha256") != source["bodySha256"], "Do not substitute the separate document for the unit root"
        if document.get("items"):
            kind = document["itemKind"]
            assert kind in {"research_centres", "research_themes"}
            names = [item["observedLabel"] for item in document["items"]]
            assert len(names) == len(set(names)) and all(names)
            for item in document["items"]:
                assert item["label"]
                if item["url"] is not None:
                    assert kind == "research_centres" and item["url"] in source["discoveredLinks"]
        for entry in document["nextEntries"]:
            assert entry["url"] in source["discoveredLinks"]
            assert entry["bodyStatus"] == "not_read"
            assert entry["availability"] == entry["supervisionEligibility"] == "unknown"
    for note in catalog.get("academicUnitNotes", []):
        parent = parents[note["parentUnitId"]]
        assert any(child["name"] == note["childName"] and child["url"] is None for child in parent["children"]), "A dated unit note must bind its original unlinked child; do not invent a homepage"
        refs(note["sourceIds"])
        assert all(sources[sid]["unitName"] == note["childName"] for sid in note["sourceIds"])
        established = sources[note["establishmentSourceId"]]
        announced = sources[note["announcementSourceId"]]
        assert note["establishmentSourceId"] in note["sourceIds"] and note["announcementSourceId"] in note["sourceIds"]
        assert note["establishedEffectiveAt"] == established["establishedEffectiveAt"]
        assert note["publishedAt"] == announced["publishedAt"]
        assert note["announcedProgrammes"] == announced["announcedProgrammes"], "Announcement must retain its own degrees and years without inventing MPhil or open admissions"
        assert note["organizationComplete"] is note["facultyComplete"] is False
        assert note["availability"] == note["supervisionEligibility"] == "unknown"
    unit_ids = set()
    for overview in maps:
        assert overview["coverageComplete"] is False
        refs(overview["sourceIds"])
        for reference in overview.get("institutionalReferences", []):
            assert reference["universityId"] == overview["universityId"], "Institutional scope must retain its university"
            assert reference["kind"] in {"mixed_academic_index", "quality_manual_introduction", "historical_annual_report", "historical_admissions_handbook"}
            assert reference["organizationComplete"] is reference["facultyComplete"] is False
            assert reference["summary"] and reference["caution"] and reference["entryNote"]
            refs([reference["sourceId"]])
            source = sources[reference["sourceId"]]
            assert source["checkedAt"] == reference["checkedAt"]
            if reference["kind"] == "historical_annual_report":
                assert source["readMethod"] == "web_reader" and "readReceiptSha256" in source
                assert source["evidenceLevel"] == "official_scoped_body_read" and not reference["entries"]
                assert re.fullmatch(r"\d{4}/\d{2}", source["academicYear"])
            elif reference["kind"] == "historical_admissions_handbook":
                assert source["readMethod"] == "web_reader" and source["evidenceLevel"] == "official_scoped_body_read"
                assert re.fullmatch(r"\d{4}-\d{2}", source["publishedMonth"])
            else:
                assert source["readMethod"] == "anonymous_HTTP"
            validate_read_receipt(source)
            seen_entries = set()
            for entry in reference["entries"]:
                assert entry["url"] in source["discoveredLinks"], "Institutional entry must be provided by its own source"
                assert entry["url"] not in seen_entries
                seen_entries.add(entry["url"])
                assert entry["bodyStatus"] == "not_read", "A supplied link is not a body-read receipt"
                assert entry["supervisionEligibility"] == entry["availability"] == "unknown"
                allowed = {"department", "division"} if reference["kind"] in {"mixed_academic_index", "historical_admissions_handbook"} else {"manual_chapter"}
                assert entry["kind"] in allowed, "Do not mix facilities, campuses or manual chapters with departments"
        review = overview["listReview"]
        refs(review["sourceIds"])
        assert review["universityId"] == overview["universityId"]
        assert isinstance(review["summary"], str) and review["summary"].strip()
        assert review["status"] in {"central_list_matched", "research_degree_list_matched"}
        academic_ids = set(review["academicUnitIds"])
        support_ids = set(review["supportUnitIds"])
        assert len(academic_ids) == len(review["academicUnitIds"]) == review["academicUnitsListed"]
        assert not academic_ids & support_ids
        assert academic_ids | support_ids == {u["id"] for u in overview["units"]}, "Every listed unit needs a scoped classification"
        assert support_ids == {u["id"] for u in overview["units"] if u["kind"] in {"graduate_school", "undergraduate_college"}}
        assert review["departmentInventoryStatus"] == review["facultyInventoryStatus"] == "pending"
        assert review["wholeUniversityHierarchyComplete"] is False, "A matched top-level list does not finish departments or teachers"
        if central_list := overview.get("centralListReview"):
            refs(central_list["sourceIds"])
            for sid in central_list["sourceIds"]:
                assert sources[sid]["checkedAt"] == central_list["checkedAt"]
            units = {unit["id"]: unit for unit in overview["units"]}
            listed_ids = {entry["unitId"] for entry in central_list["entries"]}
            additional_ids = set(central_list["additionalResearchUnitIds"])
            assert len(listed_ids) == len(central_list["entries"])
            assert not listed_ids & additional_ids and listed_ids | additional_ids == units.keys()
            for entry in central_list["entries"]:
                unit = units[entry["unitId"]]
                assert entry["name"] == unit["name"]
                listed_departments = {department["name"] for department in entry["departments"]}
                assert len(listed_departments) == len(entry["departments"])
                assert listed_departments <= {child["name"] for child in unit["children"]}
            for entry in central_list["relatedEntries"]:
                assert entry["parent"] in {unit["name"] for unit in units.values()}
                assert entry["name"] not in {child["name"] for unit in units.values() for child in unit["children"]}
        for count in overview["reportedCounts"]:
            assert count["label"] and type(count["value"]) is int and count["value"] > 0
        for unit in overview["units"]:
            assert unit["id"] not in unit_ids and unit["name"] != "Read more"
            unit_ids.add(unit["id"])
            assert unit["teacherProfilesTotal"] is None, "Unknown school headcount is not zero or available places"
            assert unit["entryBodyStatus"] in {"body_read", "not_read", "access_failed"}
            if unit["entryBodyStatus"] == "body_read":
                refs(unit["sourceIds"])
                assert unit["readMethod"] in {"anonymous_HTTP", "web_reader"}
            if "childInventoryReview" in unit:
                child_review = unit["childInventoryReview"]
                refs(child_review["sourceIds"])
                assert child_review["status"] == "observed_parent_list_matched" and child_review["facultyComplete"] is False
                assert child_review["observedChildren"] == len(unit["children"])
                assert len({child["name"] for child in unit["children"]}) == len(unit["children"])
                for child in unit["children"]:
                    refs(child["sourceIds"])
                    assert child["supervisionEligibility"] == child["availability"] == "unknown"
                    assert any(child["url"] in sources[sid].get("discoveredLinks", []) for sid in child["sourceIds"]), "Child navigation must come from its actual parent evidence"
                    if child["kind"] == "affiliated_school":
                        assert child["relationship"] == "affiliated_school", "An affiliated School is not a direct department"
                for entry in unit.get("relatedTeachingEntries", []):
                    assert any(entry["url"] in sources[sid].get("discoveredLinks", []) for sid in child_review["sourceIds"])
            if "organizationReview" in unit:
                org = unit["organizationReview"]
                if "sourceAcademicYear" in org:
                    assert re.fullmatch(r"\d{4}/\d{2}", org["sourceAcademicYear"])
                    refs(org["datedSourceIds"])
                    assert org["datedSourceIds"] and set(org["datedSourceIds"]) <= set(org["sourceIds"])
                    assert all(sources[sid].get("academicYear") == org["sourceAcademicYear"] for sid in org["datedSourceIds"]), "Dated organization scope must retain its own source academic year"
                refs(org["sourceIds"])
                assert org["status"] in {"not_listed_in_reviewed_pages", "listed_children_matched", "conflicting_scopes", "components_only", "unitary_faculty_department", "unitary_faculty"}
                assert org["organizationComplete"] is org["facultyComplete"] is False, "A scoped structure review cannot finish the university or teacher census"
                if org["status"] in {"unitary_faculty_department", "unitary_faculty"}:
                    refs(org["modelSourceIds"])
                    assert set(org["modelSourceIds"]) <= set(org["sourceIds"])
                    assert org["modelSourceIds"] and all(sources[sid].get("declaredOrganizationModel") == org["status"] for sid in org["modelSourceIds"]), "Unitary model requires its own explicit official source"
                    if org["status"] == "unitary_faculty":
                        assert org["modelScope"] == "faculty_administration"
                        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", org["effectiveFrom"])
                        assert all(sources[sid].get("declaredEffectiveFrom") == org["effectiveFrom"] and sources[sid].get("declaredModelScope") == org["modelScope"] for sid in org["modelSourceIds"]), "Dated administrative model must retain its own effective date and scope"
                if "listedChildren" in org:
                    assert org["listedChildren"] == len(unit["children"])
                navigation_kinds = {"research_fields": {"research_field"}, "academic_subjects": {"academic_subject"}, "research_degree_navigation": {"research_degree_navigation"}, "teaching_support": {"teaching_support"}, "administrative_support": {"administrative_support"}, "college_components": {"college_component"},
                    "academic_subunits": {"department", "division", "centre", "unit", "department_or_programme"},
                    "related_academic_units": {"other_academic_unit", "institute", "teaching_unit", "centre", "division", "teaching_support", "research_field"},
                    "research_organizations": {"centre", "research_lab", "institute"}}
                for group in unit.get("relatedNavigationGroups", []):
                    assert group["kind"] in navigation_kinds and group["title"] and group["note"]
                    if group["kind"] == "academic_subunits":
                        assert group["parentUnitName"] in {child["name"] for child in unit["children"]}, "Nested academic units need their actual listed parent"
                    else:
                        assert not group.get("parentUnitName"), "A parent binding requires explicit nested classification"
                    refs(group["sourceIds"])
                    for entry in group["entries"]:
                        refs(entry["sourceIds"])
                        assert set(entry["sourceIds"]) <= set(group["sourceIds"])
                        assert entry["kind"] in navigation_kinds[group["kind"]]
                        if "offeredDegrees" in entry:
                            assert group["kind"] == "research_degree_navigation"
                            assert entry["offeredDegrees"] and set(entry["offeredDegrees"]) <= {"MPhil", "PhD"}
                            assert any({"name": entry["observedName"], "degrees": entry["offeredDegrees"]} in sources[sid].get("listedResearchDegrees", []) for sid in entry["sourceIds"]), "Degree navigation must retain its own observed degree kinds"
                        if group["kind"] == "academic_subunits":
                            assert any({"collegeUnitId": unit["id"], "parentUnitName": group["parentUnitName"]} in sources[sid].get("academicParentBindings", []) for sid in entry["sourceIds"]), "Nested source must belong to this actual parent"
                            named_lists = [sources[sid] for sid in entry["sourceIds"] if "observedDepartmentCards" in sources[sid]]
                            if named_lists:
                                assert any({"name": entry["observedName"], "url": entry["url"]} in source["observedDepartmentCards"] for source in named_lists), "Named department entrance must retain its observed name and URL pairing"
                        assert entry["entryBodyStatus"] in {"not_read", "body_read"}
                        assert entry["supervisionEligibility"] == entry["availability"] == "unknown"
                        if entry["entryBodyStatus"] == "body_read":
                            assert entry.get("readMethod") in {"anonymous_HTTP", "web_reader"}
                            validate_read_receipt(entry)
                            receipt_key = "readReceiptSha256" if "readReceiptSha256" in entry else "bodySha256"
                            assert (entry["readMethod"] == "web_reader") == (receipt_key == "readReceiptSha256"), "Web text and HTTP bytes need different receipt kinds"
                            assert any(sources[sid].get(receipt_key) == entry[receipt_key]
                                and sources[sid].get("readMethod") == entry["readMethod"]
                                and sources[sid]["url"] == entry.get("retrievedUrl")
                                and entry["url"] in {sources[sid]["url"], sources[sid].get("originalUrl")}
                                for sid in entry["sourceIds"]), "Read unit entry needs its own exact target body, not its parent receipt"
                        if entry["url"] is not None:
                            assert any(entry["url"] in sources[sid].get("discoveredLinks", []) for sid in entry["sourceIds"])
                        else:
                            assert any(entry["observedName"] in sources[sid].get("listedNames", []) for sid in entry["sourceIds"]), "An unlinked name still needs actual parent evidence"
                for child in unit["children"]:
                    refs(child["inventorySourceIds"])
                    if proof := child.get("organizationEvidence"):
                        refs([proof["sourceId"]])
                        source = sources[proof["sourceId"]]
                        validate_read_receipt(source)
                        assert child["name"] in source.get("listedNames", [])
                        assert child["url"] is None and proof["label"] and proof["note"]
                    assert child["supervisionEligibility"] == child["availability"] == "unknown"
                    if "inventoryListing" in child:
                        listing = child["inventoryListing"]
                        assert listing["sourceIds"] == child["inventorySourceIds"]
                        assert any(listing["name"] in sources[sid].get("listedNames", []) for sid in listing["sourceIds"]), "Current list name needs parent evidence"
                        if listing["url"] is not None:
                            assert any(listing["url"] in sources[sid].get("discoveredLinks", []) for sid in listing["sourceIds"]), "Current list address needs parent evidence"
                        # Original URL/read receipt stays separate from a newly provided list entry.
                        continue
                    if "listedUrl" in child:
                        assert child["listedUrl"].rstrip("/") == child["url"].rstrip("/"), "List spelling must retain the original navigation"
                    if child["url"] is not None:
                        assert any(child.get("listedUrl", child["url"]) in sources[sid].get("discoveredLinks", []) for sid in child["inventorySourceIds"])
                    else:
                        assert any(child["observedName"] in sources[sid].get("listedNames", []) for sid in child["inventorySourceIds"])
            for navigation in unit.get("reviewedNavigation", []):
                assert navigation["label"] and navigation["scope"]
                assert navigation["kind"] in {"training_scope", "research_directory", "college_scope", "document_entry", "research_admission_notice", "staff_directory"}
                sid = navigation["sourceId"]
                assert sid in unit["organizationReview"]["sourceIds"], "Reviewed action must retain its actual scope source"
                source = sources[sid]
                assert source["url"].startswith("https://")
                assert (source["readMethod"] == "anonymous_HTTP" or
                        (source["readMethod"] == "web_reader" and "readReceiptSha256" in source
                         and source["evidenceLevel"] == "official_scoped_body_read"))
                validate_read_receipt(source)
            for child in unit["children"]:
                for extra in child.get("providedEntries", []):
                    assert extra["bodyStatus"] == "not_read", "Supplied entry is not a body-read receipt"
                    assert extra["availability"] == extra["supervisionEligibility"] == "unknown"
                    assert extra["url"].startswith("https://")
                    assert any(extra["url"] in sources[sid].get("discoveredLinks", []) for sid in extra["sourceIds"]), "Extra college entry not supplied by its source"
            for entry in unit["staffEntries"]:
                assert entry["enumerationComplete"] is False and entry["teacherProfilesTotal"] is None
                assert isinstance(entry.get("profileLeads"), list), "Staff navigation needs an explicit observed-lead list; unknown totals remain unknown"
                if entry["entryBodyStatus"] == "body_read":
                    refs(entry["sourceIds"])
                leads = entry["profileLeads"]
                assert len({lead["url"] for lead in leads}) == len(leads)
                page_ids = entry.get("pageSourceIds")
                if page_ids is not None:
                    assert entry["entryBodyStatus"] == "body_read" and entry["scopeNote"]
                    assert page_ids and len(page_ids) == len(set(page_ids))
                    assert set(page_ids) <= set(entry["sourceIds"])
                    pages = [sources[sid] for sid in page_ids]
                    assert pages[0]["url"] == entry["url"]
                    for page in pages:
                        assert page["evidenceLevel"] == "official_scoped_body_read"
                        assert page["readMethod"] == "anonymous_HTTP" and re.fullmatch("[a-f0-9]{64}", page["bodySha256"])
                    for left, right in zip(pages, pages[1:]):
                        assert right["url"] in left["discoveredLinks"], "Roster pagination must come from the previous page"
                    sources_by_page = {page["url"]: page for page in pages}
                else:
                    sources_by_page = {}
                for lead in leads:
                    assert lead["directoryLabel"]
                    if page_ids is not None:
                        assert lead["observedOn"] in sources_by_page
                        assert lead["url"] in sources_by_page[lead["observedOn"]]["discoveredLinks"], "Profile must be supplied by its own roster page"
                    else:
                        assert lead["observedOn"] == entry["url"]
                    assert lead["profileBodyStatus"] in {"not_read", "body_read", "access_failed"} and lead["supervisionEligibility"] == lead["availability"] == "unknown"
                    if lead["profileBodyStatus"] == "body_read":
                        validate_read_receipt(lead)
                    if lead.get("facultyId"):
                        assert lead["facultyId"] in faculty_ids
                        assert lead["researchReviewStatus"] == "research_excerpt_and_directory_role_reviewed"
                    assert any(lead["url"] in sources[sid].get("discoveredLinks", []) for sid in entry["sourceIds"])
            for child in unit["children"]:
                if child.get("bodySha256") == "d02032286070b4dd9d8fbd985a7bdca8af8edf52b89ff177db3bfcb2c8a9c43d":
                    assert child["entryBodyStatus"] == "access_failed" and child.get("responseKind") == "access_challenge", "HTTP200 access checks must stay unread"
                assert child["teacherProfilesTotal"] is None and child["teacherReviewStatus"] == "pending"
                assert child["entryBodyStatus"] in {"not_read", "body_read", "access_failed"}
                if child["entryBodyStatus"] == "body_read":
                    assert re.fullmatch("[a-f0-9]{64}", child["bodySha256"])
                    if child["retrievedUrl"].startswith("https://"):
                        refs(child["sourceIds"])
                for route in child.get("staffRoutes", []):
                    assert route["completeFacultyEnumeration"] is False
                    if route["bodyStatus"] == "body_read" and route.get("retrievedUrl", "").startswith("https://"):
                        refs(route["sourceIds"])
    counts = {"universities": len(unis), "programs": len(catalog["programs"]), "faculty": len(catalog["faculty"]), "sources": len(sources),
        "funding": len(catalog["funding"]), "degreeRoutes": sum(len(application_degrees(catalog, p)) for p in catalog["programs"]),
        "facultyByUniversity": dict(Counter(f["universityId"] for f in catalog["faculty"])),
        "unknownRecruitment": sum(f["availability"]["state"] == "unknown" for f in catalog["faculty"]),
        "dateOnlyDeadlines": sum(d["at"] is None for p in catalog["programs"] for d in p["deadlines"]),
        "programsWithRequirements": sum(bool(p.get("requirements")) for p in catalog["programs"]),
        "requirementItems": sum(len(p.get("requirements", [])) for p in catalog["programs"]),
        "programsWithFinances": sum(bool(p.get("finances")) for p in catalog["programs"]),
        "financeItems": len(finance_ids), "officialDirectories": len(directory_ids),
        "directoriesByUniversity": dict(Counter(d["universityId"] for d in catalog.get("directories", []))),
        "academicUnitRows": len(unit_ids),
        "listedChildUnits": sum(len(u["children"]) for m in maps for u in m["units"])}
    assert set(counts["facultyByUniversity"]) == unis
    return {"status": "passed", "checkedDate": CHECKED, "counts": counts,
        "assertions": ["seven institution identities stay separate", "all claims retain source references", "no invented clock for date-only deadlines", "HKU regular and CityU CS contact remain unknown", "past early round retained", "faculty topics use exact aliases only", "dated advert is not confirmed capacity", "HKPFS is PhD-only and does not cross to SZ/GZ"]}


def asset_versioned_html(html, assets):
    for name, content in assets.items():
        digest = hashlib.sha256(content).hexdigest()[:16]
        pattern = r'((?:src|href)=")' + re.escape(name) + r'(?:\?v=[a-f0-9]+)?"'
        html, count = re.subn(pattern, lambda match, name=name, digest=digest: match[1] + name + '?v=' + digest + '"', html)
        assert count == 1, f"Expected one local page asset: {name}"
    return html


def startup_project_html(catalog):
    groups = []
    for school in catalog["universities"]:
        projects = []
        for project in catalog["programs"]:
            if project["universityId"] != school["id"]:
                continue
            url = project["entryUrl"]
            assert url.startswith("https://")
            cycle = "入学轮次待核" if project.get("cycleVerified") is False else project["cycle"]
            projects.append(
                '<li><a target="_blank" rel="noopener noreferrer" data-project-id="'
                + escape(project["id"], quote=True) + '" href="' + escape(url, quote=True) + '">'
                + escape(project["name"]) + ' ↗</a><small>'
                + escape(" / ".join(application_degrees(catalog, project)) + " · " + cycle) + '</small></li>'
            )
        groups.append('<details><summary>' + escape(school["short"])
                      + '</summary><ul>' + "".join(projects) + '</ul></details>')
    return (
        '<section id="startup-projects" class="startup-projects" aria-labelledby="startup-project-title">'
        '<h2 id="startup-project-title">按学校查看项目官网</h2>'
        '<p>选择学校，先查看学位、材料和申请时间。</p>'
        '<form id="startup-search" hidden>'
        '<label for="startup-research-query">按姓名或研究关键词找老师</label>'
        '<input id="startup-research-query" type="search" maxlength="160" placeholder="例如：机器人、APOE4">'
        '<button class="button secondary" type="submit">搜索</button>'
        '<p id="startup-search-status" role="status"></p><ul id="startup-search-results"></ul>'
        '<button id="startup-search-more" class="button secondary" type="button" hidden>显示更多</button>'
        '</form>'
        '<div class="startup-school-grid">' + "".join(groups) + '</div>'
        '<a href="./index.html#explore">重新载入完整页面</a></section>'
    )


def browser_catalog(catalog):
    """Keep applicant-facing evidence and the hashes used to match shared school entries."""
    referenced = set()

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key != "discoveredLinks":
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, str):
            referenced.add(value)

    collect(catalog)
    shared_school_sources = {
        source_id
        for school in catalog["academicCoverage"]
        for unit in school["units"]
        for child in unit.get("children", [])
        if child.get("kind") == "school" and child.get("entryBodyStatus") == "body_read" and child.get("bodySha256")
        for source_id in child.get("sourceIds", [])
    }
    retained_source_hashes = shared_school_sources | {
        source["navigationEvidence"]["sourceId"]
        for source in catalog["sources"]
        if source.get("navigationEvidence")
    }
    sources = []
    for source in catalog["sources"]:
        record = {key: value for key, value in source.items() if key != "readReceiptSha256"}
        if source["id"] not in retained_source_hashes and not source["url"].startswith("http://"):
            record.pop("bodySha256", None)
        if "discoveredLinks" in source:
            record["discoveredLinks"] = [url for url in source["discoveredLinks"] if url in referenced]
        sources.append(record)
    return {**catalog, "sources": sources}


def browser_catalog_script(catalog):
    """Share repeated string values without changing any browser record or evidence."""
    counts = Counter()

    def count_strings(value):
        if isinstance(value, str):
            counts[value] += 1
        elif isinstance(value, list):
            for item in value:
                count_strings(item)
        elif isinstance(value, dict):
            for item in value.values():
                count_strings(item)

    count_strings(catalog)
    strings = [value for value, count in counts.items()
               if count > 1 and len(value.encode("utf-8")) > 14]
    indices = {value: index for index, value in enumerate(strings)}

    def encode(value):
        if isinstance(value, str) and value in indices:
            return "s[" + str(indices[value]) + "]"
        if isinstance(value, list):
            return "[" + ",".join(encode(item) for item in value) + "]"
        if isinstance(value, dict):
            return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + encode(item)
                                  for key, item in value.items()) + "}"
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    return ("window.APP_CATALOG = (() => {const s="
            + json.dumps(strings, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + ";return " + encode(catalog) + ";})();\n")


def school_catalog_scripts(catalog, index_js):
    """Transport independent school records while restoring their original order."""
    fields = ("faculty", "directories", "academicCoverage", "sources")
    school_ids = [school["id"] for school in catalog["universities"]]
    parts = {school: {field: [] for field in fields} for school in school_ids}
    parts["shared"] = {field: [] for field in fields}
    source_ids = {source["id"] for source in catalog["sources"]}
    owners = {}

    def collect(value, school):
        if isinstance(value, str) and value in source_ids:
            schools = owners.setdefault(value, set())
            changed = school not in schools
            schools.add(school)
            return changed
        elif isinstance(value, dict):
            return sum(collect(item, school) for item in value.values()) > 0
        elif isinstance(value, list):
            return sum(collect(item, school) for item in value) > 0
        return False

    for field in fields[:-1]:
        for index, record in enumerate(catalog[field]):
            school = record["universityId"]
            parts[school][field].append([index, record])
            collect(record, school)
    base = {key: value for key, value in catalog.items() if key not in fields}
    collect(base, "base")
    # Each independently loaded school needs the complete source closure, including
    # a linked source's own parent. Shared references may occur in several files.
    for _ in range(len(catalog["sources"])):
        changed = False
        for source in catalog["sources"]:
            for school in list(owners.get(source["id"], set())):
                changed |= collect(source, school)
        if not changed:
            break
    base["sources"] = []
    for index, source in enumerate(catalog["sources"]):
        schools = owners.get(source["id"], {"shared"})
        if "base" in schools:
            base["sources"].append([index, source])
        for school in schools - {"base"}:
            parts[school]["sources"].append([index, source])
    result = {}
    manifest = []
    for school, records in parts.items():
        payload = {"snapshotId": catalog["snapshotId"], "key": school, "records": records}
        content = browser_catalog_script(payload).replace("window.APP_CATALOG =", "window.APP_CATALOG_PARTS.push(", 1).rstrip()
        content = content[:-1] + ");\n"
        name = "catalog-" + school + ".js"
        result[name] = content
        manifest.append({"key": school, "url": name + "?v=" + hashlib.sha256(content.encode()).hexdigest()[:16]})
    index_parts = {}
    for school in catalog["universities"]:
        key = school["id"]
        rows = [[person["name"], person["universityId"], person["profileUrl"],
                 person["researchKeywords"], person["id"]] for person in catalog["faculty"]
                if person["universityId"] == key]
        payload = {"snapshotId": catalog["snapshotId"], "faculty": rows}
        name = f"faculty-index-{key}.js"
        source = f"window.APP_FACULTY_INDEX_PARTS.set({json.dumps(key)}," + json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + ");\n"
        result[name] = source
        index_parts[key] = name + "?v=" + hashlib.sha256(source.encode()).hexdigest()[:16]
    result["catalog-loader.js"] = (ROOT / "scripts/catalog-loader.js").read_text(encoding="utf-8").replace(
        "/* CATALOG_BASE */", browser_catalog_script(base).removeprefix("window.APP_CATALOG = ").strip().removesuffix(";")
    ).replace("/* CATALOG_MANIFEST */", json.dumps(manifest, separators=(",", ":"))).replace(
        "/* FACULTY_INDEX_URL */", json.dumps("faculty-index.js?v=" + hashlib.sha256(index_js.encode()).hexdigest()[:16])
    ).replace("/* FACULTY_INDEX_PART_URLS */", json.dumps(index_parts, separators=(",", ":")))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog = build_catalog()
    identity = hashlib.sha256(json.dumps(catalog,ensure_ascii=False,sort_keys=True,separators=(",", ":"),allow_nan=False).encode("utf-8")).hexdigest()
    catalog["snapshotId"] = "sha256:" + identity
    quality = validate(catalog)
    encoded = json.dumps(catalog, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    js = browser_catalog_script(browser_catalog(catalog))
    search_index = {
        "snapshotId": catalog["snapshotId"],
        "schools": {school["id"]: school["short"] for school in catalog["universities"]},
        "faculty": [[person["name"], person["universityId"], person["profileUrl"],
                     person["researchKeywords"], person["id"]] for person in catalog["faculty"]],
    }
    index_js = "window.APP_FACULTY_INDEX = " + json.dumps(
        search_index, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ) + ";\n"
    school_scripts = school_catalog_scripts(browser_catalog(catalog), index_js)
    outputs = {ROOT / "data/catalog.json": encoded, ROOT / "dist/catalog.js": js,
               ROOT / "docs/catalog.js": js,
               ROOT / "dist/faculty-index.js": index_js,
               ROOT / "data/coverage.json": json.dumps(quality, ensure_ascii=False, indent=2) + "\n",
               ROOT / "data/snapshots" / (identity + ".json"): encoded}
    assets = {name: (js.encode("utf-8") if name == "catalog.js" else (ROOT / "dist" / name).read_text(encoding="utf-8").encode("utf-8"))
              for name in ("catalog.js", "logic.js", "app.js", "styles.css", "discovery.css", "startup-search.js",
                           "planner.js", "planner.css", "compare.js", "compare.css", "workspace.css")}
    outputs[ROOT / "docs/faculty-index.js"] = index_js
    assets.pop("catalog.js")
    assets["catalog-loader.js"] = school_scripts["catalog-loader.js"].encode("utf-8")
    for name, content in school_scripts.items():
        outputs[ROOT / "dist" / name] = content
        outputs[ROOT / "docs" / name] = content
    index = ROOT / "dist/index.html"
    html = index.read_text(encoding="utf-8")
    html, count = re.subn(
        r"<!-- STARTUP_PROJECTS_START -->.*?<!-- STARTUP_PROJECTS_END -->",
        "<!-- STARTUP_PROJECTS_START -->\n" + startup_project_html(catalog)
        + "\n<!-- STARTUP_PROJECTS_END -->", html, flags=re.S,
    )
    assert count == 1
    size = (f"{len(catalog['universities'])} 所学校 · {len(catalog['programs'])} 个项目 · "
            f"{len(catalog['faculty']):,} 位导师")
    html, count = re.subn(r'(?<=id="catalog-size">)[^<]+', size, html)
    assert count == 1
    outputs[index] = asset_versioned_html(html, assets)
    # GitHub Pages serves this generated mirror; --check prevents it drifting from the offline page.
    outputs.update({ROOT / "docs" / name: content.decode("utf-8") for name, content in assets.items()})
    outputs[ROOT / "docs/index.html"] = outputs[index]
    outputs[ROOT / "docs/.nojekyll"] = ""
    for path, content in outputs.items():
        if args.check:
            assert path.read_text(encoding="utf-8") == content, f"Stale generated catalog: {path.name}"
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.parent.name == "snapshots" and path.exists():
                assert path.read_text(encoding="utf-8") == content, "Existing source snapshot must not be replaced"
            path.write_text(content, encoding="utf-8", newline="\n")
    print(json.dumps(quality, ensure_ascii=False))


if __name__ == "__main__":
    main()
