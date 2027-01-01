"""
试卷下载器主程序
PyQt5 + PyQt-Fluent-Widgets (FluentUI3)

左侧导航：试卷下载 / 下载任务
"""
import sys
import os

# ===== 中等 DPI 缩放：必须在 QApplication 创建之前设置 =====
# 1.0 = 原始大小（太小）  1.25 = 中等（推荐）  1.5 = 大
os.environ.setdefault("QT_SCALE_FACTOR", "1.6")

# ===== OpenGL 硬件渲染加速：让 Qt 用 GPU 绘制 UI =====
# AA_UseDesktopOpenGL: 使用系统 OpenGL（推荐，兼容性最好）
# AA_UseOpenGLES:    使用 ANGLE（适合无独立显卡的机器）
os.environ.setdefault("QT_OPENGL", "desktop")
os.environ.setdefault("QT_ANGLE_PLATFORM", "d3d11")  # 备用：OpenGL 不可用时回退到 Direct3D 11

import time
import re
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QSize
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QVBoxLayout, QWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMenu,
    QAbstractItemView, QTreeWidgetItem, QSplitter,
    QScrollArea, QSizePolicy, QLabel,
)
from qfluentwidgets import (
    FluentWindow,
    BodyLabel, CaptionLabel, SubtitleLabel,
    PushButton, SearchLineEdit, ProgressBar,
    TableWidget, InfoBar, InfoBarPosition,
    PillPushButton, StrongBodyLabel,
    ComboBox, SpinBox, DoubleSpinBox, SwitchButton, LineEdit,
    TreeWidget, RoundMenu, Action, CardWidget,
    qconfig, Theme, NavigationItemPosition,
)
from qfluentwidgets import FluentIcon as FIF
from PyQt5.QtGui import QFont, QColor

from app import config
from app.aria2_client import Aria2Client
from app.extractor import SevenZipExtractor
from app.paper_sources import SourceManager, PaperItem
from app.paper_manager import PaperManager


# ===================== 通用常量 =====================
GRADES = [
    "全部",
    "小学一年级", "小学二年级", "小学三年级", "小学四年级", "小学五年级", "小学六年级",
    "初一", "初二", "初三",
    "高一", "高二", "高三",
]
SUBJECTS = ["全部", "语文", "数学", "英语", "物理", "化学", "政治", "历史", "地理", "生物"]
VERSIONS = ["全部", "人教版", "苏教版", "北师大版", "沪教版", "浙教版", "湘教版", "鲁教版", "语文版", "青岛版"]
VOLUMES = ["全部", "上册", "下册", "必修一", "必修二", "必修三"]
YEARS = ["全部", "2025", "2024", "2023", "2022"]


# ===================== 后台线程 =====================
class SearchWorker(QThread):
    finished = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, keyword: str, grade: str, subject: str):
        super().__init__()
        self.keyword = keyword
        self.grade = grade
        self.subject = subject
        self.mgr = SourceManager()

    def run(self):
        try:
            items = self.mgr.search_all(keyword=self.keyword, grade=self.grade, subject=self.subject)
            self.finished.emit(items)
        except Exception as e:
            self.failed.emit(str(e))


class DownloadWorker(QThread):
    submitted = pyqtSignal(str, str)
    failed = pyqtSignal(str)

    def __init__(self, item: PaperItem, meta: dict):
        super().__init__()
        self.item = item
        self.meta = meta or {}
        self.src_mgr = SourceManager()

    def run(self):
        try:
            url = self.item.download_url or self.src_mgr.resolve(self.item)
            if not url:
                self.failed.emit("未能解析到下载直链")
                return
            # 从 URL 推断扩展名（.rar/.zip/.7z/.doc/.pdf ...）
            ext = self._guess_ext(url)
            safe_name = self._safe_name(self.item.title) + ext
            client = Aria2Client()
            client.start_server()
            # 带上详情页作为 Referer（防盗链）
            referer = self.item.detail_url
            gid = client.add_uri(
                [url],
                out_filename=safe_name,
                directory=str(config.DOWNLOAD_DIR),
                referer=referer,
            )
            # 把解析到的真实 URL 回填，供上层写入数据库
            self.item.download_url = url
            self.submitted.emit(gid, safe_name)
        except Exception as e:
            self.failed.emit(str(e))

    @staticmethod
    def _guess_ext(url: str) -> str:
        m = re.search(r"\.(rar|zip|7z|tar\.gz|tgz|pdf|docx?)(\?|$)", url, re.I)
        if m:
            ext = m.group(1).lower()
            if ext == "tar.gz":
                return ".tar.gz"
            return "." + ext
        return ".zip"

    @staticmethod
    def _safe_name(title: str) -> str:
        name = re.sub(r'[\\/:*?"<>|]', "_", title).strip()
        return name[:120] if name else "paper"


class ExtractWorker(QThread):
    done = pyqtSignal(bool, str)

    def __init__(self, archive_path: str, dest_dir: str, password: str = ""):
        super().__init__()
        self.archive_path = archive_path
        self.dest_dir = dest_dir
        self.password = password

    def run(self):
        ok, msg = SevenZipExtractor().extract(self.archive_path, self.dest_dir, self.password)
        self.done.emit(ok, msg)


# ===================== 页面 1：试卷下载 =====================
class DownloadPage(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("downloadPage")
        self.src_mgr = SourceManager()
        self.paper_mgr = PaperManager()
        self._items: list[PaperItem] = []
        self._gid_map: dict[str, int] = {}

        # --- 顶部筛选栏 ---
        self.search_edit = SearchLineEdit()
        self.search_edit.setPlaceholderText("关键词（可空）…")
        # 不绑定 returnPressed，必须点查询按钮

        self.grade_combo = ComboBox()
        self.grade_combo.addItems(GRADES)
        self.grade_combo.setFixedWidth(110)
        self.subject_combo = ComboBox()
        self.subject_combo.addItems(SUBJECTS)
        self.subject_combo.setFixedWidth(80)
        self.version_combo = ComboBox()
        self.version_combo.addItems(VERSIONS)
        self.version_combo.setFixedWidth(100)
        self.search_btn = PushButton("查询")
        self.search_btn.setFixedWidth(72)
        self.search_btn.clicked.connect(self.on_search)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_row.addWidget(BodyLabel("年级"))
        filter_row.addWidget(self.grade_combo)
        filter_row.addWidget(BodyLabel("学科"))
        filter_row.addWidget(self.subject_combo)
        filter_row.addWidget(BodyLabel("版本"))
        filter_row.addWidget(self.version_combo)
        filter_row.addWidget(self.search_edit, 1)
        filter_row.addWidget(self.search_btn)

        # --- 结果表 ---
        self.table = TableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(["标题", "来源", "年级", "学科", "版本", "操作"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4, 5):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(SubtitleLabel("搜索试卷"))
        layout.addLayout(filter_row)
        layout.addWidget(self.table, 1)

        self.client = Aria2Client()
        self.client.start_server()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.poll_tasks)
        self._timer.start(1500)

    # ---------- 搜索 ----------
    def on_search(self):
        kw = self.search_edit.text().strip()
        grade = self.grade_combo.currentText()
        subject = self.subject_combo.currentText()
        version_filter = self.version_combo.currentText()
        if not kw and grade == "全部" and subject == "全部":
            InfoBar.warning("提示", "请输入关键词，或选择年级/学科后再点查询",
                            parent=self, position=InfoBarPosition.TOP)
            return
        self.search_btn.setEnabled(False)
        self.search_btn.setText("查询中…")
        self._version_filter = version_filter
        self._worker = SearchWorker(kw or "", grade, subject)
        self._worker.finished.connect(self.on_search_done)
        self._worker.failed.connect(self.on_search_failed)
        self._worker.start()

    def on_search_done(self, items: list):
        self.search_btn.setEnabled(True)
        self.search_btn.setText("查询")
        # 客户端按版本过滤
        vf = getattr(self, "_version_filter", "全部")
        if vf and vf != "全部":
            items = [it for it in items if (vf in it.version) or (vf in it.title)]
        self._items = items
        self.table.setRowCount(len(items))
        for i, it in enumerate(items):
            self.table.setItem(i, 0, QTableWidgetItem(it.title))
            self.table.setItem(i, 1, QTableWidgetItem(it.source))
            self.table.setItem(i, 2, QTableWidgetItem(it.grade or "-"))
            self.table.setItem(i, 3, QTableWidgetItem(it.subject or "-"))
            self.table.setItem(i, 4, QTableWidgetItem(it.version or "-"))
            btn = PushButton("下载")
            btn.clicked.connect(lambda _, r=i: self.on_download(r))
            self.table.setCellWidget(i, 5, btn)
        InfoBar.success("完成", f"找到 {len(items)} 条结果", parent=self,
                        position=InfoBarPosition.TOP)

    def on_search_failed(self, err: str):
        self.search_btn.setEnabled(True)
        self.search_btn.setText("查询")
        InfoBar.error("查询失败", err, parent=self,
                      position=InfoBarPosition.TOP, duration=4000)

    # ---------- 下载 ----------
    def on_download(self, row: int):
        if not (0 <= row < len(self._items)):
            return
        item = self._items[row]
        InfoBar.info("解析下载链接", item.title[:24] + "…", parent=self,
                     position=InfoBarPosition.TOP, duration=1500)
        meta = {
            "grade": item.grade or self.grade_combo.currentText(),
            "version": item.version or self.version_combo.currentText(),
            "subject": item.subject or self.subject_combo.currentText(),
        }
        self._dl_worker = DownloadWorker(item, meta)
        self._dl_worker.submitted.connect(lambda gid, name: self.on_submitted(gid, name, item, meta))
        self._dl_worker.failed.connect(lambda err: InfoBar.error(
            "下载失败", err, parent=self, position=InfoBarPosition.TOP, duration=4000))
        self._dl_worker.start()

    def on_submitted(self, gid: str, name: str, item: PaperItem, meta: dict):
        pid = self.paper_mgr.add({
            "title": item.title,
            "source": item.source,
            "subject": meta.get("subject", ""),
            "grade": meta.get("grade", ""),
            "version": meta.get("version", ""),
            "year": item.year,
            "fmt": item.format,
            "size": item.size,
            "download_url": item.download_url,   # DownloadWorker 已回填真实 URL
            "gid": gid,                          # 持久化 aria2 gid，供暂停/继续/重试
            "status": "downloading",
        })
        self._gid_map[gid] = pid
        InfoBar.success("已加入下载队列", name[:24], parent=self,
                        position=InfoBarPosition.TOP, duration=1800)

    # ---------- 轮询 ----------
    def poll_tasks(self):
        try:
            active = self.client.tell_active()
            waiting = self.client.tell_waiting(0, 30)
        except Exception:
            return
        for s in active + waiting:
            info = Aria2Client.parse_status(s)
            if not info:
                continue
            pid = self._gid_map.get(info["gid"])
            if not pid:
                continue
            if info["status"] == "complete":
                # 1) 标记为已下载
                self.paper_mgr.update(pid, archive_path=info["path"], status="downloaded")
                self._gid_map.pop(info["gid"], None)
                # 2) 自动解压到 Unzip 目录
                self._auto_extract(pid, info["path"])
            elif info["status"] == "error":
                self.paper_mgr.update(pid, status="failed", note=info["error"])
                self._gid_map.pop(info["gid"], None)

    def _auto_extract(self, paper_id: int, archive_path: str):
        """下载完成后自动解压到 Unzip/<标题>/，成功后状态改为 managed"""
        # doc/docx/pdf 等非压缩包直接当作已完成
        if not re.search(r"\.(rar|zip|7z|tar\.gz|tgz)$", archive_path, re.I):
            self.paper_mgr.update(paper_id, status="managed", extract_path=archive_path)
            InfoBar.success("下载完成（无需解压）", Path(archive_path).name[:24],
                            parent=self, position=InfoBarPosition.TOP, duration=1500)
            return

        row = self.paper_mgr.get(paper_id)
        title = row["title"] if row else Path(archive_path).stem
        safe_title = re.sub(r'[\\/:*?"<>|]', "_", title)[:80]
        dest = str(Path(config.EXTRACT_DIR) / "Unzip" / safe_title)

        InfoBar.info("下载完成，正在解压…", title[:24], parent=self,
                     position=InfoBarPosition.TOP, duration=1500)

        self._extract_worker = ExtractWorker(archive_path, dest)
        self._extract_worker.done.connect(
            lambda ok, msg, pid=paper_id, d=dest: self._on_auto_extract_done(ok, msg, pid, d))
        self._extract_worker.start()

    def _on_auto_extract_done(self, ok: bool, msg: str, paper_id: int, dest: str):
        if ok:
            self.paper_mgr.update(paper_id, extract_path=dest, status="managed")
            InfoBar.success("已解压并加入试卷管理", msg[:30], parent=self,
                            position=InfoBarPosition.TOP, duration=2000)
        else:
            self.paper_mgr.update(paper_id, status="downloaded", note=f"解压失败: {msg}")
            InfoBar.error("自动解压失败", msg[:50], parent=self,
                          position=InfoBarPosition.TOP, duration=4000)


# ===================== 页面 2：下载列表（卡片式） =====================
class TaskCard(CardWidget):
    """单条下载任务的卡片（支持原地 update，不重建）"""

    def __init__(self, row: dict, info: dict, parent=None):
        super().__init__(parent)
        self.paper_id = row["id"]
        self.setFixedHeight(110)

        # === 标题行：文件名 + 状态 ===
        self.title_label = StrongBodyLabel(row["title"])
        self.title_label.setToolTip(row["title"])
        self.status_label = CaptionLabel("")

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(self.title_label, 1)
        header.addWidget(self.status_label)

        # === 进度行：进度条 + 百分比 + 速度 ===
        self.bar = ProgressBar()
        self.bar.setMaximum(100)
        self.pct_label = CaptionLabel("0.0%")
        self.pct_label.setFixedWidth(56)
        self.speed_label = CaptionLabel("-")
        self.speed_label.setFixedWidth(90)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(8)
        progress_row.addWidget(self.bar, 1)
        progress_row.addWidget(self.pct_label)
        progress_row.addWidget(self.speed_label)

        # === 详情行：大小 + 路径 + 操作按钮 ===
        self.detail_label = CaptionLabel("")
        self.detail_label.setToolTip("")
        self.detail_label.setStyleSheet("color: #888;")

        # 操作按钮
        self.btn_pause = PushButton("暂停")
        self.btn_resume = PushButton("继续")
        self.btn_redl = PushButton("重新下载")
        self.btn_open = PushButton("打开目录")
        self.btn_del = PushButton("删除")

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_pause)
        btn_row.addWidget(self.btn_resume)
        btn_row.addWidget(self.btn_redl)
        btn_row.addWidget(self.btn_open)
        btn_row.addWidget(self.btn_del)

        detail_row = QHBoxLayout()
        detail_row.setContentsMargins(0, 0, 0, 0)
        detail_row.addWidget(self.detail_label, 1)
        detail_row.addLayout(btn_row)

        # === 总布局 ===
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)
        root.addLayout(header)
        root.addLayout(progress_row)
        root.addLayout(detail_row)

        # 首次刷新内容
        self.update_data(row, info)

    def update_data(self, row: dict, info: dict):
        """原地更新卡片内容（不重建控件）"""
        self.row = row
        self.info = info or {}

        # 标题
        self.title_label.setText(row["title"])
        self.title_label.setToolTip(row["title"])

        # 状态文字 + 颜色
        status_text, status_color = self._status_info()
        self.status_label.setText(status_text)
        self.status_label.setStyleSheet(status_color)

        # 进度条
        progress = self.info.get("progress", 0.0) if self.info else (100.0 if row["status"] in ("downloaded", "extracted", "complete", "managed") else 0.0)
        self.bar.setValue(int(progress))
        self.pct_label.setText(f"{progress:.1f}%")

        # 速度
        speed = self.info.get("speed", 0) if self.info else 0
        self.speed_label.setText(self._fmt_speed(speed))

        # 详情
        size_str = self._fmt_size(self.info["total"]) if self.info and self.info.get("total") else (row.get("size") or "-")
        path = row.get("archive_path") or "等待下载…"
        self.detail_label.setText(f"{size_str}    {path}")
        self.detail_label.setToolTip(path)

        # 按钮按状态显示/隐藏
        st = row["status"]
        if self.info:
            st = self.info.get("status", st)
        self.btn_pause.setVisible(st in ("downloading", "waiting", "active"))
        self.btn_resume.setVisible(st == "paused")
        self.btn_open.setVisible(st in ("downloaded", "extracted", "complete", "managed"))

    def _status_info(self) -> tuple[str, str]:
        st = self.row["status"]
        if self.info:
            st = self.info.get("status", st)
        m = {
            "active": "下载中", "waiting": "等待", "paused": "已暂停",
            "downloading": "下载中", "downloaded": "已完成", "extracted": "已解压",
            "failed": "失败", "error": "失败", "complete": "已完成",
            "removed": "已移除", "managed": "已入库",
        }
        text = m.get(st, st)
        if st in ("downloaded", "extracted", "complete", "managed"):
            color = "color: #2e7d32; font-weight: bold;"
        elif st in ("failed", "error"):
            color = "color: #c62828; font-weight: bold;"
        elif st == "paused":
            color = "color: #f9a825; font-weight: bold;"
        else:
            color = "color: #1976d2; font-weight: bold;"
        return text, color

    @staticmethod
    def _fmt_speed(bps: int) -> str:
        if not bps:
            return "-"
        if bps < 1024:
            return f"{bps} B/s"
        if bps < 1024 * 1024:
            return f"{bps/1024:.1f} KB/s"
        return f"{bps/1024/1024:.1f} MB/s"

    @staticmethod
    def _fmt_size(b) -> str:
        if not b:
            return "-"
        if isinstance(b, str):
            return b
        if b < 1024:
            return f"{b} B"
        if b < 1024 * 1024:
            return f"{b/1024:.1f} KB"
        return f"{b/1024/1024:.2f} MB"


class TaskPage(QFrame):
    """下载列表（卡片式 + 顶部统计栏）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("taskPage")
        self.paper_mgr = PaperManager()
        self._rows: list[dict] = []
        self._cards: list[TaskCard] = []

        # === 顶部统计栏 ===
        self.stat_total = CaptionLabel("总任务：0")
        self.stat_active = CaptionLabel("下载中：0")
        self.stat_done = CaptionLabel("已完成：0")
        self.stat_failed = CaptionLabel("失败：0")
        self.stat_speed = CaptionLabel("总速度：-")
        for lbl in (self.stat_total, self.stat_active, self.stat_done, self.stat_failed, self.stat_speed):
            lbl.setStyleSheet("font-size: 13px; padding: 2px 10px;")

        stat_row = QHBoxLayout()
        stat_row.setContentsMargins(0, 0, 0, 0)
        stat_row.setSpacing(4)
        stat_row.addWidget(StrongBodyLabel("统计"))
        stat_row.addWidget(self.stat_total)
        stat_row.addWidget(self.stat_active)
        stat_row.addWidget(self.stat_done)
        stat_row.addWidget(self.stat_failed)
        stat_row.addStretch(1)
        stat_row.addWidget(self.stat_speed)

        # 工具按钮
        self.refresh_btn = PushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        self.clear_btn = PushButton("清除已完成")
        self.clear_btn.clicked.connect(self.on_clear_done)
        stat_row.addWidget(self.refresh_btn)
        stat_row.addWidget(self.clear_btn)

        # === 卡片滚动区 ===
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("taskScrollArea")
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("taskScrollContent")
        self.scroll_content.setStyleSheet("QWidget#taskScrollContent { background: transparent; }")
        self.cards_layout = QVBoxLayout(self.scroll_content)
        self.cards_layout.setContentsMargins(4, 4, 4, 4)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.scroll_content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(SubtitleLabel("下载列表"))
        layout.addLayout(stat_row)
        layout.addWidget(self.scroll, 1)

        self.client = Aria2Client()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(1500)
        self.refresh()

    # ---------- 刷新 ----------
    def refresh(self):
        all_rows = self.paper_mgr.list_all()
        self._rows = [r for r in all_rows if r["status"] != "managed"]

        # 拉 aria2 实时状态
        aria_info: dict[str, dict] = {}
        total_speed = 0
        try:
            for s in self.client.tell_active() + self.client.tell_waiting(0, 50) + self.client.tell_stopped(0, 50):
                info = Aria2Client.parse_status(s)
                if info and info["gid"]:
                    aria_info[info["gid"]] = info
                    if info["status"] == "active":
                        total_speed += info["speed"]
        except Exception:
            pass

        # 统计
        active_n = sum(1 for r in self._rows if r["status"] in ("downloading", "waiting", "active"))
        done_n = sum(1 for r in self._rows if r["status"] in ("downloaded", "extracted", "complete"))
        failed_n = sum(1 for r in self._rows if r["status"] in ("failed", "error"))
        self.stat_total.setText(f"总任务：{len(self._rows)}")
        self.stat_active.setText(f"下载中：{active_n}")
        self.stat_done.setText(f"已完成：{done_n}")
        self.stat_failed.setText(f"失败：{failed_n}")
        self.stat_speed.setText(f"总速度：{self._fmt_speed(total_speed)}")

        # 复用卡片，不重建
        self._sync_cards(aria_info)

    def _sync_cards(self, aria_info: dict):
        """按 paper_id 复用卡片：新增/删除/原地更新"""
        existing = {c.paper_id: c for c in self._cards}
        seen_ids = set()

        for r in self._rows:
            pid = r["id"]
            seen_ids.add(pid)
            gid = r.get("gid") or ""
            info = aria_info.get(gid) if gid else None

            if pid in existing:
                # 原地更新（进度条平滑过渡）
                existing[pid].update_data(r, info)
            else:
                # 新建卡片
                card = TaskCard(r, info)
                card.btn_pause.clicked.connect(lambda _, rid=pid: self.on_pause(rid))
                card.btn_resume.clicked.connect(lambda _, rid=pid: self.on_resume(rid))
                card.btn_redl.clicked.connect(lambda _, rid=pid: self.on_redownload(rid))
                card.btn_open.clicked.connect(lambda _, rid=pid: self.on_open_dir(rid))
                card.btn_del.clicked.connect(lambda _, rid=pid: self.on_delete(rid))
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
                self._cards.append(card)

        # 删除已不存在的卡片
        for pid, card in list(existing.items()):
            if pid not in seen_ids:
                self.cards_layout.removeWidget(card)
                card.deleteLater()
                self._cards.remove(card)

    @staticmethod
    def _fmt_speed(bps: int) -> str:
        if not bps:
            return "-"
        if bps < 1024:
            return f"{bps} B/s"
        if bps < 1024 * 1024:
            return f"{bps/1024:.1f} KB/s"
        return f"{bps/1024/1024:.1f} MB/s"

    # ---------- 操作 ----------
    def _get_row(self, paper_id: int) -> dict | None:
        return self.paper_mgr.get(paper_id)

    def on_pause(self, paper_id: int):
        row = self._get_row(paper_id)
        if not row or not row.get("gid"):
            return
        try:
            self.client.pause(row["gid"])
            self.paper_mgr.update(paper_id, status="paused")
        except Exception as e:
            InfoBar.error("暂停失败", str(e), parent=self, position=InfoBarPosition.TOP)
        self.refresh()

    def on_resume(self, paper_id: int):
        row = self._get_row(paper_id)
        if not row or not row.get("gid"):
            return
        try:
            self.client.unpause(row["gid"])
            self.paper_mgr.update(paper_id, status="downloading")
        except Exception as e:
            InfoBar.error("继续失败", str(e), parent=self, position=InfoBarPosition.TOP)
        self.refresh()

    def on_redownload(self, paper_id: int):
        row = self._get_row(paper_id)
        if not row or not row.get("download_url"):
            InfoBar.warning("提示", "没有下载链接", parent=self, position=InfoBarPosition.TOP)
            return
        try:
            self.client.start_server()
            out_name = (row.get("archive_path") or "").split("\\")[-1].split("/")[-1] or None
            new_gid = self.client.add_uri([row["download_url"]],
                                          out_filename=out_name,
                                          directory=str(config.DOWNLOAD_DIR))
            self.paper_mgr.update(paper_id, gid=new_gid, status="downloading", note="")
            InfoBar.success("已重新提交", row["title"][:24], parent=self,
                            position=InfoBarPosition.TOP, duration=1500)
        except Exception as e:
            InfoBar.error("重新下载失败", str(e), parent=self, position=InfoBarPosition.TOP)
        self.refresh()

    def on_open_dir(self, paper_id: int):
        """打开所在目录（兼容路径为空/已删除的情况）"""
        row = self._get_row(paper_id)
        if not row:
            return

        # 1) 优先用 extract_path，其次 archive_path
        path = row.get("extract_path") or row.get("archive_path") or ""

        # 2) 路径为空时，按标题在 downloads/ 和 extracted/ 里找
        if not path:
            title = row.get("title", "")
            safe = re.sub(r'[\\/:*?"<>|]', "_", title)[:80]
            for c in [
                Path(config.EXTRACT_DIR) / "Unzip" / safe,
                Path(config.EXTRACT_DIR) / safe,
                Path(config.DOWNLOAD_DIR) / (safe + ".rar"),
                Path(config.DOWNLOAD_DIR) / (safe + ".zip"),
                Path(config.DOWNLOAD_DIR) / (safe + ".7z"),
            ]:
                if c.exists():
                    path = str(c)
                    break

        # 3) 还是找不到，直接打开下载目录
        if not path:
            os.startfile(str(config.DOWNLOAD_DIR))
            InfoBar.info("已打开下载目录", "该记录没有关联路径", parent=self,
                         position=InfoBarPosition.TOP, duration=1500)
            return

        p = Path(path)
        if p.is_file():
            p = p.parent

        if p.exists():
            try:
                os.startfile(str(p))
            except Exception as e:
                InfoBar.error("打开失败", str(e)[:50], parent=self,
                              position=InfoBarPosition.TOP, duration=3000)
        else:
            # 路径不存在，回退到下载目录
            os.startfile(str(config.DOWNLOAD_DIR))
            InfoBar.info("已打开下载目录", f"原路径不存在：{path[:40]}", parent=self,
                         position=InfoBarPosition.TOP, duration=2000)

    def on_move_to_manage(self, paper_id: int):
        """下载并移入管理：把已下载/已解压的试卷状态改为 managed"""
        row = self._get_row(paper_id)
        if not row:
            return
        # 如果还没解压且是压缩包，先解压
        archive = row.get("archive_path") or ""
        if archive and re.search(r"\.(rar|zip|7z|tar\.gz|tgz)$", archive, re.I) \
                and not row.get("extract_path"):
            safe_title = re.sub(r'[\\/:*?"<>|]', "_", row["title"])[:80]
            dest = str(Path(config.EXTRACT_DIR) / "Unzip" / safe_title)
            InfoBar.info("正在解压…", row["title"][:24], parent=self,
                         position=InfoBarPosition.TOP, duration=1200)
            self._worker = ExtractWorker(archive, dest)
            self._worker.done.connect(
                lambda ok, msg, pid=paper_id, d=dest: self._on_move_extract_done(ok, msg, pid, d))
            self._worker.start()
        else:
            # 直接入库
            self.paper_mgr.update(paper_id, status="managed")
            InfoBar.success("已移入试卷管理", row["title"][:24], parent=self,
                            position=InfoBarPosition.TOP, duration=1500)
            self.refresh()

    def _on_move_extract_done(self, ok: bool, msg: str, paper_id: int, dest: str):
        if ok:
            self.paper_mgr.update(paper_id, extract_path=dest, status="managed")
            InfoBar.success("已解压并移入试卷管理", msg[:30], parent=self,
                            position=InfoBarPosition.TOP, duration=2000)
        else:
            InfoBar.error("解压失败", msg[:50], parent=self,
                          position=InfoBarPosition.TOP, duration=4000)
        self.refresh()

    def on_delete(self, paper_id: int):
        row = self._get_row(paper_id)
        if not row:
            return
        if row.get("gid"):
            try:
                self.client.remove(row["gid"])
            except Exception:
                pass
        # 删除含文件
        self.paper_mgr.delete(paper_id, delete_files=True)
        InfoBar.success("已删除", row["title"][:24], parent=self,
                        position=InfoBarPosition.TOP, duration=1200)
        self.refresh()

    def on_clear_done(self):
        done = [r for r in self._rows if r["status"] in ("downloaded", "extracted", "complete")]
        for r in done:
            self.paper_mgr.delete(r["id"], delete_files=False)
        InfoBar.success(f"已清除 {len(done)} 条完成记录", "", parent=self,
                        position=InfoBarPosition.TOP, duration=1500)
        self.refresh()



# ===================== 设置页 =====================
class SettingsPage(QWidget):
    """设置页面：主题/字号/缩放/硬件加速/aria2 线程/下载目录"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsPage")
        self._cfg = config.load_config()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(16)

        layout.addWidget(SubtitleLabel("界面设置"))

        # 浅色/深色
        row1 = QHBoxLayout()
        row1.addWidget(BodyLabel("主题模式"))
        self.theme_combo = ComboBox()
        self.theme_combo.addItems(["浅色", "深色", "自动"])
        theme_map = {"light": "浅色", "dark": "深色", "auto": "自动"}
        self.theme_combo.setCurrentText(theme_map.get(self._cfg.get("theme_mode", "light"), "浅色"))
        row1.addWidget(self.theme_combo)
        row1.addStretch()
        layout.addLayout(row1)

        # 主题颜色
        row2 = QHBoxLayout()
        row2.addWidget(BodyLabel("主题颜色"))
        self.color_btn = PushButton("选择颜色")
        self.color_btn.setStyleSheet(f"background-color: {self._cfg.get('theme_color', '#0067c0')}; color: white;")
        self.color_btn.clicked.connect(self._pick_color)
        row2.addWidget(self.color_btn)
        row2.addStretch()
        layout.addLayout(row2)

        # 字号
        row3 = QHBoxLayout()
        row3.addWidget(BodyLabel("字号大小"))
        self.font_spin = SpinBox()
        self.font_spin.setRange(10, 20)
        self.font_spin.setValue(self._cfg.get("font_size", 13))
        row3.addWidget(self.font_spin)
        row3.addStretch()
        layout.addLayout(row3)

        # 界面缩放
        row4 = QHBoxLayout()
        row4.addWidget(BodyLabel("界面缩放"))
        self.scale_spin = DoubleSpinBox()
        self.scale_spin.setRange(0.8, 2.5)
        self.scale_spin.setSingleStep(0.1)
        self.scale_spin.setValue(self._cfg.get("ui_scale", 1.6))
        row4.addWidget(self.scale_spin)
        row4.addStretch()
        layout.addLayout(row4)

        # 硬件加速
        row5 = QHBoxLayout()
        row5.addWidget(BodyLabel("OpenGL 硬件加速"))
        self.opengl_switch = SwitchButton()
        self.opengl_switch.setChecked(self._cfg.get("opengl_accel", True))
        row5.addWidget(self.opengl_switch)
        row5.addStretch()
        layout.addLayout(row5)

        layout.addWidget(SubtitleLabel("下载设置"))

        # aria2 并发下载数
        row6 = QHBoxLayout()
        row6.addWidget(BodyLabel("同时下载数"))
        self.concurrent_spin = SpinBox()
        self.concurrent_spin.setRange(1, 32)
        self.concurrent_spin.setValue(self._cfg.get("aria2_max_concurrent", 16))
        row6.addWidget(self.concurrent_spin)
        row6.addStretch()
        layout.addLayout(row6)

        # aria2 单任务分片
        row7 = QHBoxLayout()
        row7.addWidget(BodyLabel("单任务分片数"))
        self.split_spin = SpinBox()
        self.split_spin.setRange(1, 64)
        self.split_spin.setValue(self._cfg.get("aria2_split", 32))
        row7.addWidget(self.split_spin)
        row7.addStretch()
        layout.addLayout(row7)

        # 每服务器连接数
        row8 = QHBoxLayout()
        row8.addWidget(BodyLabel("每服务器连接数"))
        self.conn_spin = SpinBox()
        self.conn_spin.setRange(1, 64)
        self.conn_spin.setValue(self._cfg.get("aria2_max_conn_per_server", 32))
        row8.addWidget(self.conn_spin)
        row8.addStretch()
        layout.addLayout(row8)

        # 下载目录
        row9 = QHBoxLayout()
        row9.addWidget(BodyLabel("下载目录"))
        self.download_dir_edit = LineEdit()
        self.download_dir_edit.setText(self._cfg.get("download_dir", str(config.DOWNLOAD_DIR)))
        row9.addWidget(self.download_dir_edit)
        browse_btn = PushButton("浏览")
        browse_btn.clicked.connect(self._browse_dir)
        row9.addWidget(browse_btn)
        layout.addLayout(row9)

        layout.addStretch()

        # 保存按钮
        save_btn = PushButton("保存并应用")
        save_btn.clicked.connect(self._save)
        layout.addWidget(save_btn)

    def _pick_color(self):
        from PyQt5.QtWidgets import QColorDialog
        c = QColorDialog.getColor()
        if c.isValid():
            self.color = c.name()
            self.color_btn.setStyleSheet(f"background-color: {self.color}; color: white;")

    def _browse_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择下载目录")
        if d:
            self.download_dir_edit.setText(d)

    def _save(self):
        theme_map = {"浅色": "light", "深色": "dark", "自动": "auto"}
        self._cfg["theme_mode"] = theme_map.get(self.theme_combo.currentText(), "light")
        self._cfg["theme_color"] = getattr(self, "color", self._cfg.get("theme_color", "#0067c0"))
        self._cfg["font_size"] = self.font_spin.value()
        self._cfg["ui_scale"] = self.scale_spin.value()
        self._cfg["opengl_accel"] = self.opengl_switch.isChecked()
        self._cfg["aria2_max_concurrent"] = self.concurrent_spin.value()
        self._cfg["aria2_split"] = self.split_spin.value()
        self._cfg["aria2_max_conn_per_server"] = self.conn_spin.value()
        self._cfg["download_dir"] = self.download_dir_edit.text()
        config.save_config(self._cfg)

        # ===== 实时应用 =====
        # 1. 主题模式（通过 themeMode ConfigItem 设置）
        try:
            if self._cfg["theme_mode"] == "dark":
                qconfig.themeMode.setValue(Theme.DARK)
            elif self._cfg["theme_mode"] == "light":
                qconfig.themeMode.setValue(Theme.LIGHT)
            else:
                qconfig.themeMode.setValue(Theme.AUTO)
            qconfig.themeMode.save()
        except Exception:
            pass

        # 2. 主题颜色
        try:
            qconfig.themeColor.setValue(QColor(self._cfg["theme_color"]))
            qconfig.themeColor.save()
        except Exception:
            pass

        # 3. 字号
        app = QApplication.instance()
        if app:
            f = app.font()
            f.setPointSize(self._cfg["font_size"])
            app.setFont(f)

        InfoBar.success("已保存", "主题/字号已即时生效；其余设置重启后生效", parent=self,
                        position=InfoBarPosition.TOP, duration=2500)


# ===================== 关于页 =====================
class AboutPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aboutPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(16)
        layout.setAlignment(Qt.AlignCenter)

        # === 大尺寸图标（带阴影发光效果） ===
        self.icon_label = QLabel()
        icon_path = config.BASE_DIR / "assets" / "app_icon.png"
        if icon_path.exists():
            from PyQt5.QtGui import QPixmap
            pix = QPixmap(str(icon_path)).scaled(
                128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.icon_label.setPixmap(pix)
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.icon_label.setFixedSize(140, 140)
        # 图标阴影
        from PyQt5.QtWidgets import QGraphicsDropShadowEffect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 103, 192, 180))
        self.icon_label.setGraphicsEffect(shadow)
        layout.addWidget(self.icon_label, 0, Qt.AlignCenter)

        # === 标题 ===
        self.title_label = SubtitleLabel("第一试卷网下载器")
        self.title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title_label)

        # === 版本号 ===
        self.version_label = CaptionLabel("版本 1.0.0")
        self.version_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.version_label)

        # === 技术栈 ===
        self.tech_label = CaptionLabel("基于 PyQt5 + FluentUI3 + aria2 + 7-Zip")
        self.tech_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.tech_label)

        # === 数据源 ===
        self.source_label = CaptionLabel("数据源：第一试卷网 (shijuan1.com)")
        self.source_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.source_label)

        # === 分隔线 ===
        from PyQt5.QtWidgets import QFrame
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Plain)
        line.setStyleSheet("color: #ccc;")
        line.setFixedWidth(300)
        layout.addWidget(line, 0, Qt.AlignCenter)

        # === 版权声明 ===
        self.copyright_label = CaptionLabel("2次创作须遵循MIT协议")
        self.copyright_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.copyright_label)

        self.author_label = CaptionLabel("版权所有 © 小陈")
        self.author_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.author_label)

        # === GitHub ===
        self.github_label = CaptionLabel("GitHub: Xiaochen911-code")
        self.github_label.setAlignment(Qt.AlignCenter)
        self.github_label.setStyleSheet("color: #0067c0;")
        layout.addWidget(self.github_label)

        # === Bilibili ===
        self.bilibili_label = CaptionLabel("Bilibili: mc_小陈呀")
        self.bilibili_label.setAlignment(Qt.AlignCenter)
        self.bilibili_label.setStyleSheet("color: #fb7299;")
        layout.addWidget(self.bilibili_label)

        layout.addStretch()

        # === 动画：图标缓慢脉冲缩放（丝滑呼吸效果） ===
        from PyQt5.QtCore import QPropertyAnimation, QEasingCurve
        self._icon_anim = QPropertyAnimation(self.icon_label, b"maximumSize")
        self._icon_anim.setDuration(2000)
        self._icon_anim.setStartValue(QSize(140, 140))
        self._icon_anim.setEndValue(QSize(150, 150))
        self._icon_anim.setLoopCount(-1)  # 无限循环
        self._icon_anim.setEasingCurve(QEasingCurve.InOutSine)
        self._icon_anim.start()


# ===================== 主窗口 =====================
class MainWindow(FluentWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("第一试卷网下载器")
        self.resize(1024, 720)
        self.setMinimumSize(QSize(900, 600))

        # 设置窗口图标
        icon_path = config.BASE_DIR / "assets" / "app_icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.download_page = DownloadPage()
        self.task_page = TaskPage()
        self.settings_page = SettingsPage()
        self.about_page = AboutPage()

        self.addSubInterface(self.download_page, FIF.DOWNLOAD, "试卷下载")
        self.addSubInterface(self.task_page, FIF.CLOUD_DOWNLOAD, "下载列表")
        # 关于在底部上方，设置在最底下
        self.addSubInterface(self.about_page, FIF.INFO, "关于",
                             position=NavigationItemPosition.BOTTOM)
        self.addSubInterface(self.settings_page, FIF.SETTING, "设置",
                             position=NavigationItemPosition.BOTTOM)

        self._client = Aria2Client()

    def closeEvent(self, e):
        try:
            self._client.stop_server()
        except Exception:
            pass
        super().closeEvent(e)


def main():
    # 中等 DPI 缩放策略：
    # - 不开启系统高 DPI 自动缩放（避免 150%/200% 屏下界面过大）
    # - 顶部已通过 QT_SCALE_FACTOR=1.6 设置中等缩放
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    # ===== OpenGL 硬件渲染加速 =====
    # 必须在 QApplication 创建之前设置
    try:
        QApplication.setAttribute(Qt.AA_UseDesktopOpenGL, True)
    except Exception:
        # 旧版 Qt 可能没有这个属性，忽略
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("第一试卷网下载器")

    client = Aria2Client()
    if config.ARIA2_EXE.exists():
        client.start_server()

    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
