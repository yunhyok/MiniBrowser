"""One scrollable list of general chats and open Antigravity projects."""
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QLineEdit, QScrollArea, QWidget

from agy_client import same_folder
from agy_widgets import ElideLabel, box, button, label, row, tool


class ProjectSidebar(QWidget):
    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.setObjectName("Rail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(212)
        layout = box(self, (9, 12, 9, 9), 9)
        add = button("프로젝트 추가", tab.choose_project, "folder", True)
        add.setToolTip("다른 폴더 열기 (Ctrl+O)")
        layout.addWidget(add)
        self.search = QLineEdit()
        self.search.setPlaceholderText("프로젝트 및 대화 검색")
        self.search.setAccessibleName("모든 프로젝트와 일반 대화 검색")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.first_match)
        layout.addWidget(self.search)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)
        pane = QWidget()
        self.groups = box(pane, (0, 0, 3, 0), 5)
        self.general = button("프로젝트 없이 대화", tab.open_general_chat, "chat")
        self.groups.addWidget(self.general)
        self.heading = label("열린 프로젝트", "Section")
        self.groups.addWidget(self.heading)
        self.empty = label("일치하는 대화가 없습니다.", "Caption", True)
        self.groups.addWidget(self.empty)
        self.groups.addStretch()
        self.scroll.setWidget(pane)
        footer = row(space=4)
        self.status = ElideLabel("", "Quiet")
        footer.addWidget(self.status, 1)
        self.usage = tool("usage", "사용량 확인", tab.show_usage)
        footer.addWidget(self.usage)
        layout.addLayout(footer)
        self.filter()

    def add(self, project):
        self.groups.insertWidget(0 if project.general else self.groups.count() - 2, project.rail)
        project._filter(self.search.text())
        self.update_groups()

    def remove(self, project):
        self.groups.removeWidget(project.rail)
        project.rail.hide()
        project.rail.deleteLater()
        self.update_groups()

    def filter(self):
        for project in self.tab.projects:
            project._filter(self.search.text())
        self.update_groups()

    def update_groups(self):
        query = self.search.text().strip()
        general = any(p.general for p in self.tab.projects)
        matches = sum(not p.general and not p.rail.isHidden() for p in self.tab.projects)
        count = sum(same_folder(p, str(self.tab.chat_dir)) for p in self.tab.sessions.by_id.values())
        self.general.setText(f"일반 대화 기록 ({count})" if count else "프로젝트 없이 대화")
        self.general.setVisible(not general and (not query or query in self.general.text()))
        self.heading.setVisible(bool(matches))
        self.heading.setText(f"열린 프로젝트   {matches}")
        self.empty.setVisible(bool(query) and all(p.rail.isHidden() for p in self.tab.projects) and self.general.isHidden())

    def first_match(self):
        for project in sorted(self.tab.projects, key=lambda p: not p.general):
            if not project.rail.isHidden():
                if not project._first_match():
                    self.tab.open_project(project.root)
                return
        if not self.general.isHidden():
            self.tab.open_general_chat()

    def select(self, active):
        self.search.clear()
        for project in self.tab.projects:
            name = project.name
            if not project.general and sum(p.name == name for p in self.tab.projects) > 1:
                name = f"{name}  ·  {Path(project.root).parent.name}"
            project.group_name.setText(name.replace("&", "&&"))
            project.group_name.setChecked(project is active)
            if project is not active:
                project.list.clearSelection()
        if active:
            active._refresh_view()
            QTimer.singleShot(0, self._reveal_selection)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().height() != event.oldSize().height():
            QTimer.singleShot(0, self._reveal_selection)

    def _reveal_selection(self):
        active = self.tab.current()
        if not active or not active.rail.isVisible() or self.search.text():
            return
        self.scroll.ensureWidgetVisible(active.group_name, 0, 12)
        items = active.list
        if items.isVisible() and items.currentItem():
            center = items.visualItemRect(items.currentItem()).center()
            y = items.viewport().mapTo(self.scroll.widget(), center).y()
            self.scroll.ensureVisible(0, y, 0, 24)
