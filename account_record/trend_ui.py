"""资产趋势界面：把 snapshots.json 画成折线图。

* ``TrendChart``：纯 QPainter 画的折线图控件（不依赖 QtCharts），跟随深浅主题；
* ``AssetTrendPanel``：每个指标一个正方形小方块，按网格排列；可拖动方块标题左侧的
  ``⠿`` 调整顺序，也可逐个隐藏 / 重新显示，偏好存在 plugin_data 下，离线报告同步使用；
* ``AssetTrendInterface``：一条龙侧栏页面，由 sidebar.py 挂到主窗口。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton as _QtPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    CaptionLabel,
    CheckBox,
    ComboBox,
    FluentIcon,
    PushButton,
    Slider,
    StrongBodyLabel,
    TransparentPushButton,
    isDarkTheme,
)

from one_dragon.utils.log_utils import log
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface

from . import history, prefs, report, trend

NAV_TEXT = '资产趋势'
OBJECT_NAME = 'account_record_trend_interface'
CHART_MIN_HEIGHT = 140
MAX_CHART_POINTS = 366
"""每个图最多画最近多少天，避免几百个点挤成一团。"""

METRICS: tuple[tuple[str, str], ...] = trend.METRICS


def _palette(style: dict | None = None) -> dict:
    """按深浅主题 + 自定义样式（主色、圆角）给出绘制用的颜色。"""
    dark = isDarkTheme()
    current = style if isinstance(style, dict) else trend.DEFAULT_STYLE
    rgb = trend.hex_to_rgb(current.get('color', ''))
    if rgb is not None:
        base = QColor(*rgb)
    else:
        base = QColor('#60cdff' if dark else '#0f6cbd')
    fill_alpha = 70 if dark else 55
    return {
        'bg': QColor('#1f1f1f' if dark else '#ffffff'),
        'border': QColor('#3a3a3a' if dark else '#e2e2e2'),
        'grid': QColor('#333333' if dark else '#ececec'),
        'text': QColor('#a8a8a8' if dark else '#666666'),
        'strong': QColor('#f0f0f0' if dark else '#1f1f1f'),
        'line': base,
        'fill_top': QColor(base.red(), base.green(), base.blue(), fill_alpha),
        'fill_bottom': QColor(base.red(), base.green(), base.blue(), 0),
        'dot_border': QColor('#1f1f1f' if dark else '#ffffff'),
        'radius': int(current.get('radius', trend.STYLE_RADIUS_DEFAULT)),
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

    def __init__(self, parent: QWidget | None = None, framed: bool = True) -> None:
        super().__init__(parent)
        self._points: list[tuple[str, int]] = []
        self._coords: list[QPointF] = []
        self._selected: int | None = None
        self._key: str = trend.TREND_KEY
        self._framed: bool = framed
        self._style: dict = dict(trend.DEFAULT_STYLE)
        self.setMinimumHeight(CHART_MIN_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_points(self, points: list[tuple[str, int]], key: str) -> None:
        self._points = points
        self._key = key
        self._selected = None
        self.update()

    def set_style(self, style: dict) -> None:
        """更新图表外观（折线/面积/柱状、网格、数据点、主色、圆角）。"""
        self._style = trend.normalize_style(style)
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
        style = self._style
        chart_type = style.get('chart', 'area')
        show_grid = bool(style.get('grid', True))
        show_dots = bool(style.get('dots', True))
        pal = _palette(style)

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        self._coords = []
        if self._framed:
            painter.setPen(QPen(pal['border'], 1))
            painter.setBrush(pal['bg'])
            radius = pal['radius']
            painter.drawRoundedRect(outer, radius, radius)

        base_font = self.font()
        base_font.setPointSizeF(max(8.0, base_font.pointSizeF() - 1))
        painter.setFont(base_font)

        inner = outer.adjusted(12, 12, -12, -8) if self._framed else outer.adjusted(2, 2, -2, -2)
        if not self._points:
            painter.setPen(pal['text'])
            painter.drawText(
                inner,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                '暂无数据：运行一次「账号资产记录」后这里会出现趋势',
            )
            painter.end()
            return

        points = self._points
        values = [value for _, value in points]
        y_min, y_max, tick_values = _nice_axis(values, integer_only=(self._key != 'dinny'))

        metrics = painter.fontMetrics()
        y_labels = [_format_axis(tick, self._key) for tick in tick_values]
        left = 8 + max(metrics.horizontalAdvance(text) for text in y_labels) + 8
        plot = QRectF(
            inner.left() + left,
            inner.top(),
            max(10.0, inner.width() - left - 22),
            max(10.0, inner.height() - 24),
        )

        # 横向网格 + Y 轴刻度；关掉网格时只留底部基线
        last_index = len(tick_values) - 1
        for index, tick in enumerate(tick_values):
            y = plot.bottom() - (tick - y_min) / (y_max - y_min) * plot.height()
            edge = index in (0, last_index)
            if show_grid or index == 0:
                if show_grid:
                    pen_style = Qt.PenStyle.SolidLine if edge else Qt.PenStyle.DashLine
                    painter.setPen(QPen(pal['grid'], 1, pen_style))
                else:
                    painter.setPen(QPen(pal['border'], 1))
                painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(pal['text'])
            painter.drawText(
                QRectF(inner.left(), y - 9, left - 6, 18),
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
        max_labels = max(2, int(plot.width() // 58))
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
                QRectF(x - 28, plot.bottom() + 4, 56, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                short,
            )

        coords = [QPointF(x_at(i), y_at(value)) for i, (_, value) in enumerate(points)]
        self._coords = coords
        if self._selected is not None and not (0 <= self._selected < count):
            self._selected = None

        if chart_type == 'bar':
            # 柱状图：从基线往上画圆角柱
            bar_width = max(2.0, min(20.0, plot.width() / max(1, count) * 0.58))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pal['line'])
            for index, point in enumerate(coords):
                height = max(1.0, plot.bottom() - point.y())
                left_x = point.x() - bar_width / 2
                if left_x < plot.left():
                    left_x = plot.left()
                if left_x + bar_width > plot.right():
                    left_x = plot.right() - bar_width
                bar_rect = QRectF(left_x, point.y(), bar_width, height)
                bar_radius = min(3.0, bar_width / 2)
                painter.drawRoundedRect(bar_rect, bar_radius, bar_radius)
                if height > bar_radius:
                    painter.drawRect(QRectF(left_x, point.y() + bar_radius, bar_width, height - bar_radius))
        else:
            # 折线（面积折线多一层渐变填充）
            if count >= 2:
                line_path = QPainterPath(coords[0])
                for point in coords[1:]:
                    line_path.lineTo(point)

                if chart_type == 'area':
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
        if show_dots or self._selected is not None:
            radius = 3.0 if count <= 40 else 1.8
            painter.setPen(QPen(pal['dot_border'], 1.2))
            painter.setBrush(pal['line'])
            for index, point in enumerate(coords):
                if show_dots or index == self._selected:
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
            label_y = max(plot.top() - 10, latest.y() - 22)
            painter.setPen(pal['strong'])
            painter.drawText(
                QRectF(label_x, label_y, text_width, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                latest_text,
            )
        painter.end()


class _SizeGrip(QWidget):
    """方块右下角的缩放手柄：按住拖动调整这个方块的大小，双击恢复 100%。"""

    SIDE: int = 18

    def __init__(self, panel: 'AssetTrendPanel', key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._panel = panel
        self._key = key
        self._press_global = None
        self._start_scale = trend.SIZE_DEFAULT
        self._base_side = 200.0
        self._dragged = False
        self.setFixedSize(self.SIDE, self.SIDE)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setToolTip('按住拖动调整这个方块的大小，双击恢复 100%')

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor('#8f8f8f' if isDarkTheme() else '#9a9a9a')
        painter.setPen(QPen(color, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        w = float(self.SIDE)
        for offset in (0.0, 5.0, 10.0):
            painter.drawLine(QPointF(w - 3 - offset, w - 3), QPointF(w - 3, w - 3 - offset))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._start_scale = self._panel.tile_scale(self._key)
            parent = self.parentWidget()
            self._base_side = float(max(120, parent.width() if parent is not None else 200))
            self._dragged = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._press_global is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        pos = event.globalPosition().toPoint()
        delta = ((pos.x() - self._press_global.x()) + (pos.y() - self._press_global.y())) / 2.0
        self._dragged = True
        self._panel.preview_size(self._key, self._start_scale + delta / self._base_side)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._press_global is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press_global = None
            if self._dragged:
                self._dragged = False
                self._panel.commit_size()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if event.button() == Qt.MouseButton.LeftButton:
            self._panel.preview_size(self._key, trend.SIZE_DEFAULT)
            self._panel.commit_size()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _TileFrame(QWidget):
    """正方形方块底板：画圆角背景与边框，颜色与圆角取自 _palette(style)。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._style: dict = dict(trend.DEFAULT_STYLE)
        self._grip: QWidget | None = None

    def set_style(self, style: dict) -> None:
        self._style = trend.normalize_style(style)
        self.update()

    def set_grip(self, grip: QWidget) -> None:
        self._grip = grip
        self._place_grip()

    def _place_grip(self) -> None:
        if self._grip is None:
            return
        self._grip.move(max(0, self.width() - self._grip.width() - 4), max(0, self.height() - self._grip.height() - 4))
        self._grip.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._place_grip()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = _palette(self._style)
        radius = float(pal['radius'])
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(pal['border'], 1))
        painter.setBrush(pal['bg'])
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class _DragHandle(QLabel):
    """方块标题左侧的 ``⠿`` 拖动手柄：按住拖动即可调整顺序。"""

    def __init__(self, panel: 'AssetTrendPanel', key: str, parent: QWidget | None = None) -> None:
        super().__init__('⠿', parent)
        self._panel = panel
        self._key = key
        self._press_pos = None
        self._dragging = False
        self.setToolTip('按住拖动调整顺序')
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setContentsMargins(0, 0, 2, 0)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._press_pos is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        pos = event.globalPosition().toPoint()
        if not self._dragging:
            if (pos - self._press_pos).manhattanLength() < QApplication.startDragDistance():
                return
            self._dragging = True
        self._panel.move_dragged_to(self._key, pos)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._press_pos is not None and event.button() == Qt.MouseButton.LeftButton:
            was_dragging = self._dragging
            self._press_pos = None
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if was_dragging:
                self._panel.finish_drag()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _TileGrid(QWidget):
    """正方形小方块的手动网格：按宽度自动决定列数，方块保持 1:1；每个指标可单独放大/缩小。"""

    GAP = 14
    MIN_SIDE = 260
    MAX_SIDE = 420

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tiles: dict[str, QWidget] = {}
        self._order: list[str] = []
        self._hidden: set[str] = set()
        self._columns: int = 0
        self._sizes: dict[str, float] = trend.default_sizes()
        self._cols: int = 1
        self._side: int = 0
        self._cell: int = 0
        self._rects: dict[str, tuple[int, int, int]] = {}
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_columns(self, columns: int) -> None:
        """固定每行列数；0 表示按宽度自动。"""
        self._columns = max(0, int(columns))
        self._reflow()

    def set_sizes(self, sizes: dict[str, float]) -> None:
        """每个指标的边长倍率（键 -> 0.6–2.0）。"""
        self._sizes = trend.normalize_sizes(sizes)
        self._reflow()

    def set_tiles(self, tiles: dict[str, QWidget]) -> None:
        self._tiles = tiles
        self._reflow()

    def set_layout(self, order: list[str], hidden: set[str]) -> None:
        self._order = list(order)
        self._hidden = set(hidden)
        self._reflow()

    def slot_at(self, global_pos) -> int | None:
        """全局坐标最接近哪个可见方块的槽位（按顺序下标）；还没排版时返回 None。"""
        keys = self._visible_keys()
        if not keys or not self._rects:
            return None
        pos = self.mapFromGlobal(global_pos)
        best_index: int | None = None
        best_dist = float('inf')
        for index, key in enumerate(keys):
            rect = self._rects.get(key)
            if rect is None:
                continue
            x, y, side = rect
            cx, cy = x + side / 2, y + side / 2
            dist = (pos.x() - cx) ** 2 + (pos.y() - cy) ** 2
            if dist < best_dist:
                best_dist = dist
                best_index = index
        return best_index

    def _visible_keys(self) -> list[str]:
        return [key for key in self._order if key in self._tiles and key not in self._hidden]

    def _base_side(self, width: int, cols: int) -> int:
        """单个「标准」方块的基准边长；单列时铺满整行宽度。"""
        if cols <= 1:
            return width
        if self._columns > 0:
            return (width - self.GAP * (cols - 1)) // cols
        return min(self.MAX_SIDE, (width - self.GAP * (cols - 1)) // cols)

    def _reflow(self) -> None:
        width = max(1, self.width())
        keys = self._visible_keys()
        visible = set(keys)
        for key, tile in self._tiles.items():
            tile.setVisible(key in visible)
        self._rects = {}
        if not keys:
            self._cols, self._cell, self._side = 1, 0, 0
            self.setFixedHeight(0)
            return

        if self._columns > 0:
            cols = min(self._columns, len(keys))
        else:
            cols = max(1, (width + self.GAP) // (self.MIN_SIDE + self.GAP))
            cols = min(cols, len(keys))
        base = max(140, self._base_side(width, cols))
        self._cols, self._side, self._cell = cols, base, base + self.GAP

        # 流式排版：按当前比例从左到右摆，一行摆不下就换行；行高取该行最高方块
        x, y, row_h = 0, 0, 0
        for key in keys:
            scale = self._sizes.get(key, trend.SIZE_DEFAULT)
            side = max(140, min(width, int(round(base * scale))))
            if x > 0 and x + side > width:
                x = 0
                y += row_h + self.GAP
                row_h = 0
            tile = self._tiles[key]
            tile.setFixedSize(side, side)
            tile.move(x, y)
            self._rects[key] = (x, y, side)
            x += side + self.GAP
            row_h = max(row_h, side)
        self.setFixedHeight(y + row_h)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._reflow()


_SWATCHES_PER_ROW: int = 9
"""样式面板里预设色块的每行个数（18 个预设正好两行）。"""


class _StylePopup(QFrame):
    """「样式」弹出面板：图表类型、主色、网格、数据点、圆角、列数、报告主题。"""

    def __init__(self, panel: 'AssetTrendPanel') -> None:
        super().__init__(panel, Qt.WindowType.Popup)
        self._panel = panel
        self._style: dict = dict(trend.DEFAULT_STYLE)
        self._syncing = False
        self.setObjectName('trendStylePopup')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 10)
        outer.setSpacing(8)
        outer.addWidget(StrongBodyLabel('样式设置', self))

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        row = 0

        grid.addWidget(CaptionLabel('图表类型', self), row, 0)
        self.chart_combo = ComboBox(self)
        for key, label in trend.CHART_TYPES:
            self.chart_combo.addItem(label, userData=key)
        self.chart_combo.setFixedWidth(140)
        grid.addWidget(self.chart_combo, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('主题色', self), row, 0)
        color_box = QVBoxLayout()
        color_box.setSpacing(6)
        swatch_grid = QGridLayout()
        swatch_grid.setHorizontalSpacing(6)
        swatch_grid.setVerticalSpacing(6)
        self._swatches: dict[str, _QtPushButton] = {}
        for index, (color, name) in enumerate(trend.PRESET_COLORS):
            swatch = _QtPushButton(self)
            swatch.setFixedSize(22, 22)
            swatch.setCheckable(True)
            swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch.setToolTip(f'{name} {color}')
            swatch.setAccessibleName(name)
            swatch.clicked.connect(lambda checked=False, c=color: self._pick_color(c))
            self._swatches[color] = swatch
            swatch_grid.addWidget(swatch, index // _SWATCHES_PER_ROW, index % _SWATCHES_PER_ROW)
        swatch_holder = QWidget(self)
        swatch_holder.setLayout(swatch_grid)
        color_box.addWidget(swatch_holder)
        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.default_color_button = TransparentPushButton('默认', self)
        self.default_color_button.setToolTip('跟随主题默认蓝色（浅色 #0f6cbd / 深色 #60cdff）')
        self.default_color_button.setCheckable(True)
        action_row.addWidget(self.default_color_button)
        self.custom_color_button = TransparentPushButton('自定义…', self)
        self.custom_color_button.setToolTip('用取色器选一个自定义主色')
        self.custom_color_button.clicked.connect(self._choose_custom_color)
        action_row.addWidget(self.custom_color_button)
        action_row.addStretch(1)
        color_box.addLayout(action_row)
        grid.addLayout(color_box, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('显示', self), row, 0)
        check_row = QHBoxLayout()
        check_row.setSpacing(14)
        self.grid_check = CheckBox('网格线', self)
        self.dots_check = CheckBox('数据点', self)
        check_row.addWidget(self.grid_check)
        check_row.addWidget(self.dots_check)
        check_row.addStretch(1)
        grid.addLayout(check_row, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('卡片圆角', self), row, 0)
        radius_row = QHBoxLayout()
        radius_row.setSpacing(8)
        self.radius_slider = Slider(Qt.Orientation.Horizontal, self)
        self.radius_slider.setRange(trend.STYLE_RADIUS_MIN, trend.STYLE_RADIUS_MAX)
        self.radius_slider.setFixedWidth(130)
        self.radius_value = CaptionLabel('10 px', self)
        radius_row.addWidget(self.radius_slider)
        radius_row.addWidget(self.radius_value)
        radius_row.addStretch(1)
        grid.addLayout(radius_row, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('每行列数', self), row, 0)
        self.columns_combo = ComboBox(self)
        for value, label in trend.COLUMN_CHOICES:
            self.columns_combo.addItem(label, userData=value)
        self.columns_combo.setFixedWidth(140)
        grid.addWidget(self.columns_combo, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('展示范围', self), row, 0)
        self.days_combo = ComboBox(self)
        for value, label in trend.DAY_CHOICES:
            self.days_combo.addItem(label, userData=value)
        self.days_combo.setFixedWidth(140)
        self.days_combo.setToolTip('图表只画最近这么多天（以最后一条记录那天为终点）')
        grid.addWidget(self.days_combo, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('显示指标', self), row, 0)
        show_box = QGridLayout()
        show_box.setHorizontalSpacing(10)
        show_box.setVerticalSpacing(4)
        self._show_checks: dict[str, CheckBox] = {}
        self._hidden: set[str] = set()
        for index, (key, label) in enumerate(trend.METRICS):
            box = CheckBox(label, self)
            box.setChecked(True)
            box.setToolTip(f'取消勾选后「{label}」不在趋势页与离线报告里展示')
            box.stateChanged.connect(lambda _state, k=key: self._on_show_changed(k))
            show_box.addWidget(box, index // 2, index % 2)
            self._show_checks[key] = box
        grid.addLayout(show_box, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('方块大小', self), row, 0)
        size_box = QVBoxLayout()
        size_box.setSpacing(2)
        self._size_sliders: dict[str, Slider] = {}
        self._size_labels: dict[str, CaptionLabel] = {}
        for key, label in trend.METRICS:
            line = QHBoxLayout()
            line.setSpacing(8)
            name_label = CaptionLabel(label, self)
            name_label.setFixedWidth(78)
            slider = Slider(Qt.Orientation.Horizontal, self)
            slider.setRange(int(round(trend.SIZE_MIN * 100)), int(round(trend.SIZE_MAX * 100)))
            slider.setSingleStep(5)
            slider.setPageStep(10)
            slider.setFixedWidth(112)
            slider.setToolTip(f'调整「{label}」方块的展示面积（60%–200%）')
            value_label = CaptionLabel('100%', self)
            value_label.setFixedWidth(42)
            line.addWidget(name_label)
            line.addWidget(slider)
            line.addWidget(value_label)
            line.addStretch(1)
            size_box.addLayout(line)
            self._size_sliders[key] = slider
            self._size_labels[key] = value_label
            slider.valueChanged.connect(lambda value, k=key: self._on_size_changed(k, value))
        grid.addLayout(size_box, row, 1)
        row += 1

        grid.addWidget(CaptionLabel('报告主题', self), row, 0)
        self.theme_combo = ComboBox(self)
        for key, label in trend.REPORT_THEMES:
            self.theme_combo.addItem(label, userData=key)
        self.theme_combo.setFixedWidth(140)
        grid.addWidget(self.theme_combo, row, 1)
        outer.addLayout(grid)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.reset_button = TransparentPushButton('重置样式', self)
        self.reset_button.clicked.connect(panel.reset_style)
        footer.addWidget(self.reset_button)
        outer.addLayout(footer)

        self.default_color_button.clicked.connect(lambda: self._pick_color(''))
        self.chart_combo.currentIndexChanged.connect(self._on_changed)
        self.columns_combo.currentIndexChanged.connect(self._on_changed)
        self.days_combo.currentIndexChanged.connect(self._on_changed)
        self.theme_combo.currentIndexChanged.connect(self._on_changed)
        self.grid_check.stateChanged.connect(self._on_changed)
        self.dots_check.stateChanged.connect(self._on_changed)
        self.radius_slider.valueChanged.connect(self._on_changed)
        self._paint_swatches()

    def sync_theme(self) -> None:
        """弹窗底色与色块描边跟随深浅主题。"""
        dark = isDarkTheme()
        bg = '#252525' if dark else '#ffffff'
        border = '#3c3c3c' if dark else '#e2e2e2'
        self.setStyleSheet(
            f'#trendStylePopup {{ background: {bg}; border: 1px solid {border}; border-radius: 8px; }}'
        )
        self._paint_swatches()

    def _paint_swatches(self) -> None:
        ring = '#ffffff' if isDarkTheme() else '#1f1f1f'
        for color, swatch in self._swatches.items():
            swatch.setStyleSheet(
                f'QPushButton {{ background: {color}; border: 2px solid transparent; border-radius: 11px; }}'
                f'QPushButton:checked {{ border: 2px solid {ring}; }}'
            )

    def set_style(self, style: dict) -> None:
        """把样式同步进控件，不触发回调。"""
        self._style = trend.normalize_style(style)
        self._syncing = True
        try:
            chart_index = self.chart_combo.findData(self._style['chart'])
            self.chart_combo.setCurrentIndex(chart_index if chart_index >= 0 else 0)
            columns_index = self.columns_combo.findData(self._style['columns'])
            self.columns_combo.setCurrentIndex(columns_index if columns_index >= 0 else 0)
            days_index = self.days_combo.findData(self._style['days'])
            self.days_combo.setCurrentIndex(days_index if days_index >= 0 else 0)
            theme_index = self.theme_combo.findData(self._style['theme'])
            self.theme_combo.setCurrentIndex(theme_index if theme_index >= 0 else 0)
            self.grid_check.setChecked(bool(self._style['grid']))
            self.dots_check.setChecked(bool(self._style['dots']))
            self.radius_slider.setValue(int(self._style['radius']))
            self.radius_value.setText(f"{self._style['radius']} px")
            sizes = self._style.get('sizes', {})
            for key, slider in self._size_sliders.items():
                pct = int(round(float(sizes.get(key, trend.SIZE_DEFAULT)) * 100))
                slider.setValue(pct)
                self._size_labels[key].setText(f'{pct}%')
            color = self._style['color']
            self.default_color_button.setChecked(color == '')
            for preset, swatch in self._swatches.items():
                swatch.setChecked(preset == color)
        finally:
            self._syncing = False

    def set_hidden(self, hidden) -> None:
        """同步各指标「显示」勾选状态（勾上=展示，取消=隐藏），不触发回调。"""
        self._hidden = set(trend.normalize_hidden(hidden))
        self._syncing = True
        try:
            for key, box in self._show_checks.items():
                box.setChecked(key not in self._hidden)
        finally:
            self._syncing = False

    def _on_show_changed(self, key: str) -> None:
        """勾掉某个指标就隐藏它，重新勾上就恢复展示。"""
        if self._syncing:
            return
        if self._show_checks[key].isChecked():
            self._panel.show_metric(key)
        else:
            self._panel.hide_metric(key)

    def _pick_color(self, color: str) -> None:
        self._style['color'] = trend.normalize_color(color)
        self.set_style(self._style)
        self._panel.apply_style(self._style)

    def _choose_custom_color(self) -> None:
        current = self._style.get('color') or ''
        rgb = trend.hex_to_rgb(current)
        if rgb is None:
            rgb = trend.hex_to_rgb(_palette()['line'].name())
        chosen = QColorDialog.getColor(QColor(*rgb), self, '选择主题色')
        if chosen.isValid():
            self._pick_color(chosen.name())

    def _on_size_changed(self, key: str, value: int) -> None:
        pct = int(value)
        self._size_labels[key].setText(f'{pct}%')
        if self._syncing:
            return
        sizes = dict(self._style.get('sizes', {}))
        sizes[key] = round(pct / 100.0, 2)
        style = dict(self._style)
        style['sizes'] = sizes
        self._style = trend.normalize_style(style)
        self._panel.apply_style(self._style)

    def _on_changed(self, *_args) -> None:
        if self._syncing:
            return
        style = {
            'chart': self.chart_combo.currentData(),
            'color': self._style.get('color', ''),
            'grid': self.grid_check.isChecked(),
            'dots': self.dots_check.isChecked(),
            'radius': int(self.radius_slider.value()),
            'columns': self.columns_combo.currentData(),
            'days': self.days_combo.currentData(),
            'sizes': dict(self._style.get('sizes', {})),
            'theme': self.theme_combo.currentData(),
        }
        self._style = trend.normalize_style(style)
        self.radius_value.setText(f"{self._style['radius']} px")
        self._panel.apply_style(self._style)


class AssetTrendPanel(QWidget):
    """侧栏页面内容：标题与工具条、正方形指标方块网格、页脚。"""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._records: list[dict] = []
        self._charts: dict[str, TrendChart] = {}
        self._latest_labels: dict[str, StrongBodyLabel] = {}
        self._delta_labels: dict[str, CaptionLabel] = {}
        self._tiles: dict[str, QWidget] = {}
        try:
            order, hidden = prefs.load_prefs(ctx)
        except Exception:
            log.warning('资产趋势：读取展示偏好失败，按默认处理', exc_info=True)
            order, hidden = list(trend.DEFAULT_ORDER), []
        try:
            style = prefs.load_style(ctx)
        except Exception:
            log.warning('资产趋势：读取样式偏好失败，按默认处理', exc_info=True)
            style = dict(trend.DEFAULT_STYLE)
        self._order: list[str] = trend.normalize_order(order)
        self._hidden: set[str] = set(trend.normalize_hidden(hidden))
        self._style: dict = trend.normalize_style(style)
        self._style_popup: _StylePopup | None = None
        self._build_ui()
        self._apply_style(self._style)
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = StrongBodyLabel('资产趋势', self)
        header.addWidget(title)
        header.addStretch(1)
        self.style_button = PushButton('样式', self)
        self.style_button.setToolTip('自定义图表类型、主题色、网格线、数据点、圆角、列数、展示范围、显示指标、方块大小与报告主题')
        self.style_button.clicked.connect(self._toggle_style_popup)
        header.addWidget(self.style_button)
        self.reset_button = TransparentPushButton('恢复默认', self)
        self.reset_button.setToolTip('恢复默认顺序、显示全部指标并重置样式')
        self.reset_button.clicked.connect(self.reset_prefs)
        header.addWidget(self.reset_button)
        self.refresh_button = PushButton('刷新', self)
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        self.report_button = PushButton('打开趋势报告', self)
        self.report_button.clicked.connect(self._open_report)
        header.addWidget(self.report_button)
        layout.addLayout(header)

        self.hint_label = CaptionLabel(
            '数据来自 plugin_data/account_record/snapshots.json；同一天多次记录只取最后一次有效值。'
            '拖动方块标题左侧的 ⠿ 调整顺序，拖动右下角斜纹调整方块大小（双击恢复 100%），'
            '点「隐藏」收起指标，点「样式」自定义图表外观并勾选要展示的指标；'
            '顺序、显隐、大小与样式会同步到离线报告。点击图上任意位置可查看当天具体数值。',
            self,
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        self.hidden_bar = QWidget(self)
        self._hidden_layout = QHBoxLayout(self.hidden_bar)
        self._hidden_layout.setContentsMargins(0, 0, 0, 0)
        self._hidden_layout.setSpacing(6)
        self.hidden_bar.setVisible(False)
        layout.addWidget(self.hidden_bar)

        self._grid = _TileGrid(self)
        for key, label in METRICS:
            self._tiles[key] = self._build_tile(key, label)
        self._grid.set_tiles(self._tiles)
        layout.addWidget(self._grid)

        self.footer_label = CaptionLabel('', self)
        layout.addWidget(self.footer_label)
        layout.addStretch(1)

        self._apply_layout()

    def _build_tile(self, key: str, label: str) -> QWidget:
        tile = _TileFrame(self._grid)
        tile_layout = QVBoxLayout(tile)
        tile_layout.setContentsMargins(10, 6, 10, 8)
        tile_layout.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(4)
        handle = _DragHandle(self, key, tile)
        top.addWidget(handle)
        top.addWidget(StrongBodyLabel(label, tile))
        top.addStretch(1)
        hide_button = TransparentPushButton('隐藏', tile)
        hide_button.setToolTip('隐藏这个指标，可在顶部重新显示')
        hide_button.clicked.connect(lambda checked=False, k=key: self.hide_metric(k))
        top.addWidget(hide_button)
        tile_layout.addLayout(top)

        info = QHBoxLayout()
        info.setSpacing(6)
        latest = StrongBodyLabel('', tile)
        info.addWidget(latest)
        delta = CaptionLabel('', tile)
        info.addWidget(delta)
        info.addStretch(1)
        tile_layout.addLayout(info)

        chart = TrendChart(tile, framed=False)
        tile_layout.addWidget(chart, 1)

        grip = _SizeGrip(self, key, tile)
        if hasattr(tile, 'set_grip'):
            tile.set_grip(grip)
        self._charts[key] = chart
        self._latest_labels[key] = latest
        self._delta_labels[key] = delta
        return tile

    # ---------- 顺序与显隐 ----------

    def _apply_layout(self) -> None:
        """把当前顺序与隐藏集合同步到网格和「已隐藏」工具条。"""
        self._grid.set_layout(self._order, self._hidden)
        self._rebuild_hidden_bar()
        if self._style_popup is not None:
            self._style_popup.set_hidden(self._hidden)

    def _rebuild_hidden_bar(self) -> None:
        while self._hidden_layout.count():
            item = self._hidden_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        hidden_keys = [key for key in self._order if key in self._hidden]
        if not hidden_keys:
            self.hidden_bar.setVisible(False)
            return
        self._hidden_layout.addWidget(CaptionLabel('已隐藏：', self.hidden_bar))
        for key in hidden_keys:
            button = TransparentPushButton(f'显示「{trend.metric_label(key)}」', self.hidden_bar)
            button.clicked.connect(lambda checked=False, k=key: self.show_metric(k))
            self._hidden_layout.addWidget(button)
        self._hidden_layout.addStretch(1)
        self.hidden_bar.setVisible(True)

    def _persist(self) -> None:
        """保存顺序、显隐与样式，并重写离线报告。"""
        hidden_in_order = [key for key in self._order if key in self._hidden]
        self._order, saved_hidden = prefs.save_prefs(self.ctx, self._order, hidden_in_order)
        self._hidden = set(saved_hidden)
        self._style = prefs.save_style(self.ctx, self._style)
        try:
            report.write_report(self.ctx)
        except Exception:
            log.warning('资产趋势：偏好变更后重写报告失败', exc_info=True)

    # ---------- 样式 ----------

    def _apply_style(self, style: dict) -> None:
        """把样式应用到所有方块、图表与网格（不落盘）。"""
        days_changed = self._style.get('days') != trend.normalize_style(style).get('days')
        self._style = trend.normalize_style(style)
        for tile in self._tiles.values():
            if hasattr(tile, 'set_style'):
                tile.set_style(self._style)
        for chart in self._charts.values():
            chart.set_style(self._style)
        self._grid.set_columns(self._style['columns'])
        self._grid.set_sizes(self._style['sizes'])
        if self._style_popup is not None:
            self._style_popup.set_style(self._style)
        if days_changed:
            self._redraw()

    def apply_style(self, style: dict) -> None:
        """应用并保存样式，同时重写离线报告。"""
        self._apply_style(style)
        self._persist()

    def reset_style(self) -> None:
        """只把样式恢复为默认值。"""
        self._apply_style(dict(trend.DEFAULT_STYLE))
        self._persist()

    # ---------- 单个方块大小 ----------

    def tile_scale(self, key: str) -> float:
        """某个指标当前的边长倍率。"""
        return float(self._style.get('sizes', {}).get(key, trend.SIZE_DEFAULT))

    def preview_size(self, key: str, scale: float) -> None:
        """拖动缩放手柄时即时调整某个指标的大小（不落盘）。"""
        sizes = dict(self._style.get('sizes', {}))
        sizes[key] = scale
        style = dict(self._style)
        style['sizes'] = sizes
        self._apply_style(style)

    def commit_size(self) -> None:
        """松开手柄 / 双击复位后保存大小并重写报告。"""
        self._persist()

    def _toggle_style_popup(self) -> None:
        popup = self._style_popup
        if popup is not None and popup.isVisible():
            popup.hide()
            return
        if popup is None:
            self._style_popup = popup = _StylePopup(self)
        popup.sync_theme()
        popup.set_style(self._style)
        popup.set_hidden(self._hidden)
        popup.adjustSize()
        anchor = self.style_button.mapToGlobal(QPoint(self.style_button.width() - popup.width(), self.style_button.height() + 6))
        screen = QApplication.screenAt(anchor)
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 6, min(anchor.x(), area.right() - popup.width() - 6))
            y = max(area.top() + 6, min(anchor.y(), area.bottom() - popup.height() - 6))
            anchor = QPoint(x, y)
        popup.move(anchor)
        popup.show()

    def hide_metric(self, key: str) -> None:
        if key in self._hidden:
            return
        self._hidden.add(key)
        self._apply_layout()
        self._persist()

    def show_metric(self, key: str) -> None:
        if key not in self._hidden:
            return
        self._hidden.discard(key)
        self._apply_layout()
        self._persist()

    def reset_prefs(self) -> None:
        self._order = list(trend.DEFAULT_ORDER)
        self._hidden = set()
        self._apply_layout()
        self._apply_style(dict(trend.DEFAULT_STYLE))
        self._persist()

    def move_dragged_to(self, key: str, global_pos) -> None:
        """拖动过程中把 key 移到指针所在槽位。"""
        visible = [k for k in self._order if k not in self._hidden]
        if key not in visible:
            return
        slot = self._grid.slot_at(global_pos)
        if slot is None:
            return
        target = max(0, min(len(visible) - 1, slot))
        current = visible.index(key)
        if target == current:
            return
        visible.insert(target, visible.pop(current))
        self._order = trend.merge_visible_order(self._order, self._hidden, visible)
        self._apply_layout()

    def finish_drag(self) -> None:
        self._persist()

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
            series = trend.recent_series(
                trend.daily_series(self._records, key),
                int(self._style.get('days', trend.DAY_DEFAULT)),
            )[-MAX_CHART_POINTS:]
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
