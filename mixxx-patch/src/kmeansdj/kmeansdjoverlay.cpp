#include "kmeansdj/kmeansdjoverlay.h"

#include <QPainter>
#include <QPainterPath>
#include <QWidget>

#include "kmeansdj/kmeansdjbridge.h"
#include "kmeansdj/kmeansdjmodel.h"

namespace kmeansdj {

namespace {

// Maps a span along the track ([from, to] in 0..1) to a rectangle across
// `thickness` pixels at the bottom (horizontal) or right (vertical) edge.
QRectF bandRect(const QRect& rect, Qt::Orientation orientation,
        double from, double to, double thickness) {
    if (orientation == Qt::Horizontal) {
        const double x0 = rect.left() + from * rect.width();
        const double x1 = rect.left() + to * rect.width();
        return QRectF(x0, rect.bottom() + 1 - thickness, x1 - x0, thickness);
    }
    const double y0 = rect.top() + from * rect.height();
    const double y1 = rect.top() + to * rect.height();
    return QRectF(rect.right() + 1 - thickness, y0, thickness, y1 - y0);
}

QLineF crossLine(const QRect& rect, Qt::Orientation orientation, double at) {
    if (orientation == Qt::Horizontal) {
        const double x = rect.left() + at * rect.width();
        return QLineF(x, rect.top(), x, rect.bottom() + 1);
    }
    const double y = rect.top() + at * rect.height();
    return QLineF(rect.left(), y, rect.right() + 1, y);
}

// Small triangle pointing into the waveform from the top (horizontal) or
// left (vertical) edge.
void drawMarker(QPainter* pPainter, const QRect& rect, Qt::Orientation orientation,
        double at, double size, const QColor& color) {
    QPainterPath path;
    if (orientation == Qt::Horizontal) {
        const double x = rect.left() + at * rect.width();
        path.moveTo(x - size, rect.top());
        path.lineTo(x + size, rect.top());
        path.lineTo(x, rect.top() + size * 1.4);
    } else {
        const double y = rect.top() + at * rect.height();
        path.moveTo(rect.left(), y - size);
        path.lineTo(rect.left(), y + size);
        path.lineTo(rect.left() + size * 1.4, y);
    }
    path.closeSubpath();
    pPainter->fillPath(path, color);
    pPainter->setPen(QPen(QColor(0, 0, 0, 160), 1));
    pPainter->drawPath(path);
}

} // namespace

void connectOverview(QWidget* pWidget) {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    auto repaint = [pWidget]() { pWidget->update(); };
    Model* pModel = pBridge->model();
    QObject::connect(pModel, &Model::structuresChanged, pWidget, repaint);
    QObject::connect(pModel, &Model::assistChanged, pWidget, repaint);
    QObject::connect(pModel, &Model::highlightChanged, pWidget, repaint);
    QObject::connect(pBridge, &KmeansDjBridge::armChanged, pWidget, repaint);
}

void paintOverview(QPainter* pPainter,
        const QString& group,
        int trackId,
        double durationSec,
        const QRect& rect,
        Qt::Orientation orientation) {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge || trackId < 0 || durationSec <= 0 || rect.isEmpty()) {
        return;
    }
    const Model* pModel = pBridge->model();
    const Structure* pStructure = pModel->structureFor(group, trackId);
    if (!pStructure) {
        return;
    }
    pPainter->save();
    pPainter->setRenderHint(QPainter::Antialiasing, true);

    const int across = orientation == Qt::Horizontal ? rect.height() : rect.width();
    const double thickness = qMax(4.0, across * 0.14);

    // Phrase band and faint phrase boundaries across the whole waveform.
    for (const Phrase& phrase : pStructure->phrases) {
        const double from = qBound(0.0, phrase.startSec / durationSec, 1.0);
        const double to = qBound(0.0, phrase.endSec / durationSec, 1.0);
        if (to <= from) {
            continue;
        }
        QColor color = phraseColor(phrase.label);
        color.setAlphaF(static_cast<float>(0.45 + 0.55 * qBound(0.0, phrase.energy, 1.0)));
        pPainter->fillRect(bandRect(rect, orientation, from, to, thickness), color);
        pPainter->setPen(QPen(QColor(255, 255, 255, 45), 1));
        pPainter->drawLine(crossLine(rect, orientation, from));
    }

    const AssistData& assist = pModel->assist();
    const int highlighted = pModel->highlightedOption();
    const double markerSize = qMax(3.0, across * 0.09);
    const bool isLeader = trackId == assist.leaderTrackId &&
            group == pBridge->currentDeckGroup();
    const bool isTarget = trackId == assist.targetId && !isLeader;

    // Exit points on the playing deck, entry points on the target deck.
    if (isLeader || isTarget) {
        for (int i = assist.options.size() - 1; i >= 0; --i) {
            const Option& option = assist.options.at(i);
            const double sec = isLeader ? option.boundarySec : option.entrySec;
            const double at = qBound(0.0, sec / durationSec, 1.0);
            const bool hot = i == highlighted;
            if (hot) {
                pPainter->setPen(QPen(QColor(255, 214, 10, 220), 2));
                pPainter->drawLine(crossLine(rect, orientation, at));
            }
            drawMarker(pPainter, rect, orientation, at,
                    hot ? markerSize * 1.5 : markerSize,
                    hot ? QColor(255, 214, 10) : QColor(255, 255, 255, 190));
        }
    }

    // The armed launch: where the playing deck will hand over.
    if (pBridge->isArmed() && group == pBridge->armedLeader()) {
        const double at = qBound(0.0, pBridge->armedAtSec() / durationSec, 1.0);
        pPainter->setPen(QPen(QColor(0, 229, 255, 230), 2, Qt::DashLine));
        pPainter->drawLine(crossLine(rect, orientation, at));
        drawMarker(pPainter, rect, orientation, at, markerSize * 1.5, QColor(0, 229, 255));
    }
    pPainter->restore();
}

} // namespace kmeansdj
