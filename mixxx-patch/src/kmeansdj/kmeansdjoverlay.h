#pragma once

#include <QRect>
#include <QString>
#include <Qt>

class QPainter;
class QWidget;

namespace kmeansdj {

/// Repaints `pWidget` whenever phrase structures, transition options or the
/// armed launch change. No-op when the k-means DJ bridge is disabled.
void connectOverview(QWidget* pWidget);

/// Draws the phrase band (intro/build/drop/...) of the track loaded in
/// `group` along the bottom of a waveform overview, plus the suggested exit
/// points (on the playing deck) or entry points (on the deck holding the
/// transition target).
void paintOverview(QPainter* pPainter,
        const QString& group,
        int trackId,
        double durationSec,
        const QRect& rect,
        Qt::Orientation orientation);

} // namespace kmeansdj
