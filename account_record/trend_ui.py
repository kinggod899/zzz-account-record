"""资产趋势界面：把 snapshots.json 画成折线图。

* ``TrendChart``：纯 QPainter 画的折线图控件（不依赖 QtCharts），跟随深浅主题；
* ``AssetTrendPanel``：依次展示全部指标（可抽次数 / 菲林 / 母带 / 丁尼 / 月卡剩余天数），
  每个指标一张折线图 + 最新值 + 较上次变化；
* ``AssetTrendInterface``：一条龙侧栏页面，由 sidebar.py 挂到主窗口。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    FluentIcon,
    PushButton,
    StrongBodyLabel,
    isDarkTheme,
)

from one_dragon.utils.log_utils import log
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface

from . import history, report, trend

NAV_TEXT = '资产趋势'
OBJECT_NAME = 'account_record_trend_interface'
CHART_MIN_HEIGHT = 230
MAX_CHART_POINTS = 90
"""每个图最多画最近多少天，避免几百个点挤成一团。"""

METRICS: tuple[tuple[str, str], ...] = (
    ('pulls', '可抽次数'),
    ('film', '菲林'),
    ('tape', '母带'),
    ('dinny', '丁尼'),
    ('monthly_days', '月卡剩余天数'),
)


def _palette() -> dict[str, QColor]:
    dark = isDarkTheme()
    return {
        'bg': QColor('#1f1f1f' if dark else '#ffffff'),
        'border': QColor('#3a3a3a' if dark else '#e2e2e2'),
        'grid': QColor('#333333' if dark else '#ececec'),
        'text': QColor('#a8a8a8' if dark else '#666666'),
        'strong': QColor('#f0f0f0' if dark else '#1f1f1f'),
        'line': QColor('#60cdff' if dark else '#0f6cbd'),
        'fill_top': QColor(96, 205, 255, 70) if dark else QColor(15, 108, 189, 55),
        'fill_bottom': QColor(96, 205, 255, 0) if dark else QColor(15, 108, 189, 0),
        'dot_border': QColor('#1f1f1f' if dark else '#ffffff'),
    }


def _format_axis(value: float, key: str) -> str:
    """坐标轴刻度文字：丁尼用「万」缩写，其余取整加千分位。"""
    if key == 'dinny' and abs(value) >= 10000:
        text = f'{value / 10000:.1f}'.rstrip('0').rstrip('.')
        return f'{text}万'
    return f'{value:,.0f}'


def _format_value(value: int) -> str:
    return f'{value:,}'


def _nice_axis(values: list[int], integer_only: bool) -> tuple[float, float, list[float]]:
    """算出一组好看的 Y 轴刻度：步长取 1/2/2.5/5×10^n，非丁尼指标至少为 1。"""
    low, high = float(min(values)), float(max(values))
    if high == low:
        delta = max(1.0, abs(high) * 0.1)
        low, high = low - delta, high + delta
    raw = (high - low) / 4
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    norm = raw / magnitude
    if norm <= 1:
        step = 1.0
    elif norm <= 2:
        step = 2.0
    elif norm <= 2.5:
        step = 2.5
    elif norm <= 5:
        step = 5.0
    else:
        step = 10.0
    step *= magnitude
    if integer_only:
        step = max(1.0, float(round(step)))
    y_min = math.floor(low / step) * step
    y_max = math.ceil(high / step) * step
    if y_min < 0 and min(values) >= 0:
        y_min = 0.0
    if y_max <= y_min:
        y_max = y_min + step
    ticks: list[float] = []
    value = y_min
    while value <= y_max + step * 0.001:
        ticks.append(round(value, 6))
        value += step
    if ticks[-1] < y_max - step * 0.001:
        ticks.append(y_max)
    return y_min, y_max, ticks


class TrendChart(QWidget):
    """折线图控件：网格、Y 轴刻度、折线、面积填充、最新值标注。

    点击图上任意位置会选中最近的数据点，画出竖向参考线和带具体日期/数值的标签。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points: list[tuple[str, int]] = []
        self._coords: list[QPointF] = []
        self._selected: int | None = None
        self._key: str = trend.TREND_KEY
        self.setMinimumHeight(CHART_MIN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_points(self, points: list[tuple[str, int]], key: str) -> None:
        self._points = points
        self._selected = None
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        """点击选择最近的数据点并显示具体数字。"""
        if event.button() == Qt.MouseButton.LeftButton and self._coords and self._points:
            click_x = event.position().x()
            nearest = min(range(len(self._coords)), key=lambda i: abs(self._coords[i].x() - click_x))
            self._selected = nearest
            self.update()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = _palette()

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        self._coords = []
        painter.setPen(QPen(pal['border'], 1))
        painter.setBrush(pal['bg'])
        painter.drawRoundedRect(outer, 10, 10)

        base_font = self.font()
        base_font.setPointSizeF(max(8.0, base_font.pointSizeF() - 1))
        painter.setFont(base_font)

        inner = outer.adjusted(16, 14, -16, -10)
        if not self._points:
            painter.setPen(pal['text'])
            painter.drawText(
                inner,
                Qt.AlignmentFlag.AlignCenter,
                '暂无数据：运行一次「账号资产记录」后这里会出现趋势',
            )
            painter.end()
            return

        points = self._points
        values = [value for _, value in points]
        y_min, y_max, tick_values = _nice_axis(values, integer_only=(self._key != 'dinny'))

        metrics = painter.fontMetrics()
        y_labels = [_format_axis(tick, self._key) for tick in tick_values]
        left = 14 + max(metrics.horizontalAdvance(text) for text in y_labels) + 10
        plot = QRectF(inner.left() + left, inner.top(), max(10.0, inner.width() - left), max(10.0, inner.height() - 28))

        # 横向网格 + Y 轴刻度
        last_index = len(tick_values) - 1
        for index, tick in enumerate(tick_values):
            y = plot.bottom() - (tick - y_min) / (y_max - y_min) * plot.height()
            edge = index in (0, last_index)
            painter.setPen(QPen(pal['grid'], 1, Qt.PenStyle.SolidLine if edge else Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(pal['text'])
            painter.drawText(
                QRectF(inner.left(), y - 9, left - 8, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                y_labels[index],
            )

        count = len(points)

        def x_at(index: int) -> float:
            if count == 1:
                return plot.center().x()
            return plot.left() + plot.width() * index / (count - 1)

        def y_at(value: int) -> float:
            ratio = (value - y_min) / (y_max - y_min)
            return plot.bottom() - ratio * plot.height()

        # X 轴日期标签：按宽度挑间隔，首尾一定显示
        max_labels = max(2, int(plot.width() // 64))
        if count <= max_labels:
            label_indices = set(range(count))
        else:
            step = (count - 1) / (max_labels - 1)
            label_indices = {int(round(step * i)) for i in range(max_labels)}
        painter.setPen(pal['text'])
        for index in sorted(label_indices):
            day = points[index][0]
            short = day[5:] if len(day) >= 10 else day
            x = x_at(index)
            painter.drawText(
                QRectF(x - 30, plot.bottom() + 5, 60, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                short,
            )

        coords = [QPointF(x_at(i), y_at(value)) for i, (_, value) in enumerate(points)]
        self._coords = coords
        if self._selected is not None and not (0 <= self._selected < count):
            self._selected = None

        # 折线 + 面积填充
        if count >= 2:
            line_path = QPainterPath(coords[0])
            for point in coords[1:]:
                line_path.lineTo(point)

            fill_path = QPainterPath(line_path)
            fill_path.lineTo(QPointF(coords[-1].x(), plot.bottom()))
            fill_path.lineTo(QPointF(coords[0].x(), plot.bottom()))
            fill_path.closeSubpath()
            gradient = QLinearGradient(0, plot.top(), 0, plot.bottom())
            gradient.setColorAt(0.0, pal['fill_top'])
            gradient.setColorAt(1.0, pal['fill_bottom'])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(gradient)
            painter.drawPath(fill_path)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(pal['line'], 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(line_path)

        # 数据点
        radius = 3.0 if count <= 40 else 1.8
        painter.setPen(QPen(pal['dot_border'], 1.2))
        painter.setBrush(pal['line'])
        for point in coords:
            painter.drawEllipse(point, radius, radius)

        # 选中的点：竖向参考线 + 高亮圆点 + 日期/数值标签
        if self._selected is not None:
            index = self._selected
            day, value = points[index]
            point = coords[index]
            painter.setPen(QPen(pal['line'], 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(point.x(), plot.top()), QPointF(point.x(), plot.bottom()))
            painter.setPen(QPen(pal['line'], 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, 6.5, 6.5)
            text = f'{day}：{_format_value(value)}'
            box_w = metrics.horizontalAdvance(text) + 16
            box_h = 24
            box_x = min(max(point.x() - box_w / 2, plot.left()), plot.right() - box_w)
            box_y = point.y() - box_h - 10
            if box_y < plot.top() - 8:
                box_y = point.y() + 10
            box = QRectF(box_x, box_y, box_w, box_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pal['strong'])
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(pal['bg'])
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        else:
            # 最新值标注
            latest = coords[-1]
            latest_text = _format_value(values[-1])
            text_width = metrics.horizontalAdvance(latest_text) + 8
            label_x = min(max(latest.x() - text_width / 2, plot.left()), plot.right() - text_width)
            label_y = max(plot.top() - 12, latest.y() - 24)
            painter.setPen(pal['strong'])
            painter.drawText(
                QRectF(label_x, label_y, text_width, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                latest_text,
            )
        painter.end()


class AssetTrendPanel(QWidget):
    """侧栏页面的内容：标题、全部指标的折线图（每项带最新值与较上次变化）。"""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._records: list[dict] = []
        self._charts: dict[str, TrendChart] = {}
        self._latest_labels: dict[str, StrongBodyLabel] = {}
        self._delta_labels: dict[str, CaptionLabel] = {}
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = StrongBodyLabel('资产趋势', self)
        header.addWidget(title)
        header.addStretch(1)
        self.refresh_button = PushButton('刷新', self)
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        self.report_button = PushButton('打开趋势报告', self)
        self.report_button.clicked.connect(self._open_report)
        header.addWidget(self.report_button)
        layout.addLayout(header)

        self.hint_label = CaptionLabel(
            '数据来自 plugin_data/account_record/snapshots.json；同一天多次记录只取最后一次有效值。'
            '点击图上任意位置可查看当天具体数值；「打开趋势报告」会生成离线 HTML 并用默认浏览器打开。',
            self,
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        for key, label in METRICS:
            section = QWidget(self)
            section_layout = QVBoxLayout(section)
            section_layout.setContentsMargins(0, 0, 0, 0)
            section_layout.setSpacing(4)

            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(StrongBodyLabel(label, section))
            row.addStretch(1)
            latest = StrongBodyLabel('', section)
            row.addWidget(latest)
            delta = CaptionLabel('', section)
            row.addWidget(delta)
            section_layout.addLayout(row)

            chart = TrendChart(section)
            section_layout.addWidget(chart)
            layout.addWidget(section)

            self._charts[key] = chart
            self._latest_labels[key] = latest
            self._delta_labels[key] = delta

        self.footer_label = CaptionLabel('', self)
        layout.addWidget(self.footer_label)

    # ---------- 数据 ----------

    def set_ctx(self, ctx) -> None:
        """一条龙切换实例后重新绑定上下文。"""
        self.ctx = ctx
        self.refresh()

    def refresh(self) -> None:
        try:
            self._records = history.load_snapshots(self.ctx)
        except Exception:
            log.warning('资产趋势：读取快照失败', exc_info=True)
            self._records = []
        self._redraw()

    def _open_report(self) -> None:
        """重新生成离线 HTML 报告并用默认浏览器打开。"""
        path = report.write_report(self.ctx)
        if path is None:
            log.warning('资产趋势：生成 HTML 报告失败，无法打开')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _redraw(self) -> None:
        days: set[str] = set()
        for item in self._records:
            day = str(item.get('day') or str(item.get('time', ''))[:10])
            if day:
                days.add(day)

        for key, _label in METRICS:
            series = trend.daily_series(self._records, key)[-MAX_CHART_POINTS:]
            self._charts[key].set_points(series, key)

            latest_label = self._latest_labels[key]
            delta_label = self._delta_labels[key]
            if not series:
                latest_label.setText('—')
                delta_label.setText('暂无记录')
                continue

            latest_value = series[-1][1]
            latest_label.setText(f'最新：{_format_value(latest_value)}')
            if len(series) < 2:
                delta_label.setText('仅一天记录')
                continue
            diff = latest_value - series[-2][1]
            if diff > 0:
                delta_label.setText(f'较上次 +{_format_value(diff)}')
            elif diff < 0:
                delta_label.setText(f'较上次 {_format_value(diff)}')
            else:
                delta_label.setText('较上次 持平')

        if days:
            ordered = sorted(days)
            self.footer_label.setText(f'共 {len(ordered)} 天有记录 · {ordered[0]} ~ {ordered[-1]}')
        else:
            self.footer_label.setText('还没有快照记录。')


class AssetTrendInterface(VerticalScrollInterface):
    """一条龙侧栏页面：资产趋势。"""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(
            content_widget=None,
            object_name=OBJECT_NAME,
            nav_text_cn=NAV_TEXT,
            nav_icon=FluentIcon.DOCUMENT,
            parent=parent,
        )
        self.ctx = ctx
        self._panel: AssetTrendPanel | None = None

    def get_content_widget(self) -> QWidget:
        self._panel = AssetTrendPanel(self.ctx)
        return self._panel

    def on_interface_shown(self) -> None:
        super().on_interface_shown()
        if self._panel is not None:
            self._panel.refresh()

    def update_ctx(self, ctx) -> None:
        """一条龙切换实例后刷新数据。"""
        self.ctx = ctx
        if self._panel is not None:
            self._panel.set_ctx(ctx)
