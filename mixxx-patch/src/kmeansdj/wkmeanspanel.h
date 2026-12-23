#pragma once

#include <QSet>
#include <QString>
#include <QWidget>

class QCheckBox;
class QLabel;
class QListWidget;
class QPushButton;
class QSpinBox;
class QTimer;
class QTreeWidget;
class QTreeWidgetItem;

namespace kmeansdj {

class WKmeansMap;
class PhraseStrip;

/// The k-means DJ panel placed in the skin with <KmeansDJ>:
///  - 2D cluster map (key angle, BPM radius, energy brightness) with the
///    number of clusters / auto-k settings,
///  - recommendation tree: "same cluster" and one folder per other cluster
///    (the best bridges into it); every track loads with one click into a
///    deck that is not playing,
///  - transition assistant: countdown to the next phrase of the playing
///    track, the target's phrases and all suggested transitions, each with a
///    button that schedules the automatic start.
class WKmeansPanel : public QWidget {
    Q_OBJECT
  public:
    explicit WKmeansPanel(QWidget* pParent = nullptr);

  private slots:
    void slotMapChanged();
    void slotTreeChanged();
    void slotAssistChanged();
    void slotTick();
    void slotMessage(const QString& text);

  private:
    QWidget* buildMapColumn();
    QWidget* buildTreeColumn();
    QWidget* buildAssistColumn();
    void selectTarget(int trackId);
    void loadTrack(int trackId);
    void markTarget();

    WKmeansMap* m_pMap;
    QSpinBox* m_pK;
    QCheckBox* m_pAutoK;
    QLabel* m_pMapInfo;
    bool m_updatingSettings;

    QLabel* m_pNowLabel;
    QTreeWidget* m_pTree;
    QSet<QString> m_expanded;
    QSet<QString> m_seenBranches;

    QLabel* m_pWhere;
    QLabel* m_pCountdown;
    QLabel* m_pTargetLabel;
    PhraseStrip* m_pStrip;
    QListWidget* m_pOptions;
    QString m_optionsKey;
    bool m_optionsDirty;
    QWidget* m_pArmedRow;
    QLabel* m_pArmedLabel;
    QLabel* m_pHint;
    QLabel* m_pMessage;
    QLabel* m_pOffline;
    QTimer* m_pTimer;
    QTimer* m_pMessageTimer;
};

} // namespace kmeansdj
