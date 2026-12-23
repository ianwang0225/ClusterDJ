#include "kmeansdj/kmeansdjbridge.h"

#include <QCoreApplication>
#include <QDateTime>
#include <QDir>
#include <QFileInfo>
#include <QProcess>
#include <QHostAddress>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonParseError>
#include <QNetworkDatagram>
#include <QTimer>
#include <QUdpSocket>
#include <QtGlobal>

#include "control/controlobject.h"
#include "control/controlproxy.h"
#include "kmeansdj/kmeansdjmodel.h"
#include "library/dao/playlistdao.h"
#include "library/trackcollection.h"
#include "library/trackcollectionmanager.h"
#include "mixer/playerinfo.h"
#include "mixer/playermanager.h"
#include "moc_kmeansdjbridge.cpp"
#include "track/track.h"
#include "track/trackid.h"
#include "util/logger.h"

namespace {

const mixxx::Logger kLogger("KmeansDjBridge");

constexpr int kProtocolVersion = 1;
constexpr quint16 kDefaultEventPort = 9100;
constexpr quint16 kDefaultCommandPort = 9101;
constexpr int kStatusIntervalMillis = 5000;
constexpr int kMaxDatagramBytes = 64 * 1024;
constexpr int kMaxRecommendations = 100;
constexpr int kPositionIntervalMillis = 100;
constexpr int kArmTickMillis = 2;

// Default playlist name, written with escapes so the source stays ASCII
// (MSVC on a non-UTF-8 code page, e.g. Big5, would misread UTF-8 bytes).
const QString kDefaultPlaylistName = QStringLiteral("k-means \u63A8\u85A6");

quint16 portFromEnvironment(const char* name, quint16 fallback) {
    bool ok = false;
    const int value = qEnvironmentVariableIntValue(name, &ok);
    if (ok && value > 0 && value < 65536) {
        return static_cast<quint16>(value);
    }
    return fallback;
}

} // namespace

QPointer<KmeansDjBridge> KmeansDjBridge::s_pInstance;

// static
KmeansDjBridge* KmeansDjBridge::instance() {
    return s_pInstance.data();
}

// static
bool KmeansDjBridge::isEnabledByEnvironment() {
    if (!qEnvironmentVariableIsSet("MIXXX_KMEANSDJ")) {
        return true;
    }
    const QByteArray value = qgetenv("MIXXX_KMEANSDJ").trimmed().toLower();
    return !(value == "0" || value == "false" || value == "off" || value == "no");
}

KmeansDjBridge::KmeansDjBridge(PlayerManager* pPlayerManager,
        TrackCollectionManager* pTrackCollectionManager,
        QObject* pParent)
        : QObject(pParent),
          m_pPlayerManager(pPlayerManager),
          m_pTrackCollectionManager(pTrackCollectionManager),
          m_pSocket(new QUdpSocket(this)),
          m_pStatusTimer(new QTimer(this)),
          m_eventPort(portFromEnvironment("MIXXX_KMEANSDJ_EVENT_PORT", kDefaultEventPort)),
          m_commandPort(portFromEnvironment(
                  "MIXXX_KMEANSDJ_COMMAND_PORT", kDefaultCommandPort)),
          m_recommendationPlaylistId(-1),
          m_pPositionTimer(new QTimer(this)),
          m_pArmTimer(new QTimer(this)),
          m_lastPositionsHadPlayback(false),
          m_pModel(new kmeansdj::Model(this)),
          m_lastBackendMillis(-1),
          m_pBackend(nullptr),
          m_backendPort(8000),
          m_restarting(false),
          m_backendState(BackendState::Unknown) {
    s_pInstance = this;
    // Commands are only accepted on the loopback interface.
    if (m_pSocket->bind(QHostAddress::LocalHost, m_commandPort)) {
        kLogger.info() << "listening for commands on 127.0.0.1:" << m_commandPort
                       << ", sending events to 127.0.0.1:" << m_eventPort;
    } else {
        kLogger.warning() << "could not bind 127.0.0.1:" << m_commandPort
                          << m_pSocket->errorString()
                          << "- events are still sent, but commands are ignored";
    }
    connect(m_pSocket, &QUdpSocket::readyRead, this, &KmeansDjBridge::slotReadCommands);

    PlayerInfo& playerInfo = PlayerInfo::instance();
    connect(&playerInfo,
            &PlayerInfo::currentPlayingTrackChanged,
            this,
            &KmeansDjBridge::slotCurrentPlayingTrackChanged);
    connect(&playerInfo,
            &PlayerInfo::trackChanged,
            this,
            &KmeansDjBridge::slotTrackChanged);

    connect(m_pStatusTimer, &QTimer::timeout, this, &KmeansDjBridge::slotSendStatus);
    m_pStatusTimer->start(kStatusIntervalMillis);

    connect(m_pPositionTimer, &QTimer::timeout, this, &KmeansDjBridge::slotSendPositions);
    m_pPositionTimer->start(kPositionIntervalMillis);

    // Precise timer: the leader position is polled every 2 ms while armed.
    m_pArmTimer->setTimerType(Qt::PreciseTimer);
    m_pArmTimer->setInterval(kArmTickMillis);
    connect(m_pArmTimer, &QTimer::timeout, this, &KmeansDjBridge::slotArmTick);

    send(statusPayload(QStringLiteral("hello")));
}

KmeansDjBridge::~KmeansDjBridge() {
    s_pInstance = nullptr;
    m_pStatusTimer->stop();
    m_pPositionTimer->stop();
    m_pArmTimer->stop();
    send(QJsonObject{{QStringLiteral("type"), QStringLiteral("bye")}});
    if (m_pBackend && m_pBackend->state() != QProcess::NotRunning) {
        // The backend shuts down cleanly on "bye"; give it a moment to save.
        m_pBackend->disconnect(this);
        if (!m_pBackend->waitForFinished(3000)) {
            kLogger.warning() << "backend did not exit, killing it";
            m_pBackend->kill();
            m_pBackend->waitForFinished(1000);
        }
    }
}

const char* const KmeansDjBridge::kSettingKeys[] = {"auto_k_min",
        "auto_k_max",
        "tracks_per_cluster",
        "rec_same",
        "rec_per_cluster",
        "sync_playlist",
        "playlist_same",
        "playlist_bridges",
        "arm_sync",
        "min_lead_beats",
        "max_options",
        "genre_musicbrainz",
        "genre_model",
        "genre_min_score",
        nullptr};

QJsonObject KmeansDjBridge::settingsJson() const {
    QJsonObject out;
    if (!m_pConfig) {
        return out;
    }
    for (int i = 0; kSettingKeys[i]; ++i) {
        const ConfigKey key(configGroup(), QString::fromLatin1(kSettingKeys[i]));
        if (m_pConfig->exists(key)) {
            out.insert(key.item, m_pConfig->getValueString(key));
        }
    }
    return out;
}

int KmeansDjBridge::webPort() const {
    if (!m_pConfig) {
        return 8000;
    }
    const int port = m_pConfig->getValue(ConfigKey(configGroup(), QStringLiteral("web_port")), 8000);
    return port > 0 && port < 65536 ? port : 8000;
}

void KmeansDjBridge::settingsChanged() {
    send(statusPayload(QStringLiteral("status")));
    if (m_pBackend && m_pBackend->state() != QProcess::NotRunning && webPort() != m_backendPort) {
        kLogger.info() << "web port changed, restarting backend";
        restartBackend();
    }
}

void KmeansDjBridge::startBackendIfInstalled(UserSettingsPointer pConfig) {
    m_pConfig = pConfig;
    const QString settingsPath = pConfig->getSettingsPath();
    m_dataDir = QDir(settingsPath).filePath(QStringLiteral("kmeansdj"));
    if (qEnvironmentVariable("MIXXX_KMEANSDJ_AUTOSTART") == QStringLiteral("0") ||
            !pConfig->getValue(ConfigKey(configGroup(), QStringLiteral("autostart")), true)) {
        m_backendState = BackendState::Disabled;
        kLogger.info() << "backend autostart disabled";
        return;
    }
    QString home = qEnvironmentVariable("KMEANSDJ_HOME");
    if (home.isEmpty()) {
        home = QDir(QCoreApplication::applicationDirPath()).filePath(QStringLiteral("kmeansdj"));
    }
    const QDir dir(home);
#ifdef Q_OS_WIN
    const QString python = dir.filePath(QStringLiteral("python/Scripts/python.exe"));
#else
    const QString python = dir.filePath(QStringLiteral("python/bin/python3"));
#endif
    if (!QFileInfo::exists(dir.filePath(QStringLiteral("backend/server.py"))) ||
            !QFileInfo::exists(python)) {
        m_backendState = BackendState::NotInstalled;
        kLogger.info() << "no installed backend in" << home;
        return;
    }
    // A backend that is already running (e.g. started by hand while
    // developing) owns the event port. Use that one instead.
    {
        QUdpSocket probe;
        if (!probe.bind(QHostAddress::LocalHost, m_eventPort, QAbstractSocket::DontShareAddress)) {
            m_backendState = BackendState::External;
            kLogger.info() << "a backend is already running on port" << m_eventPort;
            return;
        }
    }
    m_backendHome = home;
    m_backendPython = python;
    launchBackend();
}

void KmeansDjBridge::launchBackend() {
    QDir().mkpath(m_dataDir);
    m_backendLogPath = QDir(m_dataDir).filePath(QStringLiteral("backend.log"));
    const QString settingsPath = m_pConfig->getSettingsPath();
    m_backendPort = webPort();

    if (!m_pBackend) {
        m_pBackend = new QProcess(this);
        connect(m_pBackend,
                &QProcess::finished,
                this,
                [this](int exitCode, QProcess::ExitStatus status) {
                    if (m_restarting) {
                        return;
                    }
                    kLogger.warning() << "backend exited, code" << exitCode << "status"
                                      << status << "- see" << m_backendLogPath;
                    m_backendState = BackendState::Failed;
                });
        connect(m_pBackend, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) {
                kLogger.warning() << "backend failed to start:" << m_pBackend->errorString();
                m_backendState = BackendState::Failed;
            }
        });
    }
    m_pBackend->setWorkingDirectory(m_backendHome);
    m_pBackend->setProgram(m_backendPython);
    m_pBackend->setArguments({QStringLiteral("-m"),
            QStringLiteral("backend.server"),
            QStringLiteral("--auto-k"),
            QStringLiteral("--db"),
            QDir(settingsPath).filePath(QStringLiteral("mixxxdb.sqlite")),
            QStringLiteral("--data-dir"),
            m_dataDir,
            QStringLiteral("--parent-pid"),
            QString::number(QCoreApplication::applicationPid()),
            QStringLiteral("--port"),
            QString::number(m_backendPort),
            QStringLiteral("--bridge-port"),
            QString::number(m_eventPort),
            QStringLiteral("--mixxx-port"),
            QString::number(m_commandPort)});
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    env.insert(QStringLiteral("PYTHONUTF8"), QStringLiteral("1"));
    env.insert(QStringLiteral("PYTHONIOENCODING"), QStringLiteral("utf-8"));
    env.insert(QStringLiteral("PYTHONUNBUFFERED"), QStringLiteral("1"));
    m_pBackend->setProcessEnvironment(env);
    m_pBackend->setProcessChannelMode(QProcess::MergedChannels);
    m_pBackend->setStandardOutputFile(m_backendLogPath, QIODevice::Truncate);
#ifdef Q_OS_WIN
    // No console window for the backend.
    m_pBackend->setCreateProcessArgumentsModifier(
            [](QProcess::CreateProcessArguments* pArgs) {
                pArgs->flags |= 0x08000000; // CREATE_NO_WINDOW
            });
#endif
    m_backendState = BackendState::Started;
    kLogger.info() << "starting backend" << m_backendPython << "in" << m_backendHome
                   << "log:" << m_backendLogPath;
    m_pBackend->start();
}

QString KmeansDjBridge::restartBackend() {
    if (m_backendState == BackendState::External) {
        return QStringLiteral("external");
    }
    if (m_backendHome.isEmpty()) {
        // Not started yet (autostart was off, or installed afterwards).
        if (!m_pConfig) {
            return QStringLiteral("no config");
        }
        startBackendIfInstalled(m_pConfig);
        return m_backendState == BackendState::Started ? QString() : QStringLiteral("not installed");
    }
    if (m_pBackend && m_pBackend->state() != QProcess::NotRunning) {
        m_restarting = true;
        // "bye" makes the backend shut down cleanly; it then frees its ports.
        send(QJsonObject{{QStringLiteral("type"), QStringLiteral("bye")}});
        if (!m_pBackend->waitForFinished(4000)) {
            m_pBackend->kill();
            m_pBackend->waitForFinished(1000);
        }
        m_restarting = false;
    }
    m_lastBackendMillis = -1;
    launchBackend();
    return QString();
}

void KmeansDjBridge::send(const QJsonObject& message) {
    const QByteArray data = QJsonDocument(message).toJson(QJsonDocument::Compact);
    m_pSocket->writeDatagram(data, QHostAddress::LocalHost, m_eventPort);
}

QJsonObject KmeansDjBridge::trackToJson(const TrackPointer& pTrack) const {
    if (!pTrack) {
        return QJsonObject();
    }
    QJsonObject json;
    const QVariant id = pTrack->getId().toVariant();
    json.insert(QStringLiteral("id"), id.isValid() ? QJsonValue(id.toInt()) : QJsonValue());
    json.insert(QStringLiteral("title"), pTrack->getTitle());
    json.insert(QStringLiteral("artist"), pTrack->getArtist());
    json.insert(QStringLiteral("location"), pTrack->getLocation());
    json.insert(QStringLiteral("bpm"), pTrack->getBpm());
    json.insert(QStringLiteral("keyId"), static_cast<int>(pTrack->getKey()));
    json.insert(QStringLiteral("keyText"), pTrack->getKeyText());
    return json;
}

bool KmeansDjBridge::isDeckGroup(const QString& group) const {
    const int numDecks = m_pPlayerManager->numberOfDecks();
    for (int i = 0; i < numDecks; ++i) {
        if (PlayerManager::groupForDeck(i) == group) {
            return true;
        }
    }
    return false;
}

bool KmeansDjBridge::isDeckPlaying(const QString& group) const {
    ControlObject* pPlay = ControlObject::getControl(ConfigKey(group, QStringLiteral("play")));
    return pPlay && pPlay->get() > 0.0;
}

QString KmeansDjBridge::currentDeckGroup() const {
    const int deck = PlayerInfo::instance().getCurrentPlayingDeck();
    return deck >= 0 ? PlayerManager::groupForDeck(deck) : QString();
}

QJsonObject KmeansDjBridge::statusPayload(const QString& type) const {
    QJsonArray decks;
    const int numDecks = m_pPlayerManager->numberOfDecks();
    for (int i = 0; i < numDecks; ++i) {
        const QString group = PlayerManager::groupForDeck(i);
        const TrackPointer pTrack = PlayerInfo::instance().getTrackInfo(group);
        QJsonObject deck;
        deck.insert(QStringLiteral("deck"), group);
        deck.insert(QStringLiteral("playing"), isDeckPlaying(group));
        deck.insert(QStringLiteral("track"), pTrack ? QJsonValue(trackToJson(pTrack)) : QJsonValue());
        decks.append(deck);
    }
    const QString current = currentDeckGroup();
    return QJsonObject{
            {QStringLiteral("type"), type},
            {QStringLiteral("version"), kProtocolVersion},
            {QStringLiteral("decks"), decks},
            {QStringLiteral("currentDeck"), current.isEmpty() ? QJsonValue() : QJsonValue(current)},
            {QStringLiteral("armed"), armedJson()},
            {QStringLiteral("settings"), settingsJson()},
    };
}

void KmeansDjBridge::slotSendStatus() {
    send(statusPayload(QStringLiteral("status")));
}

void KmeansDjBridge::slotCurrentPlayingTrackChanged(TrackPointer pTrack) {
    const QString deck = currentDeckGroup();
    send(QJsonObject{
            {QStringLiteral("type"), QStringLiteral("now_playing")},
            {QStringLiteral("deck"), deck.isEmpty() ? QJsonValue() : QJsonValue(deck)},
            {QStringLiteral("track"), pTrack ? QJsonValue(trackToJson(pTrack)) : QJsonValue()},
    });
}

void KmeansDjBridge::slotTrackChanged(
        const QString& group, TrackPointer pNewTrack, TrackPointer pOldTrack) {
    Q_UNUSED(pOldTrack);
    if (!isDeckGroup(group)) {
        return; // ignore samplers and preview decks
    }
    send(QJsonObject{
            {QStringLiteral("type"), QStringLiteral("loaded")},
            {QStringLiteral("deck"), group},
            {QStringLiteral("track"), pNewTrack ? QJsonValue(trackToJson(pNewTrack)) : QJsonValue()},
    });
}

void KmeansDjBridge::slotReadCommands() {
    while (m_pSocket->hasPendingDatagrams()) {
        const QNetworkDatagram datagram = m_pSocket->receiveDatagram(kMaxDatagramBytes);
        if (!datagram.isValid() || !datagram.senderAddress().isLoopback()) {
            continue;
        }
        QJsonParseError error;
        const QJsonDocument doc = QJsonDocument::fromJson(datagram.data(), &error);
        if (error.error != QJsonParseError::NoError || !doc.isObject()) {
            reply(QStringLiteral("error"), QJsonObject(), QStringLiteral("invalid JSON"));
            continue;
        }
        m_lastBackendMillis = QDateTime::currentMSecsSinceEpoch();
        handleCommand(doc.object());
    }
}

double KmeansDjBridge::secondsSinceBackend() const {
    if (m_lastBackendMillis < 0) {
        return -1.0;
    }
    return (QDateTime::currentMSecsSinceEpoch() - m_lastBackendMillis) / 1000.0;
}

void KmeansDjBridge::sendUiAction(const QString& action, const QJsonObject& data) {
    QJsonObject message = data;
    message.insert(QStringLiteral("type"), QStringLiteral("ui"));
    message.insert(QStringLiteral("action"), action);
    send(message);
}

QString KmeansDjBridge::loadToFreeDeck(int trackId) {
    const TrackId id{QVariant(trackId)};
    if (!id.isValid()) {
        return QStringLiteral("invalid track");
    }
    const QString deck = pickDeckForLoading();
    if (deck.isEmpty()) {
        return QStringLiteral("no free deck");
    }
    const TrackPointer pTrack = m_pTrackCollectionManager->getTrackById(id);
    if (!pTrack) {
        return QStringLiteral("track not found");
    }
    kLogger.info() << "UI: loading track" << id << "into" << deck;
    m_pPlayerManager->slotLoadTrackToPlayer(pTrack, deck, false);
    return QString();
}

void KmeansDjBridge::handleSetGenres(const QJsonObject& command) {
    int updated = 0;
    const QJsonArray items = command.value(QStringLiteral("items")).toArray();
    for (const QJsonValue& value : items) {
        const QJsonObject item = value.toObject();
        const QString genre = item.value(QStringLiteral("genre")).toString().trimmed();
        const TrackId id{QVariant(item.value(QStringLiteral("trackId")).toInt(-1))};
        if (genre.isEmpty() || !id.isValid()) {
            continue;
        }
        const TrackPointer pTrack = m_pTrackCollectionManager->getTrackById(id);
        // Only fill empty genres: never overwrite what the user tagged.
        if (pTrack && pTrack->getGenre().trimmed().isEmpty() && pTrack->updateGenre(genre)) {
            ++updated;
        }
    }
    kLogger.info() << "set_genres: filled" << updated << "of" << items.size() << "tracks";
}

QString KmeansDjBridge::trackDescription(int trackId) {
    auto it = m_descriptions.constFind(trackId);
    if (it != m_descriptions.constEnd()) {
        return it.value();
    }
    QString text = QStringLiteral("#") + QString::number(trackId);
    const TrackPointer pTrack = m_pTrackCollectionManager->getTrackById(TrackId(QVariant(trackId)));
    if (pTrack) {
        text = pTrack->getTitle();
        if (!pTrack->getArtist().isEmpty()) {
            text += QStringLiteral(" - ") + pTrack->getArtist();
        }
    }
    if (m_descriptions.size() > 5000) {
        m_descriptions.clear();
    }
    m_descriptions.insert(trackId, text);
    return text;
}

void KmeansDjBridge::cancelArmFromUi() {
    cancelArm(QStringLiteral("cancelled by user"));
}

int KmeansDjBridge::deckTrackNumber(const QString& group) const {
    const QVariant id = deckTrackId(group);
    return id.isValid() ? id.toInt() : -1;
}

void KmeansDjBridge::reply(
        const QString& type, const QJsonObject& command, const QString& message) {
    QJsonObject out{
            {QStringLiteral("type"), type},
            {QStringLiteral("cmd"), command.value(QStringLiteral("cmd"))},
            {QStringLiteral("message"), message},
    };
    for (const auto& key : {QStringLiteral("requestId"),
                 QStringLiteral("trackId"),
                 QStringLiteral("deck")}) {
        if (command.contains(key)) {
            out.insert(key, command.value(key));
        }
    }
    send(out);
}

void KmeansDjBridge::handleCommand(const QJsonObject& command) {
    const QString cmd = command.value(QStringLiteral("cmd")).toString();
    if (cmd == QStringLiteral("ping")) {
        send(statusPayload(QStringLiteral("status")));
    } else if (cmd == QStringLiteral("load")) {
        handleLoad(command);
    } else if (cmd == QStringLiteral("set_recommendations")) {
        handleSetRecommendations(command);
    } else if (cmd == QStringLiteral("prepare")) {
        handlePrepare(command);
    } else if (cmd == QStringLiteral("arm")) {
        handleArm(command);
    } else if (cmd == QStringLiteral("set_genres")) {
        handleSetGenres(command);
    } else if (m_pModel->handle(command)) {
        // ui_* data for the in-app widgets
    } else if (cmd == QStringLiteral("cancel_arm")) {
        if (m_arm.active) {
            cancelArm(QStringLiteral("cancelled by user"));
        } else {
            reply(QStringLiteral("ack"), command, QStringLiteral("nothing armed"));
        }
    } else {
        reply(QStringLiteral("error"), command, QStringLiteral("unknown command"));
    }
}

QString KmeansDjBridge::pickDeckForLoading() const {
    const QString current = currentDeckGroup();
    QString fallback;
    const int numDecks = m_pPlayerManager->numberOfDecks();
    for (int i = 0; i < numDecks; ++i) {
        const QString group = PlayerManager::groupForDeck(i);
        if (group == current || isDeckPlaying(group)) {
            continue;
        }
        if (!PlayerInfo::instance().getTrackInfo(group)) {
            return group; // an empty, stopped deck is the best choice
        }
        if (fallback.isEmpty()) {
            fallback = group;
        }
    }
    return fallback;
}

void KmeansDjBridge::handleLoad(const QJsonObject& command) {
    const QJsonValue idValue = command.value(QStringLiteral("trackId"));
    if (!idValue.isDouble()) {
        reply(QStringLiteral("error"), command, QStringLiteral("trackId missing"));
        return;
    }
    const TrackId trackId(QVariant(idValue.toInt()));
    if (!trackId.isValid()) {
        reply(QStringLiteral("error"), command, QStringLiteral("invalid trackId"));
        return;
    }

    QString deck = command.value(QStringLiteral("deck")).toString(QStringLiteral("auto"));
    const bool force = command.value(QStringLiteral("force")).toBool(false);
    if (deck == QStringLiteral("auto")) {
        deck = pickDeckForLoading();
        if (deck.isEmpty()) {
            reply(QStringLiteral("error"), command, QStringLiteral("no free deck"));
            return;
        }
    } else if (!isDeckGroup(deck)) {
        reply(QStringLiteral("error"), command, QStringLiteral("unknown deck"));
        return;
    } else if (isDeckPlaying(deck) && !force) {
        reply(QStringLiteral("error"), command, QStringLiteral("deck is playing"));
        return;
    }

    const TrackPointer pTrack = m_pTrackCollectionManager->getTrackById(trackId);
    if (!pTrack) {
        reply(QStringLiteral("error"), command, QStringLiteral("track not found"));
        return;
    }

    const bool play = command.value(QStringLiteral("play")).toBool(false);
    kLogger.info() << "loading track" << trackId << "into" << deck;
    m_pPlayerManager->slotLoadTrackToPlayer(pTrack, deck, play);

    QJsonObject ack = command;
    ack.insert(QStringLiteral("deck"), deck);
    reply(QStringLiteral("ack"), ack, QStringLiteral("loading"));
}

void KmeansDjBridge::handleSetRecommendations(const QJsonObject& command) {
    QList<TrackId> trackIds;
    const QJsonArray ids = command.value(QStringLiteral("trackIds")).toArray();
    for (const QJsonValue& value : ids) {
        if (!value.isDouble()) {
            continue;
        }
        const TrackId trackId(QVariant(value.toInt()));
        if (trackId.isValid() && !trackIds.contains(trackId)) {
            trackIds.append(trackId);
        }
        if (trackIds.size() >= kMaxRecommendations) {
            break;
        }
    }

    QString name = command.value(QStringLiteral("playlist")).toString().trimmed();
    if (name.isEmpty()) {
        name = kDefaultPlaylistName;
    }

    PlaylistDAO& playlistDao = m_pTrackCollectionManager->internalCollection()->getPlaylistDAO();
    int playlistId = playlistDao.getPlaylistIdFromName(name);
    if (playlistId < 0) {
        playlistId = playlistDao.createPlaylist(name);
        if (playlistId < 0) {
            reply(QStringLiteral("error"), command, QStringLiteral("cannot create playlist"));
            return;
        }
        kLogger.info() << "created playlist" << name;
    } else if (playlistDao.getHiddenType(playlistId) != PlaylistDAO::PLHT_NOT_HIDDEN) {
        // Never touch Auto DJ or history playlists, even if a name happens to match.
        reply(QStringLiteral("error"), command, QStringLiteral("playlist name is reserved"));
        return;
    }

    const int currentSize = playlistDao.getMaxPosition(playlistId);
    const bool unchanged = playlistId == m_recommendationPlaylistId &&
            trackIds == m_lastRecommendations && currentSize == trackIds.size();
    if (!unchanged) {
        // Replace the whole content. Positions are 1-based.
        if (currentSize > 0) {
            QList<int> positions;
            positions.reserve(currentSize);
            for (int position = 1; position <= currentSize; ++position) {
                positions.append(position);
            }
            playlistDao.removeTracksFromPlaylist(playlistId, positions);
        }
        if (!trackIds.isEmpty()) {
            playlistDao.appendTracksToPlaylist(trackIds, playlistId);
        }
    }
    // Locked = protected against accidental edits in the GUI. The DAO itself
    // does not check the lock, so the bridge can still update it.
    if (!playlistDao.isPlaylistLocked(playlistId)) {
        playlistDao.setPlaylistLocked(playlistId, true);
    }
    m_recommendationPlaylistId = playlistId;
    m_lastRecommendations = trackIds;

    QJsonObject ack = command;
    ack.remove(QStringLiteral("trackIds"));
    reply(QStringLiteral("ack"),
            ack,
            unchanged ? QStringLiteral("unchanged")
                      : QStringLiteral("updated %1 tracks").arg(trackIds.size()));
}

// ---------------------------------------------------------------- transition assistant

double KmeansDjBridge::controlValue(const QString& group, const QString& item) const {
    ControlObject* pControl = ControlObject::getControl(
            ConfigKey(group, item), ControlFlag::AllowMissingOrInvalid);
    return pControl ? pControl->get() : 0.0;
}

void KmeansDjBridge::setControl(const QString& group, const QString& item, double value) const {
    // Go through a ControlProxy, like skins and controller mappings do.
    // ControlObject::set() from the owner side does not notify the engine
    // (e.g. a "playposition" change would not seek), because ControlObject
    // only re-emits changes that it did not originate itself.
    ControlProxy proxy(ConfigKey(group, item), nullptr, ControlFlag::AllowMissingOrInvalid);
    if (proxy.valid()) {
        proxy.set(value);
    }
}

double KmeansDjBridge::deckPositionSec(const QString& group) const {
    // playposition is the fraction of the whole track, duration is in seconds.
    return controlValue(group, QStringLiteral("playposition")) *
            controlValue(group, QStringLiteral("duration"));
}

QVariant KmeansDjBridge::deckTrackId(const QString& group) const {
    const TrackPointer pTrack = PlayerInfo::instance().getTrackInfo(group);
    return pTrack ? pTrack->getId().toVariant() : QVariant();
}

QJsonValue KmeansDjBridge::armedJson() const {
    if (!m_arm.active) {
        return QJsonValue();
    }
    return QJsonObject{
            {QStringLiteral("deck"), m_arm.deck},
            {QStringLiteral("leader"), m_arm.leader},
            {QStringLiteral("atSec"), m_arm.atSec},
    };
}

void KmeansDjBridge::slotSendPositions() {
    QJsonArray decks;
    bool anyPlayback = false;
    const int numDecks = m_pPlayerManager->numberOfDecks();
    for (int i = 0; i < numDecks; ++i) {
        const QString group = PlayerManager::groupForDeck(i);
        const double duration = controlValue(group, QStringLiteral("duration"));
        if (duration <= 0.0) {
            continue; // no track loaded
        }
        const bool playing = isDeckPlaying(group);
        anyPlayback = anyPlayback || playing;
        const QVariant trackId = deckTrackId(group);
        decks.append(QJsonObject{
                {QStringLiteral("deck"), group},
                {QStringLiteral("pos"), deckPositionSec(group)},
                {QStringLiteral("duration"), duration},
                {QStringLiteral("playing"), playing},
                {QStringLiteral("bpm"), controlValue(group, QStringLiteral("bpm"))},
                {QStringLiteral("trackId"),
                        trackId.isValid() ? QJsonValue(trackId.toInt()) : QJsonValue()},
        });
    }
    // Keep streaming while something plays or is armed, plus one final
    // update right after playback stopped.
    if (anyPlayback || m_arm.active || m_lastPositionsHadPlayback) {
        const QString current = currentDeckGroup();
        send(QJsonObject{
                {QStringLiteral("type"), QStringLiteral("positions")},
                {QStringLiteral("decks"), decks},
                {QStringLiteral("currentDeck"),
                        current.isEmpty() ? QJsonValue() : QJsonValue(current)},
                {QStringLiteral("armed"), armedJson()},
        });
    }
    m_lastPositionsHadPlayback = anyPlayback;
}

void KmeansDjBridge::handlePrepare(const QJsonObject& command) {
    const QString deck = command.value(QStringLiteral("deck")).toString();
    if (!isDeckGroup(deck)) {
        reply(QStringLiteral("error"), command, QStringLiteral("unknown deck"));
        return;
    }
    const double duration = controlValue(deck, QStringLiteral("duration"));
    if (duration <= 0.0) {
        reply(QStringLiteral("error"), command, QStringLiteral("track not loaded"));
        return;
    }
    if (isDeckPlaying(deck) && !command.value(QStringLiteral("force")).toBool(false)) {
        reply(QStringLiteral("error"), command, QStringLiteral("deck is playing"));
        return;
    }
    const QJsonValue positionValue = command.value(QStringLiteral("positionSec"));
    const double positionSec = positionValue.toDouble(-1.0);
    if (!positionValue.isDouble() || positionSec < 0.0 || positionSec >= duration) {
        reply(QStringLiteral("error"), command, QStringLiteral("position out of range"));
        return;
    }

    if (m_arm.active && m_arm.deck == deck) {
        cancelArm(QStringLiteral("deck re-prepared"));
    }
    if (command.value(QStringLiteral("quantize")).toBool(true)) {
        // With quantize on, Mixxx phase-aligns the deck when play is pressed.
        setControl(deck, QStringLiteral("quantize"), 1.0);
    }
    setControl(deck, QStringLiteral("playposition"), positionSec / duration);

    if (command.value(QStringLiteral("sync")).toBool(true)) {
        // Enable sync lock on the playing deck first, so that it stays the
        // tempo leader and the stopped deck follows it.
        const QString leader = currentDeckGroup();
        if (!leader.isEmpty() && leader != deck &&
                controlValue(leader, QStringLiteral("sync_enabled")) < 0.5) {
            setControl(leader, QStringLiteral("sync_enabled"), 1.0);
        }
        setControl(deck, QStringLiteral("sync_enabled"), 1.0);
    }
    reply(QStringLiteral("prepared"), command, QStringLiteral("ready"));
}

void KmeansDjBridge::handleArm(const QJsonObject& command) {
    const QString deck = command.value(QStringLiteral("deck")).toString();
    QString leader = command.value(QStringLiteral("leader")).toString();
    if (leader.isEmpty()) {
        leader = currentDeckGroup();
    }
    const QJsonValue atValue = command.value(QStringLiteral("atSec"));
    if (!isDeckGroup(deck) || !isDeckGroup(leader) || deck == leader) {
        reply(QStringLiteral("error"), command, QStringLiteral("unknown deck"));
        return;
    }
    if (!atValue.isDouble()) {
        reply(QStringLiteral("error"), command, QStringLiteral("atSec missing"));
        return;
    }
    if (!isDeckPlaying(leader)) {
        reply(QStringLiteral("error"), command, QStringLiteral("leader is not playing"));
        return;
    }
    if (controlValue(deck, QStringLiteral("duration")) <= 0.0) {
        reply(QStringLiteral("error"), command, QStringLiteral("track not loaded"));
        return;
    }
    if (isDeckPlaying(deck)) {
        reply(QStringLiteral("error"), command, QStringLiteral("deck is playing"));
        return;
    }
    const double atSec = atValue.toDouble();
    const double leaderPos = deckPositionSec(leader);
    if (leaderPos >= atSec) {
        reply(QStringLiteral("error"), command, QStringLiteral("boundary already passed"));
        return;
    }
    if (m_arm.active) {
        cancelArm(QStringLiteral("replaced by a new arm command"));
    }
    m_arm.active = true;
    m_arm.deck = deck;
    m_arm.leader = leader;
    m_arm.atSec = atSec;
    m_arm.windowSec = command.value(QStringLiteral("windowSec")).toDouble(0.25);
    m_arm.leaderTrackId = deckTrackId(leader);
    m_arm.requestId = command.value(QStringLiteral("requestId"));
    m_pArmTimer->start();

    QJsonObject ack = command;
    ack.insert(QStringLiteral("leader"), leader);
    ack.insert(QStringLiteral("leaderPos"), leaderPos);
    reply(QStringLiteral("armed"), ack, QStringLiteral("waiting for boundary"));
    emit armChanged();
}

void KmeansDjBridge::cancelArm(const QString& reason) {
    m_pArmTimer->stop();
    if (!m_arm.active) {
        return;
    }
    m_arm.active = false;
    QJsonObject message{
            {QStringLiteral("type"), QStringLiteral("cancelled")},
            {QStringLiteral("deck"), m_arm.deck},
            {QStringLiteral("leader"), m_arm.leader},
            {QStringLiteral("atSec"), m_arm.atSec},
            {QStringLiteral("reason"), reason},
    };
    if (!m_arm.requestId.isUndefined()) {
        message.insert(QStringLiteral("requestId"), m_arm.requestId);
    }
    send(message);
    emit armChanged();
}

void KmeansDjBridge::slotArmTick() {
    if (!m_arm.active) {
        m_pArmTimer->stop();
        return;
    }
    if (!isDeckPlaying(m_arm.leader)) {
        cancelArm(QStringLiteral("leader stopped"));
        return;
    }
    if (deckTrackId(m_arm.leader) != m_arm.leaderTrackId) {
        cancelArm(QStringLiteral("leader track changed"));
        return;
    }
    if (isDeckPlaying(m_arm.deck)) {
        cancelArm(QStringLiteral("deck was started manually"));
        return;
    }
    const double leaderPos = deckPositionSec(m_arm.leader);
    if (leaderPos < m_arm.atSec) {
        return;
    }
    if (leaderPos - m_arm.atSec > m_arm.windowSec) {
        // e.g. the leader jumped (loop, seek): do not start at a random place.
        cancelArm(QStringLiteral("boundary missed"));
        return;
    }
    // Press play. Quantize makes Mixxx align the phase to the leader.
    setControl(m_arm.deck, QStringLiteral("play"), 1.0);
    m_pArmTimer->stop();
    m_arm.active = false;
    QJsonObject message{
            {QStringLiteral("type"), QStringLiteral("launched")},
            {QStringLiteral("deck"), m_arm.deck},
            {QStringLiteral("leader"), m_arm.leader},
            {QStringLiteral("atSec"), m_arm.atSec},
            {QStringLiteral("leaderPos"), leaderPos},
            {QStringLiteral("lateMs"), (leaderPos - m_arm.atSec) * 1000.0},
    };
    if (!m_arm.requestId.isUndefined()) {
        message.insert(QStringLiteral("requestId"), m_arm.requestId);
    }
    send(message);
    emit armChanged();
}
