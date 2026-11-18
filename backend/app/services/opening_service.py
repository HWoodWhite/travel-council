"""Conservative, deterministic parsing; unsupported/holiday overrides stay unknown.

Never asks a language model to manufacture opening facts.
"""
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from ..schemas.planning_data import OpeningAssessment


DAY = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
WEEK = r"(?:周|星期)([一二三四五六日天])(?:[至到-](?:周|星期)?([一二三四五六日天]))?"
WEEK_LIST = rf"{WEEK}(?:\s*[,，、]\s*{WEEK})*"
TIME = r"([0-2]?\d:[0-5]\d)\s*[-–—至]\s*([0-2]?\d:[0-5]\d)"
EXCEPTIONS = ("节假日", "法定", "临时", "另行", "以公告", "官方通知", "元旦", "春节", "清明", "劳动节", "端午", "中秋", "国庆")
DATE_SPAN = r"(?<!\d)(\d{1,2})(?:月|[-/])(\d{1,2})日?\s*(?:至|到|[-–—])\s*(\d{1,2})(?:月|[-/])(\d{1,2})日?"
MONTH_SPAN = r"(\d{1,2})月\s*(?:至|到|[-–—])\s*(\d{1,2})月"


def _season_for_date(text, day):
    """Parse bounded date/month sections, never combine windows across seasons."""
    pattern = re.compile(rf"{DATE_SPAN}|{MONTH_SPAN}(?:\s*[,，、]\s*{MONTH_SPAN})*")
    matches = list(pattern.finditer(text))
    if not matches:
        if re.search(r"\d月|\d日|(?<![:\d])\d{1,2}[/-]\d{1,2}(?![:\d])|旺季|淡季", text):
            raise ValueError("已取得营业原文，但日期格式尚不能确定")
        return text
    baseline = text[:matches[0].start()].strip(" ：:;；\n")
    if baseline and not re.search(WEEK, baseline):
        raise ValueError("已取得营业原文，但日期规则混合，需核对")
    applicable = []
    for i, match in enumerate(matches):
        raw = match[0]
        spans = []
        dated = re.fullmatch(DATE_SPAN, raw)
        if dated:
            a, b, c, d = map(int, dated.groups())
            date(day.year, a, b); date(day.year, c, d)
            spans.append(((a, b), (c, d), (day.month, day.day)))
        else:
            for m in re.finditer(MONTH_SPAN, raw):
                a, b = map(int, m.groups())
                date(day.year, a, 1); date(day.year, b, 1)
                spans.append((a, b, day.month))
        count = sum(start <= current <= end if start <= end else current >= start or current <= end
                    for start, end, current in spans)
        if count > 1:
            raise ValueError("营业月份范围重叠，需核对")
        if count:
            applicable.append(text[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)].strip(" ;；\n"))
    if not applicable and baseline:
        return baseline
    if len(applicable) != 1:
        raise ValueError("营业日期范围重叠或缺少目标日期，需核对")
    return applicable[0]


def opening_for_date(poi, visit_date, *, today=None):
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    def result(status="unknown", windows=None, last_entry=None, quality="unknown", reason="营业规则不足", exception=False):
        return OpeningAssessment(visit_date=visit_date, status=status, windows=windows, last_entry=last_entry,
                                 quality=quality, reason=reason, exception_review_required=exception)
    review = poi.date_reviews.get(visit_date)
    if review and 0 <= (today - review.evidence.checked_on).days <= 30 and 0 <= (visit_date - review.evidence.checked_on).days <= 30:
        return result("known" if review.windows else "closed", review.windows, review.last_entry, "reviewed", "维护人员按日期核实的单日事实")
    rule = poi.opening
    if rule and rule.valid_from <= today <= rule.valid_until and rule.valid_from <= visit_date <= rule.valid_until:
        windows = rule.exceptions.get(visit_date, rule.weekly.get(visit_date.isoweekday()))
        if windows is not None:
            return result("known" if windows else "closed", windows, rule.last_entry, "reviewed", "人工复核周历/日期例外")
    text = poi.opening_hours_text
    observed_day = (poi.details_observed_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
                    if poi.details_observed_at else None)
    today_text = getattr(poi, "opening_hours_today_text", None)
    uses_today = bool(today_text and observed_day == today == visit_date)
    if uses_today:
        text = today_text
        # Some responses concatenate all seasons in the "today" field. Fall
        # back to the dated source instead of merging contradictory windows.
        windows = sorted(set((m[1].zfill(5), m[2].zfill(5)) for m in re.finditer(TIME, text)))
        if poi.opening_hours_text and any(b > c for (_, b), (c, _) in zip(windows, windows[1:])):
            text, uses_today = poi.opening_hours_text, False
    if not text or not poi.details_observed_at or not 0 <= (today - poi.details_observed_at.astimezone(ZoneInfo("Asia/Shanghai")).date()).days <= 1:
        return result(reason="缺少近期营业原文或已维护日期规则")
    if not today <= visit_date <= today + timedelta(days=30):
        return result(reason="供应商原文只用于近期常规安排；超出30天需复核")
    # Exception wording is not a dated holiday calendar. Do not erase it.
    exception = any(word in text for word in EXCEPTIONS)
    if exception:
        regular = ";".join(part for part in re.split(r"[;；\n]", text)
                           if not any(word in part for word in EXCEPTIONS))
        reference = ""
        if regular.strip():
            assessed = opening_for_date(poi.model_copy(update={"opening_hours_text": regular,
                                                               "opening_hours_today_text": None}), visit_date, today=today)
            if assessed.status == "known":
                reference = "已取得常规营业时段 " + "、".join(a + "–" + b for a, b in assessed.windows) + "；"
        return result(reason=reference + "原文含假日/公告例外，需按具体日期确认，不能视为当日已核实", exception=True)
    if uses_today and text.strip() in {"休息", "关闭", "闭馆", "暂停营业", "不营业"}:
        return result("closed", [], quality="provider_reported", reason="供应商今日营业字段明确关闭")
    # Bare windows are a normal provider format. Accept only complete time
    # lists; do not pull a time out of ambiguous explanatory/exception text.
    if re.fullmatch(rf"\s*{TIME}(?:[\s,，;；、]+{TIME})*\s*", text):
        text = "周一至周日 " + text
    try:
        text = _season_for_date(text, visit_date)
    except ValueError:
        return result(reason="已取得营业原文，但日期区间无效、重叠或尚未覆盖该日期，需核对")
    if not re.search(WEEK, text):
        suffix = r"(?:\s*开放)?(?:\s*(?:最晚(?:进入|入场|入园)|停止(?:入场|入园|检票))\s*[:：]?\s*[0-2]?\d:[0-5]\d)?"
        if re.fullmatch(rf"\s*{TIME}(?:[\s,，;；、]+{TIME})*{suffix}\s*", text):
            text = "周一至周日 " + text
    weekday = visit_date.isoweekday()
    def days(match):
        values = set()
        for item in re.finditer(WEEK, match[0]):
            start, end = DAY[item[1]], DAY[item[2]] if item[2] else DAY[item[1]]
            values.update(range(start, end+1) if start <= end else [*range(start,8), *range(1,end+1)])
        return values
    closed = list(re.finditer(WEEK_LIST + r"\s*(?:全天)?(?:关闭|闭馆|不开放|休息)", text))
    if any(weekday in days(m) for m in closed):
        return result("closed", [], quality="provider_reported", reason="供应商明确周闭馆规则")
    windows = []
    active_blocks = []
    rules = list(re.finditer(WEEK_LIST, text))
    for index, match in enumerate(rules):
        block = text[match.end():rules[index+1].start() if index+1 < len(rules) else len(text)]
        if weekday not in days(match):
            continue
        active_blocks.append(block)
        if any(word in block for word in ("延时", "部分", "预约时段")):
            return result(reason="分区域/延时规则需人工核对")
        for hours in re.finditer(TIME, block):
            start, end = hours[1].zfill(5), hours[2].zfill(5)
            try:
                datetime.strptime(start, "%H:%M"); datetime.strptime(end, "%H:%M")
            except ValueError:
                return result(reason="营业时间格式无效")
            if start >= end:
                return result(reason="跨日开放需人工拆分")
            windows.append((start, end))
    if not windows and re.fullmatch(r"(?:全天|24小时)(?:开放|营业)?", text.strip()):
        windows = [("00:00", "23:59")]
    if not windows:
        return result(reason="无法无歧义提取该星期的开放窗口")
    windows = sorted(set(windows))
    if any(b > c for (_, b), (c, _) in zip(windows, windows[1:])):
        return result(reason="开放窗口重叠")
    last_entries = set()
    active_text = " ".join(active_blocks)
    for pattern in (r"([0-2]?\d:[0-5]\d)\s*停止(?:入场|入园|检票)",
                    r"(?:最晚(?:进入|入场|入园)|停止(?:入场|入园|检票))\s*[:：]?\s*([0-2]?\d:[0-5]\d)"):
        last_entries.update(m[1].zfill(5) for m in re.finditer(pattern, active_text))
    for entry in last_entries:
        try:
            datetime.strptime(entry, "%H:%M")
        except ValueError:
            return result(reason="停止入场时间格式无效")
    if len(last_entries) > 1:
        return result(reason="存在多个停止入场时间，需核对适用场次")
    last = next(iter(last_entries), None)
    reason = "供应商今日营业时间；非实测保证" if uses_today else "供应商常规周历；非实测保证"
    return result("known", windows, last, "provider_reported", reason)
