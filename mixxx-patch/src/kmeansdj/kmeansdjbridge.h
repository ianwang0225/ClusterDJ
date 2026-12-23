#pragma once

#include <QHash>
#include <QJsonObject>
#include <QList>
#include <QObject>
#include <QPointer>

#include "preferences/usersettings.h"
#include <QString>

#include "track/track_decl.h"
#include "track/trackid.h"

class QUdpSocket;
class QTimer;
class PlayerManager;
class TrackCollectionManager;
class QProcess;

namespace kmeansdj {
class Model;
} // namespace kmeansdj

/// k-means DJ bridge
///
/// A tiny UDP/JSON bridge between Mixxx and the external k-means DJ backend.
/// Both sockets only use the loopback interface (127.0.0.1).
///
/// Mixxx -> backend (default port 9100), one JSON object per datagram:
///   {"type":"hello",       "version":1, "decks":[...], "currentDeck":"[Channel1]"}
///   {"type":"status",      "decks":[...], "currentDeck":"[Channel1]"}      (every 5 s)
///   {"type":"now_playing", "deck":"[Channel1]", "track":{...}}
///   {"type":"loaded",      "deck":"[Channel2]", "track":{...}}
///   {"type":"ack" | "error", "cmd":"load", ...}
///
/// backend -> Mixxx (default port 9101):
///   {"cmd":"ping"}
///   {"cmd":"load", "trackId":123, "deck":"auto" | "[Channel2]", "play":false, "force":false}
///   {"cmd":"set_recommendations", "trackIds":[12, 7, 33], "playlist":"..."}
///   {"cmd":"prepare", "deck":"[Channel2]", "positionSec":61.9, "sync":true}
///   {"cmd":"arm", "deck":"[Channel2]", "atSec":93.4, "leader":"[Channel1]"}
///   {"cmd":"cancel_arm"}
///
/// Transition assistant:
///   "prepare" seeks a stopped deck to an entry point (e.g. the first downbeat
///   of a phrase) and enables quantize and sync lock (also on the playing
///   deck, so the stopped deck follows its tempo).
///   "arm" then watches the playing ("leader") deck and presses play on the
///   prepared deck as soon as the leader reaches atSec (a phrase boundary in
///   track time). Because quantize is on, Mixxx phase-aligns the deck on play,
///   so firing within a few milliseconds of the boundary is enough to land the
///   two phrases exactly on top of each other.
///   While anything is playing, positions are streamed 10 times per second:
///   {"type":"positions", "decks":[{"deck":..., "pos":s, "duration":s,
///    "playing":b, "bpm":x, "trackId":n}], "currentDeck":..., "armed":{...}}  (default: "k-means" + U+63A8 U+85A6)
///
/// "set_recommendations" replaces the contents of a locked playlist (created on
/// demand) so the recommendations show up in the library sidebar, where they
/// can be browsed and loaded with a controller like any other playlist.
///
/// "auto" picks a deck that is not playing, preferring an empty deck and never
/// the deck that is currently on air. A playing deck is only replaced with
/// "force":true.
///
/// Ports can be changed with the environment variables
/// MIXXX_KMEANSDJ_EVENT_PORT and MIXXX_KMEANSDJ_COMMAND_PORT.
/// Set MIXXX_KMEANSDJ=0 to disable the bridge.
///
/// In-app UI (skin node <KmeansDJ> and the phrase band on WOverview):
///   backend -> Mixxx: ui_map (chunked), ui_tree, ui_structure, ui_assist,
///   ui_message; stored in kmeansdj::Model and drawn by the widgets.
///   set_genres {"items":[{"trackId":N,"genre":"..."}]}: fills the genre of
///   tracks whose genre is still empty (never overwrites).
///   Mixxx -> backend: {"type":"ui","action":"set_k"|"auto_k"|
///   "select_target"|"launch"|"refresh", ...}
class KmeansDjBridge : public QObject {
    Q_OBJECT
  public:
    KmeansDjBridge(PlayerManager* pPlayerManager,
            TrackCollectionManager* pTrackCollectionManager,
            QObject* pParent = nullptr);
    ~KmeansDjBridge() override;

    static bool isEnabledByEnvironment();
    /// The running bridge, or nullptr if it is disabled or already gone.
    static KmeansDjBridge* instance();

    /// Starts the installed backend (folder "kmeansdj" next to mixxx.exe, or
    /// $KMEANSDJ_HOME) unless one is already running, e.g. a development
    /// backend started by hand. Set MIXXX_KMEANSDJ_AUTOSTART=0 to disable.
    /// The backend exits by itself when Mixxx quits or disappears.
    void startBackendIfInstalled(UserSettingsPointer pConfig);

    /// Settings of the "Add-ons" preferences page, stored in [KmeansDJ].
    static const char* const kSettingKeys[];
    static QString configGroup() {
        return QStringLiteral("[KmeansDJ]");
    }
    /// Sends the current settings to the backend right away (they are also
    /// part of every status message) and restarts the backend we started if
    /// the web port changed.
    void settingsChanged();
    /// Restarts the backend started by Mixxx. Returns an error message, or
    /// an empty string on success.
    QString restartBackend();
    int webPort() const;
    QString dataDir() const {
        return m_dataDir;
    }

    enum class BackendState {
        Unknown,       // nothing tried yet
        Disabled,      // MIXXX_KMEANSDJ_AUTOSTART=0
        NotInstalled,  // no kmeansdj folder with a Python environment
        External,      // a backend was already running; we use that one
        Started,       // started by Mixxx
        Failed,        // could not start or exited unexpectedly
    };
    BackendState backendState() const {
        return m_backendState;
    }
    /// Where the backend writes its log (when started by Mixxx).
    QString backendLogPath() const {
        return m_backendLogPath;
    }

    kmeansdj::Model* model() const {
        return m_pModel;
    }

    /// Sends a UI action from the in-app widgets to the backend.
    void sendUiAction(const QString& action, const QJsonObject& data = QJsonObject());
    /// Loads a track into a deck that is not playing (never the deck on air).
    /// Returns an empty string on success, otherwise an error message.
    QString loadToFreeDeck(int trackId);
    void cancelArmFromUi();
    bool isArmed() const {
        return m_arm.active;
    }
    QString armedDeck() const {
        return m_arm.deck;
    }
    QString armedLeader() const {
        return m_arm.leader;
    }
    double armedAtSec() const {
        return m_arm.atSec;
    }
    QString currentDeckGroup() const;
    double deckPositionSec(const QString& group) const;
    int deckTrackNumber(const QString& group) const;
    bool isDeckPlaying(const QString& group) const;
    /// "Title - Artist" of a library track (cached), for tooltips.
    QString trackDescription(int trackId);
    /// Seconds since the last datagram from the backend, or -1 if none yet.
    double secondsSinceBackend() const;

  signals:
    void armChanged();

  private slots:
    void slotReadCommands();
    void slotCurrentPlayingTrackChanged(TrackPointer pTrack);
    void slotTrackChanged(const QString& group, TrackPointer pNewTrack, TrackPointer pOldTrack);
    void slotSendStatus();
    void slotSendPositions();
    void slotArmTick();

  private:
    void send(const QJsonObject& message);
    void handleCommand(const QJsonObject& command);
    void handleLoad(const QJsonObject& command);
    void handleSetRecommendations(const QJsonObject& command);
    void handleSetGenres(const QJsonObject& command);
    void handlePrepare(const QJsonObject& command);
    void handleArm(const QJsonObject& command);
    void cancelArm(const QString& reason);
    QJsonValue armedJson() const;
    double controlValue(const QString& group, const QString& item) const;
    void setControl(const QString& group, const QString& item, double value) const;
    QVariant deckTrackId(const QString& group) const;
    void reply(const QString& type, const QJsonObject& command, const QString& message);

    QJsonObject statusPayload(const QString& type) const;
    QJsonObject trackToJson(const TrackPointer& pTrack) const;
    QString pickDeckForLoading() const;
    bool isDeckGroup(const QString& group) const;

    PlayerManager* const m_pPlayerManager;
    TrackCollectionManager* const m_pTrackCollectionManager;
    QUdpSocket* m_pSocket;
    QTimer* m_pStatusTimer;
    quint16 m_eventPort;
    quint16 m_commandPort;
    int m_recommendationPlaylistId;
    QList<TrackId> m_lastRecommendations;

    QTimer* m_pPositionTimer;
    QTimer* m_pArmTimer;
    bool m_lastPositionsHadPlayback;
    struct ArmState {
        bool active = false;
        QString deck;
        QString leader;
        double atSec = 0.0;
        double windowSec = 0.25;
        QVariant leaderTrackId;
        QJsonValue requestId;
    } m_arm;

    kmeansdj::Model* m_pModel;
    qint64 m_lastBackendMillis;
    QHash<int, QString> m_descriptions;
    QProcess* m_pBackend;
    UserSettingsPointer m_pConfig;
    QString m_dataDir;
    QString m_backendHome;
    QString m_backendPython;
    int m_backendPort;
    bool m_restarting;
    QJsonObject settingsJson() const;
    void launchBackend();
    BackendState m_backendState;
    QString m_backendLogPath;
    static QPointer<KmeansDjBridge> s_pInstance;
};
