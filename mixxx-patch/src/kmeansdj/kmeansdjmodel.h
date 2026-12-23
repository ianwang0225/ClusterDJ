#pragma once

#include <QColor>
#include <QHash>
#include <QJsonObject>
#include <QList>
#include <QObject>
#include <QString>

/// Data pushed by the k-means DJ backend for the widgets drawn inside Mixxx
/// (2D cluster map, recommendation tree, transition assistant, phrase band on
/// the waveform overview). Mixxx only draws it; all the math stays in the
/// backend. Filled from the ui_* commands received by KmeansDjBridge.
namespace kmeansdj {

struct MapPoint {
    int trackId = -1;
    int camelot = 12;    // 1..12
    bool major = false;  // B keys
    double t = 0.0;      // normalized (log) BPM, 0 = center, 1 = rim
    double energy = -1;  // 0..1, -1 = unknown
    int color = 0;       // palette index of the cluster
    double bpm = 0.0;
};

struct Cluster {
    int color = 0;
    QColor hex;
    QString name;
    QString subtitle;
    int size = 0;
    double camelot = 12.0;  // circular mean of the key, 0..12
    double t = 0.0;
};

struct MapData {
    QList<MapPoint> points;
    QList<Cluster> clusters;
    QList<QPair<int, double>> ticks;  // BPM, normalized radius
    int now = -1;
    int target = -1;
    QList<int> same;
    QList<int> bridges;
    int k = 0;
    bool autoK = false;
    int kMax = 12;
    int autoMin = 2;
    int autoMax = 10;
};

struct TreeTrack {
    int trackId = -1;
    QString title;
    QString artist;
    QString key;
    double bpm = 0.0;
    double energy = -1;
    int deltaKey = 0;
    double deltaBpmPct = 0.0;
    double deltaEnergy = 0.0;
};

struct TreeBranch {
    QString name;
    QString subtitle;
    QColor hex;
    QList<TreeTrack> tracks;
};

struct TreeData {
    bool valid = false;
    int nowId = -1;
    QString nowTitle;
    QString nowArtist;
    QString nowKey;
    double nowBpm = 0.0;
    QString nowCluster;
    QColor nowHex;
    TreeBranch same;
    QList<TreeBranch> bridges;
};

struct Phrase {
    double startSec = 0.0;
    double endSec = 0.0;
    QString label;    // intro, build, drop, breakdown, groove, outro, silence
    double energy = 0.5;
    QString labelText;  // localized label from the backend
};

struct Structure {
    int trackId = -1;
    double firstDownbeat = 0.0;
    double period = 0.5;
    QList<Phrase> phrases;
};

struct Option {
    double boundarySec = 0.0;
    double entrySec = 0.0;
    double score = 0.0;
    QString main;
    QString sub;
};

struct AssistData {
    int leaderTrackId = -1;
    int targetId = -1;
    QString targetTitle;
    QString targetDeck;
    double targetDuration = 0.0;
    QList<Phrase> targetPhrases;
    QList<Option> options;
    QString hint;
};

/// Progress of a whole-library analysis (energy or phrases).
struct JobState {
    bool running = false;
    int ready = 0;   // tracks that already have the data
    int total = 0;   // tracks with an audio file
    int done = 0;    // progress of the running batch
    int todo = 0;
    int failed = 0;
    QString current;  // title being analyzed
    QString result;   // summary of the last run
};

struct JobsData {
    bool valid = false;
    bool librosa = true;
    bool demo = false;
    JobState energy;
    JobState structure;
    JobState genre;
};

/// Countdown inside the playing track, computed from its phrase structure.
struct PositionInfo {
    bool valid = false;
    int bar = 0;   // 1-based
    int beat = 0;  // 1..4
    int phrase = -1;
    int nextPhrase = -1;
    double nextSec = 0.0;
    int barsToNext = 0;
    int beatsRemainder = 0;
    double beatsToNext = 0.0;
};

QColor paletteColor(int index);
QColor phraseColor(const QString& label);
/// Brightness for an energy value (0..1): dark for calm tracks, full for
/// energetic ones. Unknown energy is drawn at medium brightness.
QColor withEnergy(const QColor& base, double energy);
PositionInfo positionInfo(const Structure& structure, double positionSec);

class Model : public QObject {
    Q_OBJECT
  public:
    explicit Model(QObject* pParent = nullptr);

    /// Returns true if the command was a ui_* command.
    bool handle(const QJsonObject& command);
    void clear();

    const MapData& map() const {
        return m_map;
    }
    const TreeData& tree() const {
        return m_tree;
    }
    const AssistData& assist() const {
        return m_assist;
    }
    const JobsData& jobs() const {
        return m_jobs;
    }
    /// Phrase structure of the track loaded in a deck, or nullptr.
    const Structure* structureFor(const QString& group, int trackId) const;

    /// Option highlighted in the panel (hover), -1 for none. Drawn on the
    /// waveform overviews too.
    int highlightedOption() const {
        return m_highlightedOption;
    }
    void setHighlightedOption(int index);

  signals:
    void mapChanged();
    void treeChanged();
    void assistChanged();
    void structuresChanged();
    void highlightChanged();
    void jobsChanged();
    void message(const QString& text);

  private:
    void handleMap(const QJsonObject& command);
    void handleTree(const QJsonObject& command);
    void handleStructure(const QJsonObject& command);
    void handleAssist(const QJsonObject& command);
    void handleJobs(const QJsonObject& command);

    MapData m_map;
    MapData m_pendingMap;
    int m_pendingSeq = -1;
    int m_pendingParts = 0;
    int m_receivedParts = 0;
    TreeData m_tree;
    AssistData m_assist;
    JobsData m_jobs;
    QHash<QString, Structure> m_structures;
    int m_highlightedOption = -1;
};

} // namespace kmeansdj
