#pragma once

#include <QHash>

#include "preferences/dialog/dlgpreferencepage.h"
#include "preferences/usersettings.h"

class QCheckBox;
class QDoubleSpinBox;
class QLabel;
class QSpinBox;
class QTimer;

/// Preferences > Add-ons: advanced settings of the k-means DJ add-on.
/// Values live in mixxx.cfg under [KmeansDJ]; the bridge sends them to the
/// backend with every status message, so changes apply immediately.
class DlgPrefKmeansDj : public DlgPreferencePage {
    Q_OBJECT
  public:
    DlgPrefKmeansDj(QWidget* pParent, UserSettingsPointer pConfig);

  public slots:
    void slotUpdate() override;
    void slotApply() override;
    void slotResetToDefaults() override;
    void slotShow() override;
    void slotHide() override;

  private slots:
    void slotRefreshStatus();

  private:
    QSpinBox* addSpin(const QString& key, int minimum, int maximum, int defaultValue);
    QCheckBox* addCheck(const QString& key, const QString& text, bool defaultValue);

    UserSettingsPointer m_pConfig;
    QHash<QString, QSpinBox*> m_spins;
    QHash<QString, int> m_spinDefaults;
    QHash<QString, QCheckBox*> m_checks;
    QHash<QString, bool> m_checkDefaults;
    QDoubleSpinBox* m_pMinScore;
    QLabel* m_pStatus;
    QTimer* m_pStatusTimer;
};
