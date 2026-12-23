#include "kmeansdj/dlgprefkmeansdj.h"

#include <QCheckBox>
#include <QDesktopServices>
#include <QDoubleSpinBox>
#include <QFileInfo>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QSpinBox>
#include <QTimer>
#include <QUrl>
#include <QVBoxLayout>

#include "kmeansdj/kmeansdjbridge.h"
#include "moc_dlgprefkmeansdj.cpp"

namespace {

constexpr double kDefaultMinScore = 0.10;

ConfigKey key(const QString& item) {
    return ConfigKey(KmeansDjBridge::configGroup(), item);
}

QLabel* hint(const QString& text, QWidget* pParent) {
    auto* pLabel = new QLabel(text, pParent);
    pLabel->setWordWrap(true);
    QFont f = pLabel->font();
    f.setPointSizeF(f.pointSizeF() * 0.9);
    pLabel->setFont(f);
    pLabel->setEnabled(false); // greyed out: an explanation, not a control
    return pLabel;
}

} // namespace

DlgPrefKmeansDj::DlgPrefKmeansDj(QWidget* pParent, UserSettingsPointer pConfig)
        : DlgPreferencePage(pParent),
          m_pConfig(pConfig),
          m_pMinScore(nullptr),
          m_pStatus(nullptr),
          m_pStatusTimer(new QTimer(this)) {
    auto* pPage = new QVBoxLayout(this);

    auto* pTitle = new QLabel(QStringLiteral("<b>k-means DJ</b>\u3000\u5206\u7FA4\u3001\u63A8\u85A6\u4E0B\u4E00\u9996\u3001\u63A5\u6B4C\u52A9\u624B"), this);
    pPage->addWidget(pTitle);
    pPage->addWidget(hint(
            QStringLiteral("\u9019\u4E9B\u8A2D\u5B9A\u6309\u300C\u5957\u7528\u300D\u5F8C\u6703\u7ACB\u523B\u50B3\u7D66\u5F8C\u7AEF\u3002\u7A7A\u9593\u6B0A\u91CD\u7B49\u5C55\u793A\u7528\u7684\u8A2D\u5B9A\u5728 3D \u7DB2\u9801\u4E0A\u8ABF\u6574\u3002"),
            this));

    // ---- Backend
    auto* pBackendBox = new QGroupBox(QStringLiteral("\u5F8C\u7AEF"), this);
    auto* pBackend = new QFormLayout(pBackendBox);
    pBackend->addRow(addCheck(QStringLiteral("autostart"),
            QStringLiteral("Mixxx \u555F\u52D5\u6642\u81EA\u52D5\u555F\u52D5\u5F8C\u7AEF"),
            true));
    auto* pPort = addSpin(QStringLiteral("web_port"), 1024, 65535, 8000);
    pBackend->addRow(QStringLiteral("3D \u7DB2\u9801\u7684\u9023\u63A5\u57E0"), pPort);
    m_pStatus = new QLabel(pBackendBox);
    m_pStatus->setWordWrap(true);
    m_pStatus->setTextInteractionFlags(Qt::TextSelectableByMouse);
    pBackend->addRow(QStringLiteral("\u72C0\u614B"), m_pStatus);
    auto* pButtons = new QHBoxLayout();
    auto* pRestart = new QPushButton(QStringLiteral("\u91CD\u65B0\u555F\u52D5\u5F8C\u7AEF"), pBackendBox);
    auto* pLog = new QPushButton(QStringLiteral("\u958B\u555F\u7D00\u9304\u6A94"), pBackendBox);
    auto* pData = new QPushButton(QStringLiteral("\u958B\u555F\u5206\u6790\u8CC7\u6599\u593E"), pBackendBox);
    auto* pWeb = new QPushButton(QStringLiteral("\u958B\u555F 3D \u7DB2\u9801"), pBackendBox);
    pButtons->addWidget(pRestart);
    pButtons->addWidget(pLog);
    pButtons->addWidget(pData);
    pButtons->addWidget(pWeb);
    pButtons->addStretch(1);
    pBackend->addRow(pButtons);
    pPage->addWidget(pBackendBox);

    connect(pRestart, &QPushButton::clicked, this, [this]() {
        KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        if (!pBridge) {
            return;
        }
        const QString error = pBridge->restartBackend();
        if (error == QStringLiteral("external")) {
            m_pStatus->setText(QStringLiteral(
                    "\u73FE\u5728\u9023\u8457\u7684\u662F\u624B\u52D5\u555F\u52D5\u7684\u5F8C\u7AEF\uFF08\u958B\u767C\u6A21\u5F0F\uFF09\uFF0C\u8ACB\u5728\u5B83\u7684\u8996\u7A97\u88E1\u91CD\u65B0\u555F\u52D5\u3002"));
        } else if (!error.isEmpty()) {
            m_pStatus->setText(QStringLiteral("\u6C92\u6709\u627E\u5230\u5B89\u88DD\u7684\u63D2\u4EF6\uFF0C\u8ACB\u5148\u57F7\u884C install-windows.bat\u3002"));
        } else {
            slotRefreshStatus();
        }
    });
    connect(pLog, &QPushButton::clicked, this, []() {
        const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        if (pBridge && QFileInfo::exists(pBridge->backendLogPath())) {
            QDesktopServices::openUrl(QUrl::fromLocalFile(pBridge->backendLogPath()));
        }
    });
    connect(pData, &QPushButton::clicked, this, []() {
        const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        if (pBridge && !pBridge->dataDir().isEmpty()) {
            QDesktopServices::openUrl(QUrl::fromLocalFile(pBridge->dataDir()));
        }
    });
    connect(pWeb, &QPushButton::clicked, this, []() {
        const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
        const int port = pBridge ? pBridge->webPort() : 8000;
        QDesktopServices::openUrl(QUrl(QStringLiteral("http://127.0.0.1:%1/").arg(port)));
    });

    // ---- Clustering
    auto* pClusterBox = new QGroupBox(QStringLiteral("\u5206\u7FA4\uFF08\u81EA\u52D5\u9078 k\uFF09"), this);
    auto* pCluster = new QFormLayout(pClusterBox);
    pCluster->addRow(QStringLiteral("\u6700\u5C11\u5E7E\u7FA4"), addSpin(QStringLiteral("auto_k_min"), 2, 20, 3));
    pCluster->addRow(QStringLiteral("\u6700\u591A\u5E7E\u7FA4"), addSpin(QStringLiteral("auto_k_max"), 2, 30, 10));
    pCluster->addRow(QStringLiteral("\u6BCF\u7FA4\u5E73\u5747\u81F3\u5C11\u5E7E\u9996"),
            addSpin(QStringLiteral("tracks_per_cluster"), 1, 200, 20));
    pCluster->addRow(hint(
            QStringLiteral("\u66F2\u5EAB\u5C0F\u7684\u6642\u5019\uFF0C\u7FA4\u6578\u4E0A\u9650\u662F\u300C\u6B4C\u6578 \u00F7 \u6BCF\u7FA4\u81F3\u5C11\u5E7E\u9996\u300D\u3002\u7FA4\u5207\u592A\u7D30\uFF0C\u540C\u4E00\u7FA4\u88E1\u5C31\u6C92\u6709\u8DB3\u5920\u7684\u6B4C\u53EF\u4EE5\u63A5\u3002"),
            pClusterBox));
    pPage->addWidget(pClusterBox);

    // ---- Recommendations
    auto* pRecBox = new QGroupBox(QStringLiteral("\u63A8\u85A6\u4E0B\u4E00\u9996"), this);
    auto* pRec = new QFormLayout(pRecBox);
    pRec->addRow(QStringLiteral("\u300C\u7FA4\u5167\u300D\u5217\u51FA\u5E7E\u9996"), addSpin(QStringLiteral("rec_same"), 1, 50, 12));
    pRec->addRow(QStringLiteral("\u6BCF\u500B\u300C\u63DB\u5230\u67D0\u4E00\u7FA4\u300D\u5217\u51FA\u5E7E\u9996"),
            addSpin(QStringLiteral("rec_per_cluster"), 1, 30, 6));
    pRec->addRow(addCheck(QStringLiteral("sync_playlist"),
            QStringLiteral("\u540C\u6B65\u5230\u300Ck-means \u63A8\u85A6\u300D\u64AD\u653E\u6E05\u55AE\uFF08\u7D66 DDJ-200 \u700F\u89BD\u7528\uFF09"),
            true));
    pRec->addRow(QStringLiteral("\u64AD\u653E\u6E05\u55AE\uFF1A\u7FA4\u5167\u5E7E\u9996"),
            addSpin(QStringLiteral("playlist_same"), 1, 100, 10));
    pRec->addRow(QStringLiteral("\u64AD\u653E\u6E05\u55AE\uFF1A\u8DE8\u7FA4\u5E7E\u9996"),
            addSpin(QStringLiteral("playlist_bridges"), 0, 100, 5));
    pPage->addWidget(pRecBox);

    // ---- Transition assistant
    auto* pAssistBox = new QGroupBox(QStringLiteral("\u63A5\u6B4C\u52A9\u624B"), this);
    auto* pAssist = new QFormLayout(pAssistBox);
    pAssist->addRow(addCheck(QStringLiteral("arm_sync"),
            QStringLiteral("\u6392\u7A0B\u6642\u81EA\u52D5\u958B Sync\uFF08\u628A\u8981\u63A5\u7684\u6B4C\u7684 BPM \u5C0D\u5230\u6B63\u5728\u64AD\u7684\u6B4C\uFF09"),
            true));
    pAssist->addRow(QStringLiteral("\u81F3\u5C11\u63D0\u524D\u5E7E\u62CD\u624D\u5217\u51FA\u63A5\u6B4C\u7D44\u5408"),
            addSpin(QStringLiteral("min_lead_beats"), 1, 64, 4));
    pAssist->addRow(QStringLiteral("\u6700\u591A\u5217\u51FA\u5E7E\u500B\u63A5\u6B4C\u7D44\u5408"),
            addSpin(QStringLiteral("max_options"), 1, 30, 8));
    pPage->addWidget(pAssistBox);

    // ---- Genres
    auto* pGenreBox = new QGroupBox(QStringLiteral("\u81EA\u52D5\u88DC\u66F2\u98A8"), this);
    auto* pGenre = new QFormLayout(pGenreBox);
    pGenre->addRow(addCheck(QStringLiteral("genre_musicbrainz"),
            QStringLiteral("\u5148\u67E5 MusicBrainz\uFF08\u9700\u8981\u7DB2\u8DEF\uFF0C\u6BCF\u79D2\u67E5 1 \u6B21\uFF09"),
            true));
    pGenre->addRow(addCheck(QStringLiteral("genre_model"),
            QStringLiteral("\u67E5\u4E0D\u5230\u6642\u7528\u8072\u97F3\u6A21\u578B\u5224\u65B7\uFF08Discogs-EffNet\uFF0C\u96E2\u7DDA\uFF09"),
            true));
    m_pMinScore = new QDoubleSpinBox(pGenreBox);
    m_pMinScore->setRange(0.0, 1.0);
    m_pMinScore->setSingleStep(0.05);
    m_pMinScore->setDecimals(2);
    pGenre->addRow(QStringLiteral("\u8072\u97F3\u6A21\u578B\u7684\u6700\u4F4E\u5206\u6578"), m_pMinScore);
    pGenre->addRow(hint(
            QStringLiteral("\u5206\u6578\u8D8A\u9AD8\u8D8A\u4FDD\u5B88\uFF1A\u6A21\u578B\u4E0D\u5920\u78BA\u5B9A\u7684\u6B4C\u6703\u7559\u767D\uFF0C\u4E0D\u6703\u4E82\u586B\u3002\u5DF2\u7D93\u6709\u66F2\u98A8\u7684\u6B4C\u6C38\u9060\u4E0D\u6703\u88AB\u6539\u3002"),
            pGenreBox));
    pPage->addWidget(pGenreBox);
    pPage->addStretch(1);

    connect(m_pStatusTimer, &QTimer::timeout, this, &DlgPrefKmeansDj::slotRefreshStatus);
    setScrollSafeGuardForAllInputWidgets(this);
    slotUpdate();
}

QSpinBox* DlgPrefKmeansDj::addSpin(const QString& item, int minimum, int maximum, int defaultValue) {
    auto* pSpin = new QSpinBox(this);
    pSpin->setRange(minimum, maximum);
    m_spins.insert(item, pSpin);
    m_spinDefaults.insert(item, defaultValue);
    return pSpin;
}

QCheckBox* DlgPrefKmeansDj::addCheck(const QString& item, const QString& text, bool defaultValue) {
    auto* pCheck = new QCheckBox(text, this);
    m_checks.insert(item, pCheck);
    m_checkDefaults.insert(item, defaultValue);
    return pCheck;
}

void DlgPrefKmeansDj::slotUpdate() {
    for (auto it = m_spins.cbegin(); it != m_spins.cend(); ++it) {
        it.value()->setValue(m_pConfig->getValue(key(it.key()), m_spinDefaults.value(it.key())));
    }
    for (auto it = m_checks.cbegin(); it != m_checks.cend(); ++it) {
        it.value()->setChecked(m_pConfig->getValue(key(it.key()), m_checkDefaults.value(it.key())));
    }
    m_pMinScore->setValue(m_pConfig->getValue(key(QStringLiteral("genre_min_score")), kDefaultMinScore));
    slotRefreshStatus();
}

void DlgPrefKmeansDj::slotApply() {
    if (m_spins.value(QStringLiteral("auto_k_max"))->value() <
            m_spins.value(QStringLiteral("auto_k_min"))->value()) {
        m_spins.value(QStringLiteral("auto_k_max"))->setValue(
                m_spins.value(QStringLiteral("auto_k_min"))->value());
    }
    for (auto it = m_spins.cbegin(); it != m_spins.cend(); ++it) {
        m_pConfig->setValue(key(it.key()), it.value()->value());
    }
    for (auto it = m_checks.cbegin(); it != m_checks.cend(); ++it) {
        m_pConfig->setValue(key(it.key()), it.value()->isChecked() ? 1 : 0);
    }
    m_pConfig->setValue(key(QStringLiteral("genre_min_score")), m_pMinScore->value());
    // Write mixxx.cfg right away so the settings survive a crash.
    m_pConfig->save();
    if (KmeansDjBridge* pBridge = KmeansDjBridge::instance()) {
        pBridge->settingsChanged();
    }
}

void DlgPrefKmeansDj::slotResetToDefaults() {
    for (auto it = m_spins.cbegin(); it != m_spins.cend(); ++it) {
        it.value()->setValue(m_spinDefaults.value(it.key()));
    }
    for (auto it = m_checks.cbegin(); it != m_checks.cend(); ++it) {
        it.value()->setChecked(m_checkDefaults.value(it.key()));
    }
    m_pMinScore->setValue(kDefaultMinScore);
}

void DlgPrefKmeansDj::slotShow() {
    slotRefreshStatus();
    m_pStatusTimer->start(1000);
}

void DlgPrefKmeansDj::slotHide() {
    m_pStatusTimer->stop();
}

void DlgPrefKmeansDj::slotRefreshStatus() {
    const KmeansDjBridge* pBridge = KmeansDjBridge::instance();
    if (!pBridge) {
        m_pStatus->setText(QStringLiteral("k-means DJ \u6A4B\u6C92\u6709\u555F\u7528\uFF08\u74B0\u5883\u8B8A\u6578 MIXXX_KMEANSDJ=0\uFF09"));
        return;
    }
    const double age = pBridge->secondsSinceBackend();
    const bool connected = age >= 0 && age <= 8.0;
    QString who;
    switch (pBridge->backendState()) {
    case KmeansDjBridge::BackendState::Started:
        who = QStringLiteral("\u7531 Mixxx \u555F\u52D5");
        break;
    case KmeansDjBridge::BackendState::External:
        who = QStringLiteral("\u624B\u52D5\u555F\u52D5\u7684\u5F8C\u7AEF\uFF08\u958B\u767C\u6A21\u5F0F\uFF09");
        break;
    case KmeansDjBridge::BackendState::Disabled:
        who = QStringLiteral("\u81EA\u52D5\u555F\u52D5\u5DF2\u95DC\u9589");
        break;
    case KmeansDjBridge::BackendState::NotInstalled:
        who = QStringLiteral("\u9084\u6C92\u5B89\u88DD\u63D2\u4EF6");
        break;
    case KmeansDjBridge::BackendState::Failed:
        who = QStringLiteral("\u555F\u52D5\u5931\u6557\uFF0C\u8ACB\u770B\u7D00\u9304\u6A94");
        break;
    default:
        break;
    }
    m_pStatus->setText(QStringLiteral("%1%2")
                               .arg(connected ? QStringLiteral("\u5DF2\u9023\u7DDA") : QStringLiteral("\u672A\u9023\u7DDA"),
                                       who.isEmpty() ? QString() : QStringLiteral("\uFF08%1\uFF09").arg(who)));
}
