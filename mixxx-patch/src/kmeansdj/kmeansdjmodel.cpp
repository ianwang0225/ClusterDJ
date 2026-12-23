#include "kmeansdj/kmeansdjmodel.h"

#include <QJsonArray>
#include <cmath>
#include <QtMath>

#include "moc_kmeansdjmodel.cpp"

namespace kmeansdj {

namespace {

const char* const kPalette[] = {"#5B8FF9",
        "#F6BD16",
        "#5AD8A6",
        "#E8684A",
        "#9270CA",
        "#FF9D4D",
        "#6DC8EC",
        "#FF99C3",
        "#A0D911",
        "#269A99",
        "#C9A27E",
        "#F0F0F0"};

double num(const QJsonValue& value, double fallback = 0.0) {
    return value.isDouble() ? value.toDouble() : fallback;
}

int integer(const QJsonValue& value, int fallback = -1) {
    return value.isDouble() ? value.toInt() : fallback;
}

QList<Phrase> parsePhrases(const QJsonValue& value) {
    QList<Phrase> out;
    const QJsonArray rows = value.toArray();
    for (const QJsonValue& row : rows) {
        const QJsonArray a = row.toArray();
        if (a.size() < 4) {
            continue;
        }
        Phrase p;
        p.startSec = num(a.at(0));
        p.endSec = num(a.at(1));
        p.label = a.at(2).toString();
        p.energy = num(a.at(3), 0.5);
        p.labelText = a.size() > 4 ? a.at(4).toString() : p.label;
        out.append(p);
    }
    return out;
}

TreeTrack parseTreeTrack(const QJsonObject& o) {
    TreeTrack t;
    t.trackId = integer(o.value(QStringLiteral("id")));
    t.title = o.value(QStringLiteral("title")).toString();
    t.artist = o.value(QStringLiteral("artist")).toString();
    t.key = o.value(QStringLiteral("key")).toString();
    t.bpm = num(o.value(QStringLiteral("bpm")));
    t.energy = num(o.value(QStringLiteral("energy")), -1);
    t.deltaKey = integer(o.value(QStringLiteral("deltaKey")), 0);
    t.deltaBpmPct = num(o.value(QStringLiteral("deltaBpmPct")));
    t.deltaEnergy = num(o.value(QStringLiteral("deltaEnergy")));
    return t;
}

TreeBranch parseBranch(const QJsonObject& o) {
    TreeBranch b;
    b.name = o.value(QStringLiteral("name")).toString();
    b.subtitle = o.value(QStringLiteral("subtitle")).toString();
    b.hex = QColor(o.value(QStringLiteral("hex")).toString());
    const QJsonArray tracks = o.value(QStringLiteral("tracks")).toArray();
    for (const QJsonValue& t : tracks) {
        b.tracks.append(parseTreeTrack(t.toObject()));
    }
    return b;
}

} // namespace

QColor paletteColor(int index) {
    const int n = static_cast<int>(sizeof(kPalette) / sizeof(kPalette[0]));
    return QColor(QString::fromLatin1(kPalette[((index % n) + n) % n]));
}

QColor phraseColor(const QString& label) {
    if (label == QStringLiteral("intro")) {
        return QColor(0x7f, 0x8f, 0xb3);
    } else if (label == QStringLiteral("build")) {
        return QColor(0xF6, 0xBD, 0x16);
    } else if (label == QStringLiteral("drop")) {
        return QColor(0xE8, 0x68, 0x4A);
    } else if (label == QStringLiteral("breakdown")) {
        return QColor(0x26, 0x9A, 0x99);
    } else if (label == QStringLiteral("groove")) {
        return QColor(0x5B, 0x8F, 0xF9);
    } else if (label == QStringLiteral("outro")) {
        return QColor(0x88, 0x87, 0x80);
    }
    return QColor(0x2a, 0x2f, 0x3b);
}

QColor withEnergy(const QColor& base, double energy) {
    const double e = energy < 0 ? 0.5 : qBound(0.0, energy, 1.0);
    float h, s, l, a;
    base.getHslF(&h, &s, &l, &a);
    // Lightness 0.18 (calm) .. 0.62 (energetic); saturation drops a little
    // for calm tracks so dark points do not look muddy.
    const float lightness = static_cast<float>(0.18 + 0.44 * e);
    const float saturation = static_cast<float>(s * (0.55 + 0.45 * e));
    return QColor::fromHslF(h < 0 ? 0 : h, saturation, lightness, a);
}

PositionInfo positionInfo(const Structure& structure, double positionSec) {
    PositionInfo info;
    if (structure.phrases.isEmpty() || structure.period <= 0) {
        return info;
    }
    const double T = structure.period;
    const long k = static_cast<long>(
            std::floor((positionSec - structure.firstDownbeat) / T + 1e-6));
    long bar = k >= 0 ? k / 4 : (k - 3) / 4;
    long beat = k - bar * 4;
    info.valid = true;
    info.bar = static_cast<int>(bar) + 1;
    info.beat = static_cast<int>(beat) + 1;
    int next = -1;
    for (int i = 0; i < structure.phrases.size(); ++i) {
        if (structure.phrases.at(i).startSec > positionSec + 1e-3) {
            next = i;
            break;
        }
    }
    info.phrase = next >= 0 ? next - 1 : static_cast<int>(structure.phrases.size()) - 1;
    info.nextPhrase = next;
    if (next >= 0) {
        info.nextSec = structure.phrases.at(next).startSec;
        const double dt = info.nextSec - positionSec;
        info.beatsToNext = dt / T;
        const int beats = static_cast<int>(std::lround(dt / T));
        info.barsToNext = beats / 4;
        info.beatsRemainder = beats % 4;
    }
    return info;
}

Model::Model(QObject* pParent)
        : QObject(pParent) {
}

void Model::clear() {
    m_map = MapData();
    m_tree = TreeData();
    m_assist = AssistData();
    m_structures.clear();
    emit mapChanged();
    emit treeChanged();
    emit assistChanged();
    emit structuresChanged();
}

bool Model::handle(const QJsonObject& command) {
    const QString cmd = command.value(QStringLiteral("cmd")).toString();
    if (cmd == QStringLiteral("ui_map")) {
        handleMap(command);
    } else if (cmd == QStringLiteral("ui_tree")) {
        handleTree(command);
    } else if (cmd == QStringLiteral("ui_structure")) {
        handleStructure(command);
    } else if (cmd == QStringLiteral("ui_assist")) {
        handleAssist(command);
    } else if (cmd == QStringLiteral("ui_jobs")) {
        handleJobs(command);
    } else if (cmd == QStringLiteral("ui_message")) {
        emit message(command.value(QStringLiteral("text")).toString());
    } else {
        return false;
    }
    return true;
}

void Model::handleMap(const QJsonObject& command) {
    const int seq = integer(command.value(QStringLiteral("seq")), 0);
    const int part = integer(command.value(QStringLiteral("part")), 0);
    const int parts = qMax(1, integer(command.value(QStringLiteral("parts")), 1));
    if (part == 0) {
        // The first part carries everything but the points of later parts.
        m_pendingMap = MapData();
        m_pendingSeq = seq;
        m_pendingParts = parts;
        m_receivedParts = 0;
        MapData& m = m_pendingMap;
        const QJsonArray clusters = command.value(QStringLiteral("clusters")).toArray();
        for (const QJsonValue& value : clusters) {
            const QJsonObject o = value.toObject();
            Cluster c;
            c.color = integer(o.value(QStringLiteral("color")), 0);
            c.hex = QColor(o.value(QStringLiteral("hex")).toString());
            c.name = o.value(QStringLiteral("name")).toString();
            c.subtitle = o.value(QStringLiteral("subtitle")).toString();
            c.size = integer(o.value(QStringLiteral("size")), 0);
            c.camelot = num(o.value(QStringLiteral("camelot")), 12.0);
            c.t = num(o.value(QStringLiteral("t")));
            m.clusters.append(c);
        }
        const QJsonArray ticks = command.value(QStringLiteral("ticks")).toArray();
        for (const QJsonValue& value : ticks) {
            const QJsonArray a = value.toArray();
            if (a.size() >= 2) {
                m.ticks.append(qMakePair(integer(a.at(0), 0), num(a.at(1))));
            }
        }
        m.now = integer(command.value(QStringLiteral("now")));
        m.target = integer(command.value(QStringLiteral("target")));
        for (const QJsonValue& v : command.value(QStringLiteral("same")).toArray()) {
            m.same.append(integer(v));
        }
        for (const QJsonValue& v : command.value(QStringLiteral("bridges")).toArray()) {
            m.bridges.append(integer(v));
        }
        m.k = integer(command.value(QStringLiteral("k")), 0);
        m.autoK = command.value(QStringLiteral("autoK")).toBool(false);
        m.kMax = integer(command.value(QStringLiteral("kMax")), 12);
        const QJsonArray range = command.value(QStringLiteral("autoRange")).toArray();
        if (range.size() == 2) {
            m.autoMin = integer(range.at(0), 2);
            m.autoMax = integer(range.at(1), 10);
        }
    } else if (seq != m_pendingSeq) {
        return; // a part of an older map whose first part was lost
    }
    const QJsonArray points = command.value(QStringLiteral("points")).toArray();
    for (const QJsonValue& value : points) {
        const QJsonArray a = value.toArray();
        if (a.size() < 7) {
            continue;
        }
        MapPoint p;
        p.trackId = integer(a.at(0));
        p.camelot = integer(a.at(1), 12);
        p.major = integer(a.at(2), 0) == 1;
        p.t = num(a.at(3));
        p.energy = num(a.at(4), -1);
        p.color = integer(a.at(5), 0);
        p.bpm = num(a.at(6));
        m_pendingMap.points.append(p);
    }
    ++m_receivedParts;
    if (m_receivedParts >= m_pendingParts) {
        m_map = m_pendingMap;
        m_pendingSeq = -1;
        emit mapChanged();
    }
}

void Model::handleTree(const QJsonObject& command) {
    TreeData tree;
    const QJsonObject now = command.value(QStringLiteral("now")).toObject();
    if (!now.isEmpty()) {
        tree.valid = true;
        tree.nowId = integer(now.value(QStringLiteral("id")));
        tree.nowTitle = now.value(QStringLiteral("title")).toString();
        tree.nowArtist = now.value(QStringLiteral("artist")).toString();
        tree.nowKey = now.value(QStringLiteral("key")).toString();
        tree.nowBpm = num(now.value(QStringLiteral("bpm")));
        tree.nowCluster = now.value(QStringLiteral("cluster")).toString();
        tree.nowHex = QColor(now.value(QStringLiteral("hex")).toString());
        tree.same = parseBranch(command.value(QStringLiteral("same")).toObject());
        for (const QJsonValue& b : command.value(QStringLiteral("bridges")).toArray()) {
            tree.bridges.append(parseBranch(b.toObject()));
        }
    }
    m_tree = tree;
    emit treeChanged();
}

void Model::handleStructure(const QJsonObject& command) {
    const QString deck = command.value(QStringLiteral("deck")).toString();
    if (deck.isEmpty()) {
        return;
    }
    const QJsonValue phrases = command.value(QStringLiteral("phrases"));
    if (!phrases.isArray()) {
        m_structures.remove(deck);
    } else {
        Structure s;
        s.trackId = integer(command.value(QStringLiteral("trackId")));
        s.firstDownbeat = num(command.value(QStringLiteral("firstDownbeat")));
        s.period = num(command.value(QStringLiteral("period")), 0.5);
        s.phrases = parsePhrases(phrases);
        m_structures.insert(deck, s);
    }
    emit structuresChanged();
}

void Model::handleAssist(const QJsonObject& command) {
    AssistData a;
    a.leaderTrackId = integer(command.value(QStringLiteral("leaderTrackId")));
    const QJsonObject target = command.value(QStringLiteral("target")).toObject();
    if (!target.isEmpty()) {
        a.targetId = integer(target.value(QStringLiteral("id")));
        a.targetTitle = target.value(QStringLiteral("title")).toString();
        a.targetDeck = target.value(QStringLiteral("deck")).toString();
        a.targetDuration = num(target.value(QStringLiteral("duration")));
        a.targetPhrases = parsePhrases(target.value(QStringLiteral("phrases")));
    }
    for (const QJsonValue& value : command.value(QStringLiteral("options")).toArray()) {
        const QJsonObject o = value.toObject();
        Option opt;
        opt.boundarySec = num(o.value(QStringLiteral("boundarySec")));
        opt.entrySec = num(o.value(QStringLiteral("entrySec")));
        opt.score = num(o.value(QStringLiteral("score")));
        opt.main = o.value(QStringLiteral("main")).toString();
        opt.sub = o.value(QStringLiteral("sub")).toString();
        a.options.append(opt);
    }
    a.hint = command.value(QStringLiteral("hint")).toString();
    m_assist = a;
    if (m_highlightedOption >= m_assist.options.size()) {
        m_highlightedOption = -1;
    }
    emit assistChanged();
}

void Model::handleJobs(const QJsonObject& command) {
    auto parse = [](const QJsonObject& o) {
        JobState j;
        j.running = o.value(QStringLiteral("running")).toBool(false);
        j.ready = integer(o.value(QStringLiteral("ready")), 0);
        j.total = integer(o.value(QStringLiteral("total")), 0);
        j.done = integer(o.value(QStringLiteral("done")), 0);
        j.todo = integer(o.value(QStringLiteral("todo")), 0);
        j.failed = integer(o.value(QStringLiteral("failed")), 0);
        j.current = o.value(QStringLiteral("current")).toString();
        j.result = o.value(QStringLiteral("result")).toString();
        return j;
    };
    m_jobs.valid = true;
    m_jobs.librosa = command.value(QStringLiteral("librosa")).toBool(true);
    m_jobs.demo = command.value(QStringLiteral("demo")).toBool(false);
    m_jobs.energy = parse(command.value(QStringLiteral("energy")).toObject());
    m_jobs.structure = parse(command.value(QStringLiteral("structure")).toObject());
    m_jobs.genre = parse(command.value(QStringLiteral("genre")).toObject());
    emit jobsChanged();
}

const Structure* Model::structureFor(const QString& group, int trackId) const {
    auto it = m_structures.constFind(group);
    if (it == m_structures.constEnd() || it->trackId != trackId) {
        return nullptr;
    }
    return &it.value();
}

void Model::setHighlightedOption(int index) {
    if (index == m_highlightedOption) {
        return;
    }
    m_highlightedOption = index;
    emit highlightChanged();
}

} // namespace kmeansdj
