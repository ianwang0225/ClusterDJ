#include "kmeansdj/wkmeansmap.h"

#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QToolTip>
#include <QtMath>

#include "kmeansdj/kmeansdjbridge.h"
#include "kmeansdj/kmeansdjmodel.h"
#include "moc_wkmeansmap.cpp"

namespace kmeansdj {

namespace {

constexpr double kTwoPi = 2.0 * M_PI;
constexpr double kSpoke = kTwoPi / 12.0;

// Deterministic spread around the key spoke so tracks with the same key and
// a similar tempo do not hide each other. Minor keys sit a little
// counter-clockwise of the spoke, major keys a little clockwise.
double jitterFor(int trackId, bool major) {
    quint32 h = static_cast<quint32>(trackId) * 2654435761u;
    h ^= h >> 15;
    const double u = (h % 1000) / 1000.0;  // 0..1
    const double side = major ? 1.0 : -1.0;
    return side * (0.05 + 0.13 * u) * kSpoke * 2.0;
}

void drawOutlinedText(QPainter* pPainter, const QPointF& center, const QString& text,
        const QColor& color) {
    const QFontMetricsF metrics(pPainter->font());
    const double w = metrics.horizontalAdvance(text);
    const QPointF origin(center.x() - w / 2, center.y() + metrics.ascent() / 2 - 1);
    QPainterPath path;
    path.addText(origin, pPainter->font(), text);
    pPainter->setPen(QPen(QColor(10, 12, 16, 230), 3, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    pPainter->setBrush(Qt::NoBrush);
    pPainter->drawPath(path);
    pPainter->fillPath(path, color);
}

} // namespace

WKmeansMap::WKmeansMap(QWidget* pParent)
        : QWidget(pParent),
          m_hover(-1) {
    setMouseTracking(true);
    setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Expanding);
    if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
        auto repaint = [this]() { update(); };
        connect(pBridge->model(), &Model::mapChanged, this, repaint);
        connect(pBridge->model(), &Model::assistChanged, this, repaint);
    }
}

QSize WKmeansMap::sizeHint() const {
    return QSize(240, 240);
}

QSize WKmeansMap::minimumSizeHint() const {
    return QSize(140, 140);
}

WKmeansMap::Geometry WKmeansMap::geometry() const {
    Geometry g;
    const double side = qMin(width(), height());
    g.center = QPointF(width() / 2.0, height() / 2.0);
    g.radius = side / 2.0 - 14.0;  // room for the key numbers
    g.inner = g.radius * 0.12;     // the slowest tracks do not collapse to a point
    return g;
}

QPointF WKmeansMap::place(double camelot, double t, double jitter) const {
    const Geometry g = geometry();
    // Camelot 12 points up, numbers increase clockwise.
    const double angle = std::fmod(camelot, 12.0) / 12.0 * kTwoPi + jitter;
    const double r = g.inner + qBound(0.0, t, 1.0) * (g.radius - g.inner);
    return QPointF(g.center.x() + r * std::sin(angle), g.center.y() - r * std::cos(angle));
}

QPointF WKmeansMap::pointPosition(int index) const {
    const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    const MapPoint& p = pBridge->model()->map().points.at(index);
    return place(p.camelot, p.t, jitterFor(p.trackId, p.major));
}

int WKmeansMap::pointAt(const QPointF& pos) const {
    const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return -1;
    }
    const auto& points = pBridge->model()->map().points;
    int best = -1;
    double bestDist = 8.0 * 8.0;
    for (int i = 0; i < points.size(); ++i) {
        const QPointF d = pointPosition(i) - pos;
        const double dist = d.x() * d.x() + d.y() * d.y();
        if (dist < bestDist) {
            bestDist = dist;
            best = i;
        }
    }
    return best;
}

void WKmeansMap::paintEvent(QPaintEvent* pEvent) {
    Q_UNUSED(pEvent);
    QPainter painter(this);
    painter.setRenderHint(QPainter::Antialiasing, true);
    painter.fillRect(rect(), QColor(0x14, 0x16, 0x1c));

    const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    const MapData& map = pBridge->model()->map();
    const Geometry g = geometry();
    QFont font = painter.font();
    font.setPixelSize(10);
    painter.setFont(font);

    // Grid: BPM rings and key spokes.
    painter.setBrush(Qt::NoBrush);
    for (const auto& tick : map.ticks) {
        const double r = g.inner + tick.second * (g.radius - g.inner);
        const bool major = tick.first % 20 == 0;
        painter.setPen(QPen(QColor(255, 255, 255, major ? 34 : 16), 1));
        painter.drawEllipse(g.center, r, r);
        if (tick.first % 40 == 0) {
            const double a = kSpoke * 0.5;
            painter.setPen(QColor(120, 126, 140));
            painter.drawText(QPointF(g.center.x() + r * std::sin(a) + 2,
                                     g.center.y() - r * std::cos(a) + 4),
                    QString::number(tick.first));
        }
    }
    painter.setPen(QPen(QColor(255, 255, 255, 40), 1));
    painter.drawEllipse(g.center, g.radius, g.radius);
    for (int n = 1; n <= 12; ++n) {
        painter.setPen(QPen(QColor(255, 255, 255, 22), 1));
        painter.drawLine(place(n, 0.0, 0.0), place(n, 1.0, 0.0));
        const double angle = (n % 12) / 12.0 * kTwoPi;
        const QPointF label(g.center.x() + (g.radius + 8) * std::sin(angle),
                g.center.y() - (g.radius + 8) * std::cos(angle));
        painter.setPen(QColor(150, 156, 170));
        const QString text = QString::number(n);
        const QFontMetricsF metrics(font);
        painter.drawText(QPointF(label.x() - metrics.horizontalAdvance(text) / 2,
                                 label.y() + metrics.ascent() / 2 - 1),
                text);
    }

    if (map.points.isEmpty()) {
        painter.setPen(QColor(140, 146, 160));
        painter.drawText(rect(),
                Qt::AlignCenter | Qt::TextWordWrap,
                QStringLiteral("\u7B49\u5F85\u5F8C\u7AEF\u7684\u5206\u7FA4\u8CC7\u6599\u2026"));
        return;
    }

    // Line from the playing track to the transition target.
    int nowIndex = -1;
    int targetIndex = -1;
    for (int i = 0; i < map.points.size(); ++i) {
        if (map.points.at(i).trackId == map.now) {
            nowIndex = i;
        }
        if (map.points.at(i).trackId == map.target) {
            targetIndex = i;
        }
    }
    if (nowIndex >= 0 && targetIndex >= 0) {
        painter.setPen(QPen(QColor(255, 214, 10, 170), 1.5, Qt::DashLine));
        painter.drawLine(pointPosition(nowIndex), pointPosition(targetIndex));
    }

    // Tracks. Dimmed slightly when something is hovered.
    const double dot = qMax(2.2, g.radius / 70.0);
    for (int i = 0; i < map.points.size(); ++i) {
        const MapPoint& p = map.points.at(i);
        const QPointF pos = pointPosition(i);
        QColor color = withEnergy(paletteColor(p.color), p.energy);
        painter.setPen(Qt::NoPen);
        painter.setBrush(color);
        if (p.major) {
            QPainterPath diamond;
            diamond.moveTo(pos.x(), pos.y() - dot * 1.25);
            diamond.lineTo(pos.x() + dot * 1.25, pos.y());
            diamond.lineTo(pos.x(), pos.y() + dot * 1.25);
            diamond.lineTo(pos.x() - dot * 1.25, pos.y());
            diamond.closeSubpath();
            painter.drawPath(diamond);
        } else {
            painter.drawEllipse(pos, dot, dot);
        }
        if (p.energy < 0) {
            painter.setBrush(Qt::NoBrush);
            painter.setPen(QPen(QColor(255, 255, 255, 90), 1, Qt::DotLine));
            painter.drawEllipse(pos, dot + 1.5, dot + 1.5);
        }
    }

    // Recommendations: rings in the colors of their clusters.
    painter.setBrush(Qt::NoBrush);
    for (int i = 0; i < map.points.size(); ++i) {
        const MapPoint& p = map.points.at(i);
        const bool same = map.same.contains(p.trackId);
        const bool bridge = map.bridges.contains(p.trackId);
        if (!same && !bridge) {
            continue;
        }
        painter.setPen(QPen(paletteColor(p.color).lighter(130), 1.2,
                same ? Qt::SolidLine : Qt::DashLine));
        painter.drawEllipse(pointPosition(i), dot + 3.0, dot + 3.0);
    }
    if (targetIndex >= 0) {
        painter.setPen(QPen(QColor(255, 214, 10), 2));
        painter.drawEllipse(pointPosition(targetIndex), dot + 5.0, dot + 5.0);
    }
    if (nowIndex >= 0) {
        painter.setPen(QPen(Qt::white, 2.2));
        painter.drawEllipse(pointPosition(nowIndex), dot + 5.5, dot + 5.5);
        painter.setPen(QPen(QColor(255, 255, 255, 120), 1));
        painter.drawEllipse(pointPosition(nowIndex), dot + 9.0, dot + 9.0);
    }
    if (m_hover >= 0 && m_hover < map.points.size()) {
        painter.setPen(QPen(QColor(255, 255, 255, 200), 1));
        painter.drawEllipse(pointPosition(m_hover), dot + 3.5, dot + 3.5);
    }

    // Cluster names at their centroids.
    QFont nameFont = font;
    nameFont.setPixelSize(10);
    nameFont.setBold(true);
    painter.setFont(nameFont);
    // Keep the names inside the widget and off each other: try the centroid
    // first, then step up and down by one line until a free spot is found.
    const QFontMetricsF nameMetrics(nameFont);
    QList<QRectF> taken;
    for (const Cluster& c : map.clusters) {
        const QPointF anchor = place(c.camelot, c.t, 0.0);
        const double w = nameMetrics.horizontalAdvance(c.name);
        const double h = nameMetrics.height();
        QPointF best = anchor;
        for (int attempt = 0; attempt < 9; ++attempt) {
            const int step = (attempt + 1) / 2 * (attempt % 2 ? -1 : 1);
            QPointF candidate(anchor.x(), anchor.y() + step * h);
            candidate.setX(qBound(w / 2 + 2, candidate.x(), width() - w / 2 - 2));
            candidate.setY(qBound(h / 2 + 2, candidate.y(), height() - h / 2 - 2));
            const QRectF box(candidate.x() - w / 2 - 2, candidate.y() - h / 2, w + 4, h);
            bool free = true;
            for (const QRectF& other : taken) {
                if (other.intersects(box)) {
                    free = false;
                    break;
                }
            }
            best = candidate;
            if (free) {
                break;
            }
        }
        taken.append(QRectF(best.x() - w / 2 - 2, best.y() - h / 2, w + 4, h));
        drawOutlinedText(&painter, best, c.name, c.hex.lighter(115));
    }

}

void WKmeansMap::mouseMoveEvent(QMouseEvent* pEvent) {
    const int hover = pointAt(pEvent->position());
    if (hover != m_hover) {
        m_hover = hover;
        update();
    }
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (hover < 0 || !pBridge) {
        QToolTip::hideText();
        setCursor(Qt::ArrowCursor);
        return;
    }
    setCursor(Qt::PointingHandCursor);
    const MapPoint& p = pBridge->model()->map().points.at(hover);
    QString cluster;
    for (const Cluster& c : pBridge->model()->map().clusters) {
        if (c.color == p.color) {
            cluster = c.name;
        }
    }
    const QString energy = p.energy < 0
            ? QStringLiteral("\u672A\u8A08\u7B97")
            : QString::number(p.energy, 'f', 2);
    const QString text = QStringLiteral("%1\n%2%3 \u00B7 %4 BPM \u00B7 \u80FD\u91CF %5\n\u7FA4\uFF1A%6\n\u9EDE\u4E00\u4E0B\uFF1A\u8A2D\u70BA\u8981\u63A5\u7684\u6B4C\u3000\u9EDE\u5169\u4E0B\uFF1A\u8F09\u5165")
                                 .arg(pBridge->trackDescription(p.trackId),
                                         QString::number(p.camelot),
                                         p.major ? QStringLiteral("B") : QStringLiteral("A"),
                                         QString::number(p.bpm, 'f', 1),
                                         energy,
                                         cluster);
    QToolTip::showText(pEvent->globalPosition().toPoint(), text, this);
}

void WKmeansMap::mousePressEvent(QMouseEvent* pEvent) {
    if (pEvent->button() != Qt::LeftButton) {
        return;
    }
    const int index = pointAt(pEvent->position());
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (index >= 0 && pBridge) {
        emit trackClicked(pBridge->model()->map().points.at(index).trackId);
    }
}

void WKmeansMap::mouseDoubleClickEvent(QMouseEvent* pEvent) {
    const int index = pointAt(pEvent->position());
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (index >= 0 && pBridge) {
        emit trackDoubleClicked(pBridge->model()->map().points.at(index).trackId);
    }
}

void WKmeansMap::leaveEvent(QEvent* pEvent) {
    Q_UNUSED(pEvent);
    m_hover = -1;
    update();
}

} // namespace kmeansdj
