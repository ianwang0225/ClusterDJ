#pragma once

#include <QPointF>
#include <QWidget>

namespace kmeansdj {

/// 2D view of the k-means clusters, drawn like the 3D cylinder seen from
/// above: the angle is the Camelot key (12 at the top, clockwise), the
/// radius is the BPM (log scale), the hue is the cluster and the brightness
/// is the energy. Minor keys are dots, major keys are diamonds.
///
/// Click a track to make it the transition target, double-click to load it
/// into a deck that is not playing.
class WKmeansMap : public QWidget {
    Q_OBJECT
  public:
    explicit WKmeansMap(QWidget* pParent = nullptr);

    QSize sizeHint() const override;
    QSize minimumSizeHint() const override;
    bool hasHeightForWidth() const override {
        return true;
    }
    int heightForWidth(int width) const override {
        return width;
    }

  signals:
    void trackClicked(int trackId);
    void trackDoubleClicked(int trackId);

  protected:
    void paintEvent(QPaintEvent* pEvent) override;
    void mouseMoveEvent(QMouseEvent* pEvent) override;
    void mousePressEvent(QMouseEvent* pEvent) override;
    void mouseDoubleClickEvent(QMouseEvent* pEvent) override;
    void leaveEvent(QEvent* pEvent) override;

  private:
    struct Geometry {
        QPointF center;
        double radius = 1.0;
        double inner = 0.1;
    };
    Geometry geometry() const;
    QPointF place(double camelot, double t, double jitter) const;
    QPointF pointPosition(int index) const;
    int pointAt(const QPointF& pos) const;

    int m_hover;
};

} // namespace kmeansdj
