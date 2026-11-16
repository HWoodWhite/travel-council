"""Conservative, deterministic parsing; unsupported/holiday overrides stay unknown.

Never asks a language model to manufacture opening facts.
"""
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from ..schemas.planning_data import OpeningAssessment


DAY = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
WEEK = r"(?:周|星期)([一二三四五六日天])(?:[至到-](?:周|星期)?([一二三四五六日天]))?"
TIME = r"([0-2]?\d:[0-5]\d)\s*[-–—至]\s*([0-2]?\d:[0-5]\d)"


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
    if not text or not poi.details_observed_at or not 0 <= (today - poi.details_observed_at.astimezone(ZoneInfo("Asia/Shanghai")).date()).days <= 1:
        return result(reason="缺少近期营业原文或已维护日期规则")
    if not today <= visit_date <= today + timedelta(days=30):
        return result(reason="供应商原文只用于近期常规安排；超出30天需复核")
    # Exception wording is not a dated holiday calendar. Do not erase it.
    exception = any(word in text for word in ("节假日", "法定", "临时", "另行", "以公告", "官方通知"))
    if exception:
        return result(reason="原文含假日/公告例外，需按具体日期复核；不将常规周历当成实际日期保证", exception=True)
    # Choose an applicable month/day season only when ALL seasonal blocks parse.
    season = re.compile(r"(\d{1,2})月(\d{1,2})日[至到-](\d{1,2})月(\d{1,2})日")
    matches = list(season.finditer(text))
    if matches:
        selected = []
        for i, match in enumerate(matches):
            a, b, c, d = map(int, match.groups())
            try:
                start, end = (date(visit_date.year, a, b).month, b), (date(visit_date.year, c, d).month, d)
            except ValueError:
                return result(reason="季节日期格式不明确")
            current = (visit_date.month, visit_date.day)
            if (start <= current <= end) if start <= end else (current >= start or current <= end):
                selected.append(text[match.end():matches[i+1].start() if i+1 < len(matches) else len(text)])
        if len(selected) != 1:
            return result(reason="季节规则重叠或缺少适用日期")
        text = selected[0]
    elif re.search(r"\d月|\d日|旺季|淡季", text):
        return result(reason="月份/特殊日期表达未能无歧义解析")
    weekday = visit_date.isoweekday()
    closed = [m for m in re.finditer(WEEK + r"\s*(?:全天)?(?:关闭|闭馆|不开放|休息)", text)]
    def days(match):
        start, end = DAY[match[1]], DAY[match[2]] if match[2] else DAY[match[1]]
        return set(range(start, end+1)) if start <= end else set(range(start,8)) | set(range(1,end+1))
    if any(weekday in days(m) for m in closed):
        return result("closed", [], quality="provider_reported", reason="供应商明确周闭馆规则")
    windows = []
    rules = list(re.finditer(WEEK, text))
    for index, match in enumerate(rules):
        block = text[match.end():rules[index+1].start() if index+1 < len(rules) else len(text)]
        if weekday not in days(match):
            continue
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
    last = re.search(r"([0-2]?\d:[0-5]\d)\s*停止(?:入场|入园|检票)", text)
    if last:
        try:
            datetime.strptime(last[1].zfill(5), "%H:%M")
        except ValueError:
            return result(reason="停止入场时间格式无效")
    return result("known", windows, last[1].zfill(5) if last else None, "provider_reported", "供应商常规周历；非实测保证")
