"""
试卷源抓取模块
支持第一试卷网（shijuan1.com）等站点的分类列表、详情与下载链接解析
"""
import re
from dataclasses import dataclass, asdict
from typing import Optional
import requests
from bs4 import BeautifulSoup

from . import config


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


# 学科 -> shijuan1.com 栏目代码
SUBJECT_CODES = {
    "语文": "yw", "数学": "sx", "英语": "yy", "物理": "wl", "化学": "hx",
    "政治": "zz", "历史": "ls", "地理": "dl", "生物": "sw",
}
# 年级 -> shijuan1.com 年级代码
GRADE_CODES = {
    "小学一年级": "1", "小学二年级": "2", "小学三年级": "3",
    "小学四年级": "4", "小学五年级": "5", "小学六年级": "6",
    "初一": "7", "初二": "8", "初三": "9",
    "高一": "g1", "高二": "g2", "高三": "g3",
}


@dataclass
class PaperItem:
    """试卷条目"""
    title: str
    source: str
    detail_url: str
    download_url: str = ""
    subject: str = ""
    grade: str = ""
    year: str = ""
    format: str = ""
    size: str = ""
    version: str = ""
    description: str = ""

    def to_dict(self):
        return asdict(self)


class PaperSource:
    name = "unknown"
    base_url = ""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def _get(self, url: str, params: dict = None) -> Optional[str]:
        try:
            r = self.session.get(url, params=params, timeout=20)
            r.encoding = r.apparent_encoding or "utf-8"
            if r.status_code == 200:
                return r.text
        except Exception as e:
            print(f"[{self.name}] 请求失败 {url}: {e}")
        return None

    def search(self, keyword: str = "", grade: str = "全部", subject: str = "全部") -> list[PaperItem]:
        raise NotImplementedError

    def resolve_download(self, item: PaperItem) -> str:
        raise NotImplementedError


class ShijuanSource(PaperSource):
    """第一试卷网（shijuan1.com）"""
    name = "第一试卷网"
    base_url = "https://www.shijuan1.com"

    def search(self, keyword: str = "", grade: str = "全部", subject: str = "全部") -> list[PaperItem]:
        """
        列表页 URL: /a/sj<学科代码><年级代码>/
        翻页 URL:   /a/sj<学科代码><年级代码>/list_<listId>_<page>.html
        例：/a/sjsx1/ 数学 一年级
        """
        results: list[PaperItem] = []

        # 决定要抓哪些栏目
        subjects = [subject] if subject != "全部" else list(SUBJECT_CODES.keys())
        grades = [grade] if grade != "全部" else list(GRADE_CODES.keys())

        for subj in subjects:
            subj_code = SUBJECT_CODES.get(subj)
            if not subj_code:
                continue
            for gr in grades:
                gr_code = GRADE_CODES.get(gr)
                if not gr_code:
                    continue
                url = f"{self.base_url}/a/sj{subj_code}{gr_code}/"
                html = self._get(url)
                if not html:
                    continue
                items = self._parse_list(html, default_subject=subj, default_grade=gr)

                # 提取翻页 listId，抓第 2、3 页
                list_id = self._extract_list_id(html)
                if list_id:
                    for page in (2, 3):
                        page_url = f"{self.base_url}/a/sj{subj_code}{gr_code}/list_{list_id}_{page}.html"
                        page_html = self._get(page_url)
                        if page_html:
                            items.extend(self._parse_list(page_html, default_subject=subj, default_grade=gr))

                # 关键词过滤
                if keyword:
                    items = [it for it in items if keyword.lower() in it.title.lower()]
                results.extend(items)
                if len(results) >= 120:
                    return results[:120]
        return results

    @staticmethod
    def _extract_list_id(html: str) -> str:
        """从翻页链接提取 listId，如 list_112_2.html -> 112"""
        m = re.search(r'list_(\d+)_\d+\.html', html)
        return m.group(1) if m else ""

    def _parse_list(self, html: str, default_subject: str = "", default_grade: str = "") -> list[PaperItem]:
        """解析列表页表格行"""
        soup = BeautifulSoup(html, "html.parser")
        items: list[PaperItem] = []
        # shijuan1.com 列表是 <table> 行，每行第一个 <a> 是详情链接
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            title = a.get_text(strip=True)
            if not title or len(title) < 4:
                continue
            # 详情页链接形如 /a/sjsx1/332537.html
            if not re.match(r"^/a/sj\w+/\d+\.html$", href):
                continue
            if href in seen:
                continue
            seen.add(href)

            # 同行的其他信息
            fmt = ""
            size = ""
            version = ""
            tr = a.find_parent("tr")
            if tr:
                tds = tr.find_all("td")
                for td in tds:
                    txt = td.get_text(strip=True)
                    if re.match(r"^\.(doc|docx|pdf|zip|rar|7z)$", txt, re.I):
                        fmt = txt
                    elif re.match(r"^\d+(\.\d+)?\s*MB$", txt, re.I):
                        size = txt
                    elif re.search(r"(人教版|苏教版|北师大版|沪教版|浙教版|湘教版|鲁教版|语文版|青岛版|冀教版|京教版)", txt):
                        version = txt

            items.append(PaperItem(
                title=title,
                source=self.name,
                detail_url=requests.compat.urljoin(self.base_url, href),
                subject=default_subject,
                grade=default_grade,
                format=fmt,
                size=size,
                version=version,
            ))
        return items

    def resolve_download(self, item: PaperItem) -> str:
        """从详情页解析下载直链"""
        html = self._get(item.detail_url)
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")

        # 1) 直接的 doc/docx/pdf/zip/rar 链接
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"\.(zip|rar|7z|pdf|docx?)(\?|$)", href, re.I):
                return href if href.startswith("http") else requests.compat.urljoin(item.detail_url, href)

        # 2) "本地下载" / "下载地址" 按钮
        for a in soup.find_all("a", href=True):
            text = a.get_text(strip=True)
            if ("下载" in text) and re.search(r"/(down|download|xj|i)/", a["href"]):
                down_page = requests.compat.urljoin(item.detail_url, a["href"])
                sub = self._get(down_page)
                if sub:
                    sub_soup = BeautifulSoup(sub, "html.parser")
                    for a2 in sub_soup.find_all("a", href=True):
                        if re.search(r"\.(zip|rar|7z|pdf|docx?)(\?|$)", a2["href"], re.I):
                            return requests.compat.urljoin(down_page, a2["href"])
        return ""


# ===== 考试卷网（kaoshijuan.shenzjd.com）=====
# 年级 -> URL 路径段
SHENZ_GRADE_CODES = {
    "小学一年级": "yinianji", "小学二年级": "ernianji", "小学三年级": "sannianji",
    "小学四年级": "sinianji", "小学五年级": "wunianji", "小学六年级": "liunianji",
    "初一": "qinianji", "初二": "banianji", "初三": "jiunianji",
}


class ShenZJuanSource(PaperSource):
    """考试卷网（kaoshijuan.shenzjd.com）- 小学/初中"""
    name = "考试卷网"
    base_url = "https://kaoshijuan.shenzjd.com"

    def search(self, keyword: str = "", grade: str = "全部", subject: str = "全部") -> list[PaperItem]:
        results: list[PaperItem] = []
        grades = [grade] if grade != "全部" else list(SHENZ_GRADE_CODES.keys())
        # 只抓第一页
        for gr in grades:
            gr_code = SHENZ_GRADE_CODES.get(gr)
            if not gr_code:
                continue
            # 上学期
            for suffix in ("-shang", "-xia", ""):
                url = f"{self.base_url}/list/{gr_code}{suffix}/"
                html = self._get(url)
                if not html:
                    continue
                items = self._parse_list(html, default_grade=gr)
                if keyword:
                    items = [it for it in items if keyword.lower() in it.title.lower()]
                if subject != "全部":
                    items = [it for it in items if subject in it.title or subject == "全部"]
                results.extend(items)
                if len(results) >= 40:
                    return results[:40]
        return results

    def _parse_list(self, html: str, default_grade: str = "") -> list[PaperItem]:
        soup = BeautifulSoup(html, "html.parser")
        items: list[PaperItem] = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            title = a.get_text(strip=True)
            if not re.match(r"^/paper/\d+\.html$", href):
                continue
            if href in seen:
                continue
            seen.add(href)
            # 学科判断
            subject = ""
            for subj in ("语文", "数学", "英语", "物理", "化学", "政治", "历史", "地理", "生物"):
                if subj in title:
                    subject = subj
                    break
            # 版本
            version = ""
            for ver in ("人教版", "苏教版", "北师大版", "沪教版", "冀教版", "语文版", "部编版", "统编版"):
                if ver in title:
                    version = ver
                    break
            # 年份
            year = ""
            m = re.search(r"(20\d{2})[-—年]", title)
            if m:
                year = m.group(1)
            items.append(PaperItem(
                title=title,
                source=self.name,
                detail_url=requests.compat.urljoin(self.base_url, href),
                subject=subject,
                grade=default_grade,
                year=year,
                version=version,
                format="doc",
            ))
        return items

    def resolve_download(self, item: PaperItem) -> str:
        """考试卷网的下载链接是 /go/<id>，跳转网盘"""
        html = self._get(item.detail_url)
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            if re.match(r"^/go/\d+$", a["href"]):
                return requests.compat.urljoin(self.base_url, a["href"])
        return ""


class SourceManager:
    """试卷源管理器"""

    def __init__(self):
        self.sources: list[PaperSource] = [
            ShijuanSource(),
        ]

    def search_all(self, keyword: str = "", grade: str = "全部", subject: str = "全部") -> list[PaperItem]:
        items: list[PaperItem] = []
        for src in self.sources:
            try:
                items.extend(src.search(keyword=keyword, grade=grade, subject=subject))
            except Exception as e:
                print(f"[{src.name}] 搜索异常: {e}")
        return items

    def get_source(self, name: str) -> Optional[PaperSource]:
        for s in self.sources:
            if s.name == name:
                return s
        return None

    def resolve(self, item: PaperItem) -> str:
        src = self.get_source(item.source)
        if not src:
            return ""
        try:
            return src.resolve_download(item)
        except Exception as e:
            print(f"解析下载链接失败: {e}")
            return ""
