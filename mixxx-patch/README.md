# Mixxx 橋（KmeansDjBridge）

這是給 Mixxx **2.5.6** 的 patch。它在 Mixxx 裡加了一個小小的 UDP 橋，讓 Mixxx 和 k-means DJ 後端可以互相傳訊息：

- **Mixxx → 後端**：換歌、載入曲目時即時通知，後端的「正在播」和推薦清單會自動更新。
- **後端 → Mixxx**：在網頁上按推薦清單的「載入」，Mixxx 就把那首歌放進**沒在播的 deck**。正在播的 deck 永遠不會被覆蓋。
- **推薦直接出現在 Mixxx 裡**：橋會維護一個叫「**k-means 推薦**」的播放清單，每次換歌自動更新。表演時不用看網頁，在 Mixxx 的曲庫側欄點開它就好。
- **K-MEANS 面板**（LateNight skin）：2D 分群圖、推薦樹、接歌助手直接畫在 Mixxx 裡，表演時不用切到網頁。
- **概覽圖上的段落**：每個 deck 的整首概覽圖（overview）下緣有段落色帶，並標出建議的切出、切入點。所有 skin 都有。
- **接歌助手**：按「排程」時，橋會把要接的歌載入沒在播的 deck、對準切入點、開 Quantize 和 Sync，然後在正在播的歌走到段落邊界的那一刻自動按下 play。

改動的檔案：

| 檔案 | 內容 |
|---|---|
| `src/kmeansdj/kmeansdjbridge.h/.cpp` | 新增：UDP 橋、載入、自動起播 |
| `src/kmeansdj/kmeansdjmodel.h/.cpp` | 新增：後端推過來的分群圖、推薦樹、段落、接歌選項 |
| `src/kmeansdj/wkmeanspanel.h/.cpp` | 新增：K-MEANS 面板（推薦樹、接歌助手、k 的設定） |
| `src/kmeansdj/wkmeansmap.h/.cpp` | 新增：2D 分群圖 |
| `src/kmeansdj/kmeansdjoverlay.h/.cpp` | 新增：在概覽圖上畫段落色帶與切入點 |
| `src/kmeansdj/dlgprefkmeansdj.h/.cpp` | 新增：偏好設定的「Add-ons」頁 |
| `src/preferences/dialog/dlgpreferences.cpp` | 把 Add-ons 頁加進偏好設定（8 行） |
| `src/widget/woverview.cpp` | 呼叫上面的 overlay（14 行） |
| `src/library/analysis/dlganalysis.h/.cpp` | 「分析」頁的下拉選單和 k-means 分析進度 |
| `src/skin/legacy/legacyskinparser.h/.cpp` | 新的 skin 元件 `<KmeansDJ>`（20 行） |
| `res/skins/LateNight/kmeansdj_rack.xml`、`skin.xml`、`toolbar.xml` | 面板的位置和工具列的 K-MEANS 按鈕 |
| `src/coreservices.h/.cpp` | Mixxx 啟動時建立橋並啟動安裝好的後端、關閉時先釋放它 |
| `CMakeLists.txt` | 把新檔案加進編譯清單（5 行） |

## 表演時：K-MEANS 面板

用 LateNight skin（Mixxx 預設的 skin）時，deck 下方會多一塊面板，工具列右邊的 **K-MEANS** 按鈕可以開關。由左到右：

1. **k-means 分群**：2D 分群圖。角度是 Camelot 調性（12 在正上方、順時針），離中心越遠 BPM 越快，顏色是群，**越亮能量越高**。圓點是小調、菱形是大調。白圈是正在播的歌，黃圈是要接的歌，細圈是推薦的歌。
   - 滑鼠停在點上看曲名；**點一下**設為要接的歌；**點兩下**直接載入沒在播的 deck。
   - 上面的 **k** 和「自動」可以改群數，網頁上的 3D 圖會一起更新。

## 分析歌曲：曲庫的「分析」頁

所有跟分析有關的功能都集中在曲庫側欄的「分析」（Analyze）頁。「分析」按鈕左邊有一個下拉選單：

| 選項 | 做什麼 |
|---|---|
| Mixxx：BPM、調性、ReplayGain | Mixxx 原本的分析 |
| k-means：能量 | 後端用 librosa 算響度、亮度、鼓點密度；算完自動重新分群 |
| k-means：段落（接歌助手） | 後端用 Mixxx 的 beatgrid 找小節線和 8 小節段落 |
| k-means：曲風（只補沒有標籤的歌） | 後端先查 MusicBrainz，查不到用聲音模型；結果用 `set_genres` 寫進 Genre 欄，只填空白的 |
| 分析全部 | 先做 Mixxx 的分析；完成後後端重新讀資料庫（拿到新的 BPM、調性、beatgrid），再算能量、段落、補曲風 |

用法：選項目 → 在表格裡選歌（「全選」可以選全部）→ 按「分析」。進度顯示在按鈕右邊；分析中按鈕變成「停止分析」，一個按鈕停掉所有正在跑的分析，已經分析好的會保留。已經分析過的歌不會重算。段落分析時，表演中需要的歌（正在播的、要接的）會插隊先做。下拉選單的選擇會記住。
2. **推薦下一首**：資料夾式的分支。
   - 「群內：…（維持氛圍）」：同一群裡最接近的歌。
   - 「換到「…」」：每一群一個資料夾，裡面是往那一群過渡最順的歌。點資料夾開合，開合狀態會記住。
   - 點一下歌設為要接的歌；按右邊的「**載入**」（或點兩下）一鍵放上沒在播的 deck。正在播的 deck 不會被覆蓋。
3. **接歌助手**：正在播第幾小節、離下一段還有幾小節幾拍，要接的歌的段落色帶，以及所有接歌組合。滑鼠移到組合上，兩個 deck 的概覽圖會用黃線標出切出點和切入點；按「**排程**」就會在那個邊界自動起播，排程中可以按「取消」。
   - 滑鼠停在組合清單上時，清單不會重新排列（避免點錯）；已經過了的組合會變成「已過」。

其他 skin（Deere、Tango、Shade）沒有這塊面板，但概覽圖上的段落色帶一樣會出現。

## 表演時：在 Mixxx 的播放清單看推薦

1. 後端和改過的 Mixxx 都開著、網頁顯示「已連線」之後，Mixxx 左邊曲庫側欄的「播放清單」下面會出現 🔒「**k-means 推薦**」。
2. 點開它（只要點一次，之後它會保持選取）。內容就是目前的推薦：
   - 前面是**群內**推薦（最多 10 首），由近到遠排序，適合維持目前的氛圍。
   - 後面是**跨群**的橋（最多 5 首），適合換氣氛。
3. 每次換歌，清單會在 2 秒左右內自動更新；已經播過的歌不會再出現。
4. 用 **DDJ-200** 操作（Mixxx 內建 mapping）：
   - 按住左邊 **SHIFT** + 轉 **jog**：在清單裡上下移動。
   - 按住左邊 **SHIFT** + **耳機 CUE 1 / 2**：把選中的歌載入左 / 右 deck。

這個播放清單是鎖定的（🔒），所以不會被你不小心拖進或刪掉歌；只有橋會改它。想保留某一次的推薦，可以在清單上按右鍵「複製」成一般播放清單。

## 接歌助手怎麼對拍

1. **對準**（`prepare`）：把要接的 deck 跳到切入點（對方某個 8 小節段落的第一拍），打開 Quantize，再依序打開正在播的 deck 和要接的 deck 的 Sync，讓兩邊 BPM 一致。
2. **排程**（`arm`）：橋每 2 毫秒檢查一次正在播的 deck 的位置，一到段落邊界就按 play。實測誤差 1～5 毫秒。
3. **補正**：因為開了 Quantize，按下 play 的瞬間 Mixxx 會再把相位對齊到最近的拍子，剩下的毫秒誤差也會被吃掉。實測兩個 deck 的拍子相差 0.7 毫秒。

這些情況會自動取消排程，網頁會跳出原因：正在播的歌停了或換了、你手動按了要接的 deck 的 play、正在播的歌跳過了邊界（例如用了 loop 或 hotcue）。

**橋不會寫入 hotcue**，也不會改你的 beatgrid；切入點只存在後端，選好之後才傳給 Mixxx。

## 它怎麼知道「正在播哪首」

直接沿用 Mixxx 內建的判斷（`PlayerInfo`，Mixxx 的廣播和播放歷史也是用它）：在正在播放的 deck 中，取「音量推子 × crossfader」最大的那個。所以用 crossfader 或推子把歌混過去之後，最多約 2 秒就會切換。

## 在 Ubuntu 上編譯（建議）

在 kmeans-dj 專案資料夾裡執行：

```bash
bash tools/build_mixxx_ubuntu.sh
```

它會把 Mixxx 2.5.6 下載到 `~/mixxx-kmeans`、套用 patch、用 Mixxx 官方的 `tools/debian_buildenv.sh` 安裝相依套件（會問 sudo 密碼）、編譯。完成後執行：

```bash
~/mixxx-kmeans/build/mixxx --developer
```

自己編譯的 Mixxx 和用 apt 安裝的 Mixxx 共用 `~/.mixxx` 資料夾（曲庫、設定、控制器 mapping）。兩者版本要相容（都是 2.5.x），第一次執行前建議先備份 `~/.mixxx/mixxxdb.sqlite`。

## 在 Windows 上編譯

需要大約 15 GB 硬碟空間，第一次編譯視電腦速度約 20～60 分鐘。

### 1. 安裝工具

1. **Visual Studio 2022 Community**（免費）。安裝時勾選工作負載「**使用 C++ 的桌面開發**」，右側的「**適用於 Windows 的 C++ CMake 工具**」也要勾（預設就有）。
2. **Git for Windows**：<https://git-scm.com/download/win>

### 2. 下載 Mixxx 原始碼並套用 patch

從開始選單開啟「**x64 Native Tools Command Prompt for VS 2022**」，然後：

```bat
cd C:\
git clone --branch 2.5.6 --depth 1 https://github.com/mixxxdj/mixxx.git
cd mixxx
git apply --whitespace=nowarn C:\路徑\kmeans-dj\mixxx-patch\kmeans-dj-bridge.patch
```

沒有任何訊息就代表成功。路徑換成你解壓縮 kmeans-dj 的位置。

### 3. 下載編譯用的相依套件

```bat
tools\windows_buildenv.bat
```

它會從 Mixxx 官方伺服器下載預先編好的相依套件（約 1～2 GB），解壓縮到 `buildenv` 資料夾，並產生 `CMakeSettings.json`。最後出現「Press any key」時按任意鍵。

### 4a. 用 Visual Studio 編譯（建議）

1. 開啟 Visual Studio →「開啟本機資料夾」→ 選 `C:\mixxx`。
2. 等它自動跑完 CMake 設定（下方「輸出」視窗會顯示 CMake generation finished）。
3. 上方工具列的設定下拉選單選 **`x64__portable`**。
4. 「建置」→「全部建置」。
5. 上方的啟動項目選 **`mixxx.exe`**，按綠色箭頭執行。

### 4b. 或用命令列編譯

在同一個 Native Tools 命令提示字元視窗（第 3 步之後環境變數已經設好）：

```bat
cmake -G Ninja -S . -B build\kmeans -DCMAKE_BUILD_TYPE=RelWithDebInfo ^
  -DCMAKE_TOOLCHAIN_FILE=%MIXXX_VCPKG_ROOT%\scripts\buildsystems\vcpkg.cmake ^
  -DMIXXX_VCPKG_ROOT=%MIXXX_VCPKG_ROOT% -DVCPKG_TARGET_TRIPLET=x64-windows ^
  -DQT6=ON -DSTATIC_DEPS=OFF -DOPTIMIZE=portable -DFFMPEG=OFF -DKEYFINDER=OFF ^
  -DBUILD_TESTING=OFF -DBUILD_BENCH=OFF
cmake --build build\kmeans --target mixxx
build\kmeans\mixxx.exe
```

### 5. 確認橋有啟動

自己編譯的 Mixxx 和原本安裝的 Mixxx 共用同一個設定資料夾和曲庫（`%LOCALAPPDATA%\Mixxx`），所以你的歌、分析結果、DDJ-200 設定都會在。**第一次使用前，建議先備份 `%LOCALAPPDATA%\Mixxx\mixxxdb.sqlite`。**

用開發者模式啟動，可以在日誌裡看到橋的訊息：

```bat
mixxx.exe --developer
```

日誌（「說明」→「開啟日誌」，或 `%LOCALAPPDATA%\Mixxx\mixxx.log`）裡應該有：

```
KmeansDjBridge listening for commands on 127.0.0.1: 9101 , sending events to 127.0.0.1: 9100
```

## 已經編譯過，要換成新版 patch

**最簡單：雙擊 kmeans-dj 資料夾裡的 `install-windows.bat`**，套 patch、編譯、安裝後端一次做完（見主 README 的「安裝插件」）。

以下是手動的做法。patch 有更新時，不用重新下載相依套件，只要換 patch 再編一次。用「x64 Native Tools Command Prompt」或一般 cmd（**不要用 PowerShell**）：

```bat
cd /d C:\mixxx
git checkout -- .
git clean -fd src\kmeansdj res\skins\LateNight
git apply C:\kmeans-dj\mixxx-patch\kmeans-dj-bridge.patch
call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvarsall.bat" x64 -vcvars_ver=14.44
cmake --build build\kmeans --target mixxx
```

只會重新編譯改到的檔案，幾分鐘就好。`git checkout -- .` 會丟掉你在 Mixxx 原始碼裡的其他修改，如果有自己改過東西要先備份。

## 後端自動啟動

Mixxx 啟動時，橋會找 `mixxx.exe` 旁邊的 `kmeansdj` 資料夾（或環境變數 `KMEANSDJ_HOME` 指的資料夾），用裡面的 `python\Scripts\python.exe` 在背景（沒有視窗）啟動後端：

```
python -m backend.server --auto-k --db <Mixxx 設定>\mixxxdb.sqlite --data-dir <Mixxx 設定>\kmeansdj --parent-pid <Mixxx 的 PID> --port <3D 網頁的連接埠>
```

- 已經有後端在跑（佔用 UDP 9100，例如開發時手動開的）：不啟動，直接用那個。
- 環境變數 `MIXXX_KMEANSDJ_AUTOSTART=0`，或偏好設定 → Add-ons 取消「Mixxx 啟動時自動啟動後端」：不啟動。
- 偏好設定 → Add-ons 的「重新啟動後端」：送 `bye`、等舊的結束，再開一個新的（只限 Mixxx 自己開的後端；外部開的會顯示「外部」）。改連接埠時也會自動這樣做。
- Mixxx 關閉時送出 `bye`，後端收到就正常結束；Mixxx 當掉的話，後端每 3 秒檢查 Mixxx 的 PID，發現不在了也會結束。
- 後端的輸出寫在 `<Mixxx 設定>\kmeansdj\backend.log`，K-MEANS 面板連不上時會顯示原因（還沒安裝、啟動中、啟動失敗）。

## 一起使用

1. 啟動改過的 Mixxx。
2. 啟動後端（Mixxx 模式預設就會開啟橋）：

   ```bat
   python -m backend.server
   ```

3. 開 <http://127.0.0.1:8000>，右上角「Mixxx」區塊顯示「已連線」，下面列出每個 deck 的狀態。
4. 在 Mixxx 播一首歌，推薦清單會自動更新；按推薦旁邊的「載入」，歌就進到另一個 deck。

先關掉後端或先關掉 Mixxx 都沒關係，另一邊會自動重連（後端每 3 秒檢查一次，Mixxx 每 5 秒送一次狀態）。

## 沒編譯 Mixxx 也能先試：假的 Mixxx

`tools/fake_mixxx.py` 模擬這個橋的協定和兩個 deck：

```bat
python -m backend.server --demo --bridge
python tools\fake_mixxx.py --auto-mix 20
```

在網頁上按「載入」，假的 Mixxx 會把歌放進空的 deck；`--auto-mix 20` 讓它每 20 秒自動「混」到剛載入的那首，正在播和推薦就會跟著換。

## 設定

進階設定在 Mixxx 的**偏好設定 → Add-ons**，存在 `mixxx.cfg` 的 `[KmeansDJ]`：

| 鍵 | 預設 | 鍵 | 預設 |
|---|---|---|---|
| `autostart` | 1 | `web_port` | 8000 |
| `auto_k_min` | 3 | `auto_k_max` | 10 |
| `tracks_per_cluster` | 20 | `rec_same` | 12 |
| `rec_per_cluster` | 6 | `sync_playlist` | 1 |
| `playlist_same` | 10 | `playlist_bridges` | 5 |
| `arm_sync` | 1 | `min_lead_beats` | 4 |
| `max_options` | 8 | `genre_musicbrainz` | 1 |
| `genre_model` | 1 | `genre_min_score` | 0.10 |

`autostart` 和 `web_port` 由 Mixxx 自己用；其他的值放在每個 `hello`／`status` 的 `"settings"` 裡送給後端，後端發現有變就套用（`backend/settings.py` 會再檢查一次範圍）。按「套用」時橋會馬上多送一次 `status`。`analyze_what` 記住「分析」頁下拉選單上次選的項目。

另外可以用環境變數調整（在啟動 Mixxx 之前設定）：

| 變數 | 預設 | 說明 |
|---|---|---|
| `MIXXX_KMEANSDJ` | 開 | 設成 `0` 關閉整個橋 |
| `MIXXX_KMEANSDJ_EVENT_PORT` | 9100 | Mixxx 送事件的目的埠（後端的 `--bridge-port`） |
| `MIXXX_KMEANSDJ_COMMAND_PORT` | 9101 | Mixxx 接收指令的埠（後端的 `--mixxx-port`） |

兩個埠都只綁在 127.0.0.1，網路上的其他電腦連不進來；Mixxx 也只接受本機送來的指令。

## 通訊協定

每個 UDP 封包是一個 JSON 物件。

Mixxx → 後端（9100）：

```json
{"type":"hello","version":1,"currentDeck":"[Channel1]","decks":[{"deck":"[Channel1]","playing":true,"track":{...}}]}
{"type":"status", ...同上，每 5 秒一次；按偏好設定的「套用」時也會送}
// hello 和 status 都附上 "settings":{"auto_k_min":3,"auto_k_max":10,...,"genre_min_score":0.1}
{"type":"now_playing","deck":"[Channel2]","track":{"id":123,"title":"...","artist":"...","bpm":124.0,"keyId":22,"keyText":"Am","location":"..."}}
{"type":"loaded","deck":"[Channel2]","track":{...}}
{"type":"ack","cmd":"load","deck":"[Channel2]","trackId":123,"message":"loading"}
{"type":"error","cmd":"load","trackId":123,"message":"deck is playing"}
{"type":"positions","currentDeck":"[Channel1]","decks":[{"deck":"[Channel1]","pos":63.2,"duration":372.5,"playing":true,"bpm":124.0,"trackId":13}],"armed":null}
{"type":"prepared","requestId":"a1","deck":"[Channel2]","pos":30.97,"sync":true}
{"type":"armed","requestId":"a2","deck":"[Channel2]","leader":"[Channel1]","atSec":77.42,"leaderPos":63.2}
{"type":"launched","deck":"[Channel2]","leader":"[Channel1]","atSec":77.42,"lateMs":0.8}
{"type":"cancelled","deck":"[Channel2]","reason":"leader stopped"}
{"type":"bye"}
```

`positions` 只在有 deck 在播、或剛停下時送（每 0.1 秒）。

後端 → Mixxx（9101）：

```json
{"cmd":"ping"}
{"cmd":"load","trackId":123,"deck":"auto","play":false}
{"cmd":"set_recommendations","trackIds":[12,7,33]}
{"cmd":"prepare","requestId":"a1","deck":"[Channel2]","sec":30.97,"sync":true}
{"cmd":"arm","requestId":"a2","deck":"[Channel2]","leader":"[Channel1]","atSec":77.42}
{"cmd":"cancel_arm"}
{"cmd":"ui_map","seq":3,"part":0,"parts":1,"points":[[id,camelot,major,t,energy,color,bpm],...],"clusters":[...],"k":6,"autoK":true,...}
{"cmd":"ui_tree","now":{...},"same":{"name":"...","tracks":[...]},"bridges":[{"name":"...","tracks":[...]}]}
{"cmd":"ui_structure","deck":"[Channel1]","trackId":13,"period":0.4839,"firstDownbeat":0.75,"phrases":[[start,end,"drop",energy,"高潮"],...]}
{"cmd":"ui_assist","leaderTrackId":13,"target":{...},"options":[{"boundarySec":..,"entrySec":..,"main":"...","sub":"..."}],"hint":"..."}
{"cmd":"ui_message","text":"..."}
{"cmd":"set_genres","items":[{"trackId":13,"genre":"Future Bass"}]}
```

`set_genres` 只會填 Genre 是空白的歌，不會覆蓋使用者自己填的。

`ui_*` 是給 K-MEANS 面板畫圖用的資料，內容沒變就不會重送；分群圖太大時會分成好幾個封包（`part`／`parts`）。面板上的操作用 `{"type":"ui","action":"set_k"|"auto_k"|"select_target"|"launch"|"refresh",...}` 送回後端。

`prepare` 和 `arm` 失敗時回 `error`，`message` 可能是 `track not loaded`、`deck is playing`、`position out of range`、`leader is not playing`、`boundary already passed`。

`set_recommendations` 會把「k-means 推薦」播放清單的內容換成這些曲目（依順序），不存在就建立，並且保持鎖定。可以用 `"playlist"` 指定別的名稱，但不能是 Auto DJ 或播放歷史這類 Mixxx 保留的清單。

`deck` 可以是 `"auto"`（挑一個沒在播、不是目前主播的 deck，優先選空的）或指定 `"[Channel2]"`。指定的 deck 正在播放時會拒絕，除非加上 `"force":true`。

`trackId` 就是 Mixxx 資料庫 `library` 表的 `id`，和後端裡的 `mixxx:123` 對應。

## 備註

- 橋用 `ControlProxy` 改 Mixxx 的控制項（`playposition`、`sync_enabled`、`quantize`、`play`）。直接呼叫 `ControlObject::set` 不會通知音訊引擎，跳轉會被忽略。

- patch 的 C++ 原始碼全部是 ASCII（中文的清單名稱用 `\u` 跳脫字元寫）。因為 Mixxx 編譯時沒有加 MSVC 的 `/utf-8`，在繁體中文 Windows（Big5 字碼頁）上，原始碼裡的中文字可能被讀錯。
