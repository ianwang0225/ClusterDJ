#include "kmeansdj/wkmeanspanel.h"

#include <QCheckBox>
#include <QDesktopServices>
#include <QUrl>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonObject>
#include <QLabel>
#include <QListWidget>
#include <QPainter>
#include <QPushButton>
#include <QSpinBox>
#include <QTimer>
#include <QToolButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <cmath>
#include <functional>

#include "kmeansdj/kmeansdjbridge.h"
#include "kmeansdj/kmeansdjmodel.h"
#include "kmeansdj/wkmeansmap.h"
#include "moc_wkmeanspanel.cpp"

namespace kmeansdj {

namespace {

constexpr int kTrackIdRole = Qt::UserRole;
constexpr int kBranchRole = Qt::UserRole + 1;

const QString kStyle = QStringLiteral(
        "#KmeansDjPanel { background: #15171d; }"
        "#KmeansDjPanel QLabel { color: #c9ced8; background: transparent; }"
        "#KmeansDjPanel QLabel#KmeansTitle { color: #ffffff; font-weight: bold; }"
        "#KmeansDjPanel QLabel#KmeansMuted { color: #8a90a0; }"
        "#KmeansDjPanel QLabel#KmeansCountdown { color: #ffffff; font-weight: bold; }"
        "#KmeansDjPanel QLabel#KmeansHint { color: #F6BD16; }"
        "#KmeansDjPanel QLabel#KmeansMessage { color: #ff7a6b; }"
        "#KmeansDjPanel QLabel#KmeansOffline { color: #ff7a6b; background: #2a1a1a;"
        "  border: 1px solid #5a2a2a; border-radius: 3px; padding: 2px 6px; }"
        "#KmeansDjPanel QTreeWidget, #KmeansDjPanel QListWidget {"
        "  background: #101216; color: #d6dae2; border: 1px solid #2a2f3b;"
        "  alternate-background-color: #13151a; outline: 0; }"
        "#KmeansDjPanel QTreeWidget::item { padding: 1px 0; }"
        "#KmeansDjPanel QTreeWidget::item:selected { background: #2b3a55; color: #ffffff; }"
        "#KmeansDjPanel QListWidget::item { border-bottom: 1px solid #1f232c; }"
        "#KmeansDjPanel QListWidget::item:selected { background: transparent; }"
        "#KmeansDjPanel QHeaderView::section { background: #1b1e25; color: #8a90a0;"
        "  border: none; padding: 2px 4px; }"
        "#KmeansDjPanel QPushButton, #KmeansDjPanel QToolButton {"
        "  background: #2a2f3b; color: #e6e9ef; border: 1px solid #3a4152;"
        "  border-radius: 3px; padding: 1px 8px; }"
        "#KmeansDjPanel QPushButton:hover, #KmeansDjPanel QToolButton:hover {"
        "  background: #3a4a6a; border-color: #5B8FF9; }"
        "#KmeansDjPanel QPushButton:disabled { color: #00e5ff; background: #10303a;"
        "  border-color: #00b8d4; }"
        "#KmeansDjPanel QPushButton#KmeansCancel { background: #4a2a2a; border-color: #7a3a3a; }"
        "#KmeansDjPanel QSpinBox { background: #101216; color: #e6e9ef;"
        "  border: 1px solid #3a4152; border-radius: 3px; padding: 0 2px; }"
        "#KmeansDjPanel QCheckBox { color: #c9ced8; }"
        "#KmeansDjPanel QWidget#KmeansArmed { background: #10303a;"
        "  border: 1px solid #00b8d4; border-radius: 3px; }"
        "#KmeansDjPanel QWidget#KmeansArmedRow { background: #10303a; }");

QIcon dotIcon(const QColor& color) {
    QPixmap pixmap(10, 10);
    pixmap.fill(Qt::transparent);
    QPainter painter(&pixmap);
    painter.setRenderHint(QPainter::Antialiasing, true);
    painter.setPen(Qt::NoPen);
    painter.setBrush(color);
    painter.drawEllipse(QRectF(1, 1, 8, 8));
    return QIcon(pixmap);
}

QString deckName(const QString& group) {
    // "[Channel2]" -> "Deck 2"
    QString n = group;
    n.remove(QStringLiteral("[Channel")).remove(QChar(']'));
    return QStringLiteral("Deck ") + n;
}

QString loadErrorText(const QString& code) {
    if (code == QStringLiteral("no free deck")) {
        return QStringLiteral("\u6C92\u6709\u7A7A\u7684 deck\uFF1A\u5169\u908A\u90FD\u5728\u64AD\u653E");
    } else if (code == QStringLiteral("track not found")) {
        return QStringLiteral("Mixxx \u66F2\u5EAB\u88E1\u627E\u4E0D\u5230\u9019\u9996\u6B4C");
    }
    return code;
}

QLabel* makeLabel(const QString& text, const QString& objectName, QWidget* pParent) {
    auto* pLabel = new QLabel(text, pParent);
    if (!objectName.isEmpty()) {
        pLabel->setObjectName(objectName);
    }
    return pLabel;
}

} // namespace

/// The target track's phrases with the suggested entry points.
class PhraseStrip : public QWidget {
  public:
    explicit PhraseStrip(QWidget* pParent)
            : QWidget(pParent) {
        setMinimumHeight(18);
        setMaximumHeight(22);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    }

  protected:
    void paintEvent(QPaintEvent*) override {
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing, true);
        painter.fillRect(rect(), QColor(0x10, 0x12, 0x16));
        KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        if (!pBridge) {
            return;
        }
        const AssistData& a = pBridge->model()->assist();
        double duration = a.targetDuration;
        if (duration <= 0 && !a.targetPhrases.isEmpty()) {
            duration = a.targetPhrases.last().endSec;
        }
        if (duration <= 0 || a.targetPhrases.isEmpty()) {
            painter.setPen(QColor(120, 126, 140));
            QFont font = painter.font();
            font.setPixelSize(10);
            painter.setFont(font);
            painter.drawText(rect().adjusted(6, 0, 0, 0),
                    Qt::AlignVCenter | Qt::AlignLeft,
                    QStringLiteral("\u8981\u63A5\u7684\u6B4C\u9084\u6C92\u6709\u6BB5\u843D\u8CC7\u6599"));
            return;
        }
        const double w = width();
        const QRectF band(0, 5, w, height() - 5);
        for (const Phrase& p : a.targetPhrases) {
            const double x0 = p.startSec / duration * w;
            const double x1 = p.endSec / duration * w;
            QColor color = phraseColor(p.label);
            color.setAlphaF(static_cast<float>(0.4 + 0.6 * qBound(0.0, p.energy, 1.0)));
            painter.fillRect(QRectF(x0, band.top(), qMax(1.0, x1 - x0 - 1), band.height()), color);
        }
        const int highlighted = pBridge->model()->highlightedOption();
        for (int i = a.options.size() - 1; i >= 0; --i) {
            const double x = a.options.at(i).entrySec / duration * w;
            const bool hot = i == highlighted;
            QPolygonF triangle;
            const double s = hot ? 5.5 : 3.5;
            triangle << QPointF(x - s, 0) << QPointF(x + s, 0) << QPointF(x, s * 1.4);
            painter.setPen(Qt::NoPen);
            painter.setBrush(hot ? QColor(255, 214, 10) : QColor(255, 255, 255, 190));
            painter.drawPolygon(triangle);
            if (hot) {
                painter.setPen(QPen(QColor(255, 214, 10), 1.5));
                painter.drawLine(QPointF(x, 0), QPointF(x, height()));
            }
        }
    }
};

/// One suggested transition: text plus a "schedule" button. Hovering it
/// highlights the matching markers on the waveform overviews.
class OptionRow : public QWidget {
  public:
    OptionRow(const Option& option, int index, QWidget* pParent)
            : QWidget(pParent),
              m_index(index),
              m_boundarySec(option.boundarySec) {
        auto* pLayout = new QHBoxLayout(this);
        pLayout->setContentsMargins(6, 3, 6, 3);
        pLayout->setSpacing(6);
        auto* pText = new QVBoxLayout();
        pText->setSpacing(0);
        auto* pMain = new QLabel(option.main, this);
        pMain->setObjectName(QStringLiteral("KmeansCountdown"));
        auto* pSub = new QLabel(option.sub, this);
        pSub->setObjectName(QStringLiteral("KmeansMuted"));
        pSub->setWordWrap(true);
        pText->addWidget(pMain);
        pText->addWidget(pSub);
        pLayout->addLayout(pText, 1);
        auto* pScore = new QLabel(QString::number(option.score, 'f', 2), this);
        pScore->setObjectName(QStringLiteral("KmeansMuted"));
        pLayout->addWidget(pScore);
        m_pButton = new QPushButton(QStringLiteral("\u6392\u7A0B"), this);
        m_pButton->setToolTip(QStringLiteral("\u628A\u8981\u63A5\u7684\u6B4C\u8F09\u5165\u6C92\u5728\u64AD\u7684 deck\u3001\u5C0D\u6E96\u5207\u5165\u9EDE\u3001\u958B Sync\uFF0C\u5728\u9019\u500B\u6BB5\u843D\u908A\u754C\u81EA\u52D5\u6309\u4E0B play"));
        m_pButton->setCursor(Qt::PointingHandCursor);
        pLayout->addWidget(m_pButton);
    }
    QPushButton* button() const {
        return m_pButton;
    }
    double boundarySec() const {
        return m_boundarySec;
    }

  protected:
    void enterEvent(QEnterEvent*) override {
        if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
            pBridge->model()->setHighlightedOption(m_index);
        }
    }
    void leaveEvent(QEvent*) override {
        KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        if (pBridge && pBridge->model()->highlightedOption() == m_index) {
            pBridge->model()->setHighlightedOption(-1);
        }
    }

  private:
    int m_index;
    double m_boundarySec;
    QPushButton* m_pButton;
};

WKmeansPanel::WKmeansPanel(QWidget* pParent)
        : QWidget(pParent),
          m_pMap(nullptr),
          m_pK(nullptr),
          m_pAutoK(nullptr),
          m_pMapInfo(nullptr),
          m_updatingSettings(false),
          m_pNowLabel(nullptr),
          m_pTree(nullptr),
          m_pWhere(nullptr),
          m_pCountdown(nullptr),
          m_pTargetLabel(nullptr),
          m_pStrip(nullptr),
          m_pOptions(nullptr),
          m_optionsDirty(false),
          m_pArmedRow(nullptr),
          m_pArmedLabel(nullptr),
          m_pHint(nullptr),
          m_pMessage(nullptr),
          m_pOffline(nullptr),
          m_pTimer(new QTimer(this)),
          m_pMessageTimer(new QTimer(this)) {
    setObjectName(QStringLiteral("KmeansDjPanel"));
    setAttribute(Qt::WA_StyledBackground, true);
    setStyleSheet(kStyle);
    QFont panelFont = font();
    panelFont.setPixelSize(12);
    setFont(panelFont);

    auto* pLayout = new QHBoxLayout(this);
    pLayout->setContentsMargins(6, 4, 6, 4);
    pLayout->setSpacing(8);
    pLayout->addWidget(buildMapColumn(), 0);
    pLayout->addWidget(buildTreeColumn(), 5);
    pLayout->addWidget(buildAssistColumn(), 6);

    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        m_pOffline->setText(QStringLiteral("k-means DJ \u6A4B\u6C92\u6709\u555F\u7528\uFF08\u74B0\u5883\u8B8A\u6578 MIXXX_KMEANSDJ=0\uFF1F\uFF09"));
        m_pOffline->show();
        return;
    }
    Model* pModel = pBridge->model();
    connect(pModel, &Model::mapChanged, this, &WKmeansPanel::slotMapChanged);
    connect(pModel, &Model::treeChanged, this, &WKmeansPanel::slotTreeChanged);
    connect(pModel, &Model::assistChanged, this, &WKmeansPanel::slotAssistChanged);
    connect(pModel, &Model::highlightChanged, m_pStrip, [this]() { m_pStrip->update(); });
    connect(pModel, &Model::message, this, &WKmeansPanel::slotMessage);
    connect(pBridge, &KmeansDjBridge::armChanged, this, &WKmeansPanel::slotTick);
    connect(pBridge, &KmeansDjBridge::armChanged, this, &WKmeansPanel::slotAssistChanged);

    connect(m_pTimer, &QTimer::timeout, this, &WKmeansPanel::slotTick);
    m_pTimer->start(50);
    m_pMessageTimer->setSingleShot(true);
    connect(m_pMessageTimer, &QTimer::timeout, m_pMessage, &QLabel::hide);

    slotMapChanged();
    slotTreeChanged();
    slotAssistChanged();
    // Ask the backend for everything (e.g. after a skin reload).
    pBridge->sendUiAction(QStringLiteral("refresh"));
}

QWidget* WKmeansPanel::buildMapColumn() {
    auto* pColumn = new QWidget(this);
    auto* pLayout = new QVBoxLayout(pColumn);
    pLayout->setContentsMargins(0, 0, 0, 0);
    pLayout->setSpacing(2);

    auto* pHeader = new QHBoxLayout();
    pHeader->setSpacing(4);
    pHeader->addWidget(makeLabel(QStringLiteral("k-means \u5206\u7FA4"), QStringLiteral("KmeansTitle"), pColumn));
    pHeader->addStretch(1);
    pHeader->addWidget(makeLabel(QStringLiteral("k"), QString(), pColumn));
    m_pK = new QSpinBox(pColumn);
    m_pK->setRange(2, 12);
    m_pK->setToolTip(QStringLiteral("\u7FA4\u6578\u3002\u624B\u52D5\u6539 k \u6703\u95DC\u6389\u81EA\u52D5\u9078 k"));
    pHeader->addWidget(m_pK);
    m_pAutoK = new QCheckBox(QStringLiteral("\u81EA\u52D5"), pColumn);
    m_pAutoK->setToolTip(QStringLiteral("\u7528\u8F2A\u5ED3\u4FC2\u6578\u81EA\u52D5\u9078\u7FA4\u6578"));
    pHeader->addWidget(m_pAutoK);
    auto* pWeb = new QToolButton(pColumn);
    pWeb->setText(QStringLiteral("3D"));
    pWeb->setToolTip(QStringLiteral("\u5728\u700F\u89BD\u5668\u6253\u958B 3D \u5206\u7FA4\u5716\uFF08\u5C55\u793A\u7528\uFF09"));
    pWeb->setCursor(Qt::PointingHandCursor);
    connect(pWeb, &QToolButton::clicked, this, []() {
        const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        const int port = pBridge ? pBridge->webPort() : 8000;
        QDesktopServices::openUrl(QUrl(QStringLiteral("http://127.0.0.1:%1/").arg(port)));
    });
    pHeader->addWidget(pWeb);
    pLayout->addLayout(pHeader);

    m_pMap = new WKmeansMap(pColumn);
    m_pMap->setMinimumSize(180, 180);
    pLayout->addWidget(m_pMap, 1);
    m_pMapInfo = makeLabel(QString(), QStringLiteral("KmeansMuted"), pColumn);
    pLayout->addWidget(m_pMapInfo);

    connect(m_pK, &QSpinBox::valueChanged, this, [this](int k) {
        if (m_updatingSettings) {
            return;
        }
        if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
            pBridge->sendUiAction(QStringLiteral("set_k"), QJsonObject{{QStringLiteral("k"), k}});
        }
    });
    connect(m_pAutoK, &QCheckBox::toggled, this, [this](bool on) {
        if (m_updatingSettings) {
            return;
        }
        if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
            pBridge->sendUiAction(QStringLiteral("auto_k"), QJsonObject{{QStringLiteral("on"), on}});
        }
    });
    connect(m_pMap, &WKmeansMap::trackClicked, this, &WKmeansPanel::selectTarget);
    connect(m_pMap, &WKmeansMap::trackDoubleClicked, this, &WKmeansPanel::loadTrack);
    pColumn->setMinimumWidth(230);
    pColumn->setMaximumWidth(360);
    return pColumn;
}

QWidget* WKmeansPanel::buildTreeColumn() {
    auto* pColumn = new QWidget(this);
    auto* pLayout = new QVBoxLayout(pColumn);
    pLayout->setContentsMargins(0, 0, 0, 0);
    pLayout->setSpacing(2);
    auto* pHeader = new QHBoxLayout();
    pHeader->addWidget(makeLabel(QStringLiteral("\u63A8\u85A6\u4E0B\u4E00\u9996"), QStringLiteral("KmeansTitle"), pColumn));
    m_pNowLabel = makeLabel(QString(), QStringLiteral("KmeansMuted"), pColumn);
    m_pNowLabel->setTextFormat(Qt::RichText);
    pHeader->addWidget(m_pNowLabel, 1);
    pLayout->addLayout(pHeader);

    m_pTree = new QTreeWidget(pColumn);
    m_pTree->setColumnCount(5);
    m_pTree->setHeaderLabels({QStringLiteral("\u66F2\u540D"),
            QStringLiteral("\u8ABF"),
            QStringLiteral("BPM"),
            QStringLiteral("\u80FD\u91CF"),
            QString()});
    m_pTree->setRootIsDecorated(true);
    m_pTree->setAlternatingRowColors(true);
    m_pTree->setUniformRowHeights(true);
    m_pTree->setIndentation(14);
    m_pTree->setSelectionMode(QAbstractItemView::SingleSelection);
    m_pTree->setFocusPolicy(Qt::NoFocus);
    QHeaderView* pHeaderView = m_pTree->header();
    pHeaderView->setStretchLastSection(false);
    pHeaderView->setSectionResizeMode(0, QHeaderView::Stretch);
    for (int c = 1; c < 5; ++c) {
        pHeaderView->setSectionResizeMode(c, QHeaderView::ResizeToContents);
    }
    pLayout->addWidget(m_pTree, 1);
    pLayout->addWidget(makeLabel(
            QStringLiteral("\u9EDE\u4E00\u4E0B\uFF1A\u8A2D\u70BA\u8981\u63A5\u7684\u6B4C\u3000\u9EDE\u5169\u4E0B\u6216\u6309\u300C\u8F09\u5165\u300D\uFF1A\u653E\u5230\u6C92\u5728\u64AD\u7684 deck"),
            QStringLiteral("KmeansMuted"),
            pColumn));

    connect(m_pTree, &QTreeWidget::itemClicked, this, [this](QTreeWidgetItem* pItem) {
        const int id = pItem->data(0, kTrackIdRole).toInt();
        if (id >= 0) {
            selectTarget(id);
        } else {
            pItem->setExpanded(!pItem->isExpanded());
        }
    });
    connect(m_pTree, &QTreeWidget::itemDoubleClicked, this, [this](QTreeWidgetItem* pItem) {
        const int id = pItem->data(0, kTrackIdRole).toInt();
        if (id >= 0) {
            loadTrack(id);
        }
    });
    connect(m_pTree, &QTreeWidget::itemExpanded, this, [this](QTreeWidgetItem* pItem) {
        m_expanded.insert(pItem->data(0, kBranchRole).toString());
    });
    connect(m_pTree, &QTreeWidget::itemCollapsed, this, [this](QTreeWidgetItem* pItem) {
        m_expanded.remove(pItem->data(0, kBranchRole).toString());
    });
    return pColumn;
}

QWidget* WKmeansPanel::buildAssistColumn() {
    auto* pColumn = new QWidget(this);
    auto* pLayout = new QVBoxLayout(pColumn);
    pLayout->setContentsMargins(0, 0, 0, 0);
    pLayout->setSpacing(3);

    auto* pHeader = new QHBoxLayout();
    pHeader->addWidget(makeLabel(QStringLiteral("\u63A5\u6B4C\u52A9\u624B"), QStringLiteral("KmeansTitle"), pColumn));
    m_pWhere = makeLabel(QString(), QStringLiteral("KmeansMuted"), pColumn);
    pHeader->addWidget(m_pWhere, 1);
    m_pOffline = makeLabel(QStringLiteral("\u5F8C\u7AEF\u672A\u9023\u7DDA\uFF1A\u8ACB\u57F7\u884C start-windows.bat"),
            QStringLiteral("KmeansOffline"),
            pColumn);
    m_pOffline->hide();
    pHeader->addWidget(m_pOffline);
    pLayout->addLayout(pHeader);

    m_pCountdown = makeLabel(QString(), QStringLiteral("KmeansCountdown"), pColumn);
    QFont big = m_pCountdown->font();
    big.setPixelSize(16);
    big.setBold(true);
    m_pCountdown->setFont(big);
    pLayout->addWidget(m_pCountdown);

    m_pTargetLabel = makeLabel(QString(), QString(), pColumn);
    m_pTargetLabel->setTextFormat(Qt::RichText);
    pLayout->addWidget(m_pTargetLabel);
    m_pStrip = new PhraseStrip(pColumn);
    pLayout->addWidget(m_pStrip);

    m_pArmedRow = new QWidget(pColumn);
    m_pArmedRow->setObjectName(QStringLiteral("KmeansArmed"));
    m_pArmedRow->setAttribute(Qt::WA_StyledBackground, true);
    auto* pArmed = new QHBoxLayout(m_pArmedRow);
    pArmed->setContentsMargins(6, 2, 4, 2);
    m_pArmedLabel = makeLabel(QString(), QStringLiteral("KmeansCountdown"), m_pArmedRow);
    pArmed->addWidget(m_pArmedLabel, 1);
    auto* pCancel = new QPushButton(QStringLiteral("\u53D6\u6D88"), m_pArmedRow);
    pCancel->setObjectName(QStringLiteral("KmeansCancel"));
    pArmed->addWidget(pCancel);
    m_pArmedRow->hide();
    pLayout->addWidget(m_pArmedRow);
    connect(pCancel, &QPushButton::clicked, this, []() {
        if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
            pBridge->cancelArmFromUi();
        }
    });

    m_pOptions = new QListWidget(pColumn);
    m_pOptions->setSelectionMode(QAbstractItemView::NoSelection);
    m_pOptions->setFocusPolicy(Qt::NoFocus);
    m_pOptions->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    pLayout->addWidget(m_pOptions, 1);

    m_pHint = makeLabel(QString(), QStringLiteral("KmeansHint"), pColumn);
    m_pHint->setWordWrap(true);
    m_pHint->hide();
    pLayout->addWidget(m_pHint);
    m_pMessage = makeLabel(QString(), QStringLiteral("KmeansMessage"), pColumn);
    m_pMessage->hide();
    pLayout->addWidget(m_pMessage);
    return pColumn;
}

void WKmeansPanel::slotMapChanged() {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    const MapData& map = pBridge->model()->map();
    m_updatingSettings = true;
    m_pK->setMaximum(qMax(2, map.kMax));
    if (map.k > 0) {
        m_pK->setValue(map.k);
    }
    m_pAutoK->setChecked(map.autoK);
    m_updatingSettings = false;
    m_pMapInfo->setText(map.points.isEmpty()
                    ? QString()
                    : QStringLiteral("%1 \u9996 \u00B7 %2 \u7FA4%3 \u00B7 \u8D8A\u4EAE\u80FD\u91CF\u8D8A\u9AD8")
                              .arg(map.points.size())
                              .arg(map.clusters.size())
                              .arg(map.autoK ? QStringLiteral("\uFF08\u81EA\u52D5 %1\u2013%2\uFF09")
                                                       .arg(map.autoMin)
                                                       .arg(map.autoMax)
                                             : QString()));
    m_pMap->update();
    markTarget();
}

void WKmeansPanel::slotTreeChanged() {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    const TreeData& tree = pBridge->model()->tree();
    m_pTree->clear();
    if (!tree.valid) {
        m_pNowLabel->setText(QStringLiteral("\uFF08\u5728 Mixxx \u64AD\u4E00\u9996\u6B4C\u5C31\u6703\u51FA\u73FE\u63A8\u85A6\uFF09"));
        return;
    }
    m_pNowLabel->setText(QStringLiteral("\u6B63\u5728\u64AD\uFF1A<b style='color:#fff'>%1</b> \u00B7 %2 \u00B7 %3 BPM")
                                 .arg(tree.nowTitle.toHtmlEscaped(),
                                         tree.nowKey,
                                         QString::number(tree.nowBpm, 'f', 1)));

    auto addBranch = [this](const TreeBranch& branch, const QString& key, const QString& title,
                             bool expandByDefault) {
        auto* pBranch = new QTreeWidgetItem(m_pTree);
        pBranch->setText(0, QStringLiteral("%1 (%2)").arg(title).arg(branch.tracks.size()));
        pBranch->setIcon(0, dotIcon(branch.hex));
        pBranch->setForeground(0, branch.hex.lighter(120));
        QFont bold = pBranch->font(0);
        bold.setBold(true);
        pBranch->setFont(0, bold);
        pBranch->setData(0, kTrackIdRole, -1);
        pBranch->setData(0, kBranchRole, key);
        pBranch->setToolTip(0, branch.subtitle);
        for (const TreeTrack& t : branch.tracks) {
            auto* pItem = new QTreeWidgetItem(pBranch);
            pItem->setText(0, t.title);
            pItem->setData(0, kTrackIdRole, t.trackId);
            pItem->setText(1, t.key);
            const QString bpmDelta = t.deltaBpmPct == 0.0
                    ? QString()
                    : QStringLiteral(" (%1%2%)")
                              .arg(t.deltaBpmPct > 0 ? QStringLiteral("+") : QString())
                              .arg(t.deltaBpmPct, 0, 'f', 1);
            pItem->setText(2, QString::number(t.bpm, 'f', 1) + bpmDelta);
            const QString arrow = t.deltaEnergy > 0.1
                    ? QStringLiteral(" \u2191")
                    : (t.deltaEnergy < -0.1 ? QStringLiteral(" \u2193") : QStringLiteral(" \u2192"));
            pItem->setText(3,
                    t.energy < 0 ? QStringLiteral("\u2014")
                                 : QString::number(t.energy, 'f', 2) + arrow);
            pItem->setForeground(3,
                    withEnergy(branch.hex, t.energy < 0 ? 0.5 : t.energy).lighter(140));
            pItem->setToolTip(0,
                    QStringLiteral("%1\n%2\n\u8ABF\u6027\u5DEE %3 \u00B7 BPM %4 \u00B7 \u80FD\u91CF %5")
                            .arg(t.title,
                                    t.artist,
                                    QString::number(t.deltaKey),
                                    bpmDelta.isEmpty() ? QStringLiteral("\u76F8\u540C")
                                                       : bpmDelta.trimmed(),
                                    QString::number(t.deltaEnergy, 'f', 2)));
            auto* pLoad = new QToolButton(m_pTree);
            pLoad->setText(QStringLiteral("\u8F09\u5165"));
            pLoad->setToolTip(QStringLiteral("\u653E\u5230\u6C92\u5728\u64AD\u7684 deck"));
            pLoad->setCursor(Qt::PointingHandCursor);
            const int id = t.trackId;
            connect(pLoad, &QToolButton::clicked, this, [this, id]() { loadTrack(id); });
            m_pTree->setItemWidget(pItem, 4, pLoad);
        }
        if (!m_seenBranches.contains(key)) {
            m_seenBranches.insert(key);
            if (expandByDefault) {
                m_expanded.insert(key);
            }
        }
        pBranch->setExpanded(m_expanded.contains(key));
    };

    addBranch(tree.same,
            QStringLiteral("same"),
            QStringLiteral("\u7FA4\u5167\uFF1A%1\uFF08\u7DAD\u6301\u6C1B\u570D\uFF09").arg(tree.same.name),
            true);
    for (const TreeBranch& branch : tree.bridges) {
        addBranch(branch,
                QStringLiteral("to:") + branch.name,
                QStringLiteral("\u63DB\u5230\u300C%1\u300D").arg(branch.name),
                false);
    }
    markTarget();
}

void WKmeansPanel::markTarget() {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge || !m_pTree) {
        return;
    }
    int target = pBridge->model()->assist().targetId;
    if (target < 0) {
        target = pBridge->model()->map().target;
    }
    for (int i = 0; i < m_pTree->topLevelItemCount(); ++i) {
        QTreeWidgetItem* pBranch = m_pTree->topLevelItem(i);
        for (int j = 0; j < pBranch->childCount(); ++j) {
            QTreeWidgetItem* pItem = pBranch->child(j);
            const bool isTarget = pItem->data(0, kTrackIdRole).toInt() == target;
            // The highlighted row follows the target, wherever it was picked.
            pItem->setSelected(isTarget);
            QFont font = pItem->font(0);
            font.setBold(isTarget);
            pItem->setFont(0, font);
            pItem->setForeground(0, isTarget ? QColor(255, 214, 10) : QColor(0xd6, 0xda, 0xe2));
        }
    }
}

void WKmeansPanel::slotAssistChanged() {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    const AssistData& a = pBridge->model()->assist();
    if (a.targetId >= 0) {
        const QString where = a.targetDeck.isEmpty()
                ? QStringLiteral("\u5C1A\u672A\u8F09\u5165")
                : QStringLiteral("\u5DF2\u5728 %1").arg(deckName(a.targetDeck));
        m_pTargetLabel->setText(QStringLiteral("\u8981\u63A5\uFF1A<b style='color:#FFD60A'>%1</b>\u3000<span style='color:#8a90a0'>%2</span>")
                                        .arg(a.targetTitle.toHtmlEscaped(), where));
    } else {
        m_pTargetLabel->setText(QStringLiteral(
                "<span style='color:#8a90a0'>\u5728\u5DE6\u908A\u7684\u5716\u6216\u63A8\u85A6\u6E05\u55AE\u9EDE\u4E00\u9996\u6B4C\uFF0C\u8A2D\u70BA\u8981\u63A5\u7684\u6B4C</span>"));
    }
    m_pStrip->update();

    // Rebuild the option rows only when the options really changed.
    QString key = QString::number(a.targetId);
    for (const Option& o : a.options) {
        key += QStringLiteral("|%1/%2/%3").arg(o.boundarySec).arg(o.entrySec).arg(o.main);
    }
    if (pBridge->isArmed()) {
        key += QStringLiteral("|armed:%1").arg(pBridge->armedAtSec());
    }
    // Never reorder the rows under the mouse pointer: the user is about to
    // click one. The update is applied as soon as the pointer leaves.
    if (key != m_optionsKey && m_pOptions->underMouse() && m_pOptions->count() > 0) {
        m_optionsDirty = true;
    } else if (key != m_optionsKey) {
        m_optionsDirty = false;
        m_optionsKey = key;
        m_pOptions->clear();
        for (int i = 0; i < a.options.size(); ++i) {
            const Option option = a.options.at(i);
            auto* pItem = new QListWidgetItem(m_pOptions);
            auto* pRow = new OptionRow(option, i, m_pOptions);
            const int targetId = a.targetId;
            connect(pRow->button(), &QPushButton::clicked, this, [targetId, option]() {
                if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
                    pBridge->sendUiAction(QStringLiteral("launch"),
                            QJsonObject{{QStringLiteral("targetId"), targetId},
                                    {QStringLiteral("entrySec"), option.entrySec},
                                    {QStringLiteral("boundarySec"), option.boundarySec}});
                }
            });
            if (pBridge->isArmed() &&
                    std::abs(pBridge->armedAtSec() - option.boundarySec) < 0.01) {
                pRow->button()->setText(QStringLiteral("\u5DF2\u6392\u7A0B"));
                pRow->button()->setEnabled(false);
                pRow->setObjectName(QStringLiteral("KmeansArmedRow"));
                pRow->setAttribute(Qt::WA_StyledBackground, true);
            }
            pItem->setSizeHint(pRow->sizeHint());
            m_pOptions->setItemWidget(pItem, pRow);
        }
    }
    m_pHint->setText(a.hint);
    m_pHint->setVisible(!a.hint.isEmpty());
    markTarget();
}

void WKmeansPanel::slotTick() {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    if (m_optionsDirty && !m_pOptions->underMouse()) {
        slotAssistChanged();
    } else if (m_optionsDirty) {
        // Rows are frozen under the pointer: disable the ones whose phrase
        // boundary has already passed instead of moving them.
        const QString leader = pBridge->currentDeckGroup();
        const double leaderPos = leader.isEmpty() ? 0.0 : pBridge->deckPositionSec(leader);
        for (int i = 0; i < m_pOptions->count(); ++i) {
            auto* pRow = dynamic_cast<OptionRow*>(m_pOptions->itemWidget(m_pOptions->item(i)));
            if (pRow && pRow->button()->isEnabled() && pRow->boundarySec() <= leaderPos) {
                pRow->button()->setEnabled(false);
                pRow->button()->setText(QStringLiteral("\u5DF2\u904E"));
            }
        }
    }
    const double age = pBridge->secondsSinceBackend();
    const bool offline = age < 0 || age > 8.0;
    m_pOffline->setVisible(offline);
    if (offline) {
        QString text;
        switch (pBridge->backendState()) {
        case KmeansDjBridge::BackendState::NotInstalled:
            text = QStringLiteral("\u5F8C\u7AEF\u672A\u9023\u7DDA\uFF1A\u9084\u6C92\u5B89\u88DD\u63D2\u4EF6\uFF08\u57F7\u884C install-windows.bat\uFF09");
            break;
        case KmeansDjBridge::BackendState::Started:
            text = QStringLiteral("\u5F8C\u7AEF\u555F\u52D5\u4E2D\u2026");
            break;
        case KmeansDjBridge::BackendState::Failed:
            text = QStringLiteral("\u5F8C\u7AEF\u555F\u52D5\u5931\u6557\uFF0C\u7D00\u9304\u5728 ") + pBridge->backendLogPath();
            break;
        default:
            text = QStringLiteral("\u5F8C\u7AEF\u672A\u9023\u7DDA");
            break;
        }
        if (m_pOffline->text() != text) {
            m_pOffline->setText(text);
        }
    }

    const QString deck = pBridge->currentDeckGroup();
    const int trackId = deck.isEmpty() ? -1 : pBridge->deckTrackNumber(deck);
    const Structure* pStructure = trackId >= 0
            ? pBridge->model()->structureFor(deck, trackId)
            : nullptr;
    const double pos = deck.isEmpty() ? 0.0 : pBridge->deckPositionSec(deck);
    if (deck.isEmpty()) {
        m_pWhere->setText(QString());
        m_pCountdown->setText(QStringLiteral("Mixxx \u6C92\u6709\u5728\u64AD\u653E"));
        m_pCountdown->setStyleSheet(QString());
    } else if (!pStructure) {
        m_pWhere->setText(deckName(deck));
        m_pCountdown->setText(QStringLiteral("\u6B63\u5728\u5206\u6790\u9019\u9996\u7684\u6BB5\u843D\u2026"));
        m_pCountdown->setStyleSheet(QString());
    } else {
        const PositionInfo info = positionInfo(*pStructure, pos);
        const QString phrase = info.phrase >= 0 && info.phrase < pStructure->phrases.size()
                ? pStructure->phrases.at(info.phrase).labelText
                : QString();
        m_pWhere->setText(QStringLiteral("%1 \u00B7 \u7B2C %2 \u5C0F\u7BC0 \u00B7 \u7B2C %3 \u62CD \u00B7 %4")
                                  .arg(deckName(deck))
                                  .arg(info.bar)
                                  .arg(info.beat)
                                  .arg(phrase));
        if (info.nextPhrase >= 0) {
            const QString next = pStructure->phrases.at(info.nextPhrase).labelText;
            m_pCountdown->setText(QStringLiteral("\u4E0B\u4E00\u6BB5\uFF08%1\uFF09\uFF1A%2 \u5C0F\u7BC0 %3 \u62CD")
                                          .arg(next)
                                          .arg(info.barsToNext)
                                          .arg(info.beatsRemainder));
            m_pCountdown->setStyleSheet(info.beatsToNext <= 8.0
                            ? QStringLiteral("color: #F6BD16;")
                            : QString());
        } else {
            m_pCountdown->setText(QStringLiteral("\u6700\u5F8C\u4E00\u6BB5"));
            m_pCountdown->setStyleSheet(QString());
        }
    }

    if (pBridge->isArmed()) {
        const QString leader = pBridge->armedLeader();
        const Structure* pLeader = pBridge->model()->structureFor(
                leader, pBridge->deckTrackNumber(leader));
        const double period = pLeader ? pLeader->period : 0.5;
        const int beats = qMax(0,
                static_cast<int>(std::lround(
                        (pBridge->armedAtSec() - pBridge->deckPositionSec(leader)) / period)));
        m_pArmedLabel->setText(QStringLiteral("\u5DF2\u6392\u7A0B\uFF1A%1 \u6703\u5728 %2 \u5C0F\u7BC0 %3 \u62CD\u5F8C\u81EA\u52D5\u8D77\u64AD")
                                       .arg(deckName(pBridge->armedDeck()))
                                       .arg(beats / 4)
                                       .arg(beats % 4));
        m_pArmedRow->show();
    } else {
        m_pArmedRow->hide();
    }
}

void WKmeansPanel::slotMessage(const QString& text) {
    m_pMessage->setText(text);
    m_pMessage->show();
    m_pMessageTimer->start(6000);
}

void WKmeansPanel::selectTarget(int trackId) {
    if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
        pBridge->sendUiAction(QStringLiteral("select_target"),
                QJsonObject{{QStringLiteral("trackId"), trackId}});
    }
}

void WKmeansPanel::loadTrack(int trackId) {
    KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        return;
    }
    const QString error = pBridge->loadToFreeDeck(trackId);
    if (!error.isEmpty()) {
        slotMessage(QStringLiteral("\u7121\u6CD5\u8F09\u5165\uFF1A") + loadErrorText(error));
        return;
    }
    // Loading a track also makes it the transition target.
    selectTarget(trackId);
}

} // namespace kmeansdj
