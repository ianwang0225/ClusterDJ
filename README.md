# k-means DJ

用 k-means 把 DJ 曲目依「調性、BPM、能量」分群，做成 Mixxx 的插件：表演時在 Mixxx 裡直接看到分群圖、推薦下一首，還有幫你對準小節、自動起播的接歌助手。另外有一個 3D 網頁，展示 k-means 的分群結果和演算法過程。

k-means 是自己用 numpy 手寫的（`backend/kmeans.py`），每一步迭代都有記錄，網頁上可以一步一步播放。

## 功能一覽

| 在哪裡 | 功能 |
|---|---|
| Mixxx 的 **K-MEANS 面板** | 2D 分群圖（角度＝調性、半徑＝BPM、亮度＝能量）、群數設定 |
| | 推薦下一首：「群內」和「換到某一群」的資料夾，一鍵載入沒在播的 deck |
| | 接歌助手：小節倒數、所有接歌組合、按一下在段落邊界自動起播 |
| Mixxx 每個 deck 的**整首概覽圖** | 段落色帶（前奏、鋪陳、高潮、間奏…）、建議的切出點和切入點 |
| Mixxx 曲庫的**「分析」頁** | 下拉選單選要分析什麼：Mixxx（BPM、調性）、能量、段落、補曲風，或全部 |
| Mixxx 的**播放清單** | 「k-means 推薦」清單自動更新，可以用 DDJ-200 瀏覽、載入 |
| Mixxx 的**偏好設定 → Add-ons** | 進階設定：後端、自動選 k 的範圍、推薦幾首、接歌助手、補曲風 |
| **3D 網頁** | 3D 圓柱分群圖、k-means 迭代動畫、選 k 的圖表、空間權重（展示用） |

---

## 安裝（Windows）

### 需要的東西

- Windows 10／11
- [Git](https://git-scm.com/download/win)
- [Python](https://www.python.org/downloads/) 3.10 以上（安裝時勾選「Add python.exe to PATH」）
- Visual Studio 2022 或 2026，勾選「使用 C++ 的桌面開發」，並在「個別元件」加勾 **MSVC v143 - VS 2022 C++ x64/x86 建置工具**。Mixxx 2.5 用的 Qt 需要這個 14.44 版工具組；VS 2026 預設的新版工具組會編不過。
- 硬碟空間約 10 GB：Mixxx 原始碼與編譯相依套件，加上插件的 Python 環境約 500 MB

### 第一次：下載並編譯 Mixxx（只要做一次）

詳細步驟和疑難排解在 [`mixxx-patch/README.md`](mixxx-patch/README.md)，大致是：

1. 從開始選單開啟「**x64 Native Tools Command Prompt**」（不要用 PowerShell），下載 Mixxx 2.5.6 的原始碼並下載編譯用的相依套件：

   ```bat
   cd /d C:\
   git clone --branch 2.5.6 --depth 1 https://github.com/mixxxdj/mixxx.git
   cd mixxx
   tools\windows_buildenv.bat
   ```

2. 照 `mixxx-patch/README.md` 的步驟 4b 設定一次 CMake，編譯資料夾用 `build\kmeans`。

做完這兩步，`C:\mixxx\build\kmeans` 裡就有編譯設定了，之後都交給安裝器。

### 安裝插件

1. 關掉 Mixxx。
2. 雙擊這個資料夾裡的 **`install-windows.bat`**。

安裝器會依序：

1. 把 `mixxx-patch\kmeans-dj-bridge.patch` 套到 `C:\mixxx`。如果原始碼裡有舊版的修改，會先問你，同意後備份到 `git stash` 再套新版。
2. 自動找到 Visual Studio、載入 14.44 工具組，重新編譯 Mixxx（只編改到的檔案）。
3. 把後端、網頁和專用的 Python 環境裝到 `C:\mixxx\build\kmeans\kmeansdj`，並下載判斷曲風用的聲音模型（約 18 MB）。第一次要下載套件，會花幾分鐘。
4. 把舊的分析結果（`energy_cache.json`、`structure_cache.json`、`genre_cache.json`）併到 `%LOCALAPPDATA%\Mixxx\kmeansdj`。

看到「安裝完成」就好了。之後**只要打開 `C:\mixxx\build\kmeans\mixxx.exe`**，後端會在背景自動啟動、關掉 Mixxx 時一起結束。這個 kmeans-dj 資料夾可以刪掉。

Mixxx 原始碼不在 `C:\mixxx` 的話，在命令提示字元執行：

```bat
install-windows.bat --mixxx D:\你的路徑\mixxx
```

**建議**：自己編譯的 Mixxx 和官方版共用同一個曲庫（`%LOCALAPPDATA%\Mixxx`），第一次使用前先備份 `%LOCALAPPDATA%\Mixxx\mixxxdb.sqlite`。

### 更新

下載新版（或 `git pull`），關掉 Mixxx，再雙擊一次 `install-windows.bat`。分析過的資料會保留。

### 移除

- 移除插件：刪掉 `C:\mixxx\build\kmeans\kmeansdj` 資料夾。Mixxx 還是改過的版本，只是不會自動開後端，K-MEANS 面板會顯示「還沒安裝插件」。
- 連 Mixxx 的修改一起還原：在 `C:\mixxx` 執行 `git stash --include-untracked`（把修改收起來，之後還能找回），再執行 `git switch --detach 2.5.6`，然後重新編譯。
- 分析資料在 `%LOCALAPPDATA%\Mixxx\kmeansdj`，不要了可以刪掉。

---

## 使用

### 1. 先分析曲庫

分群需要每首歌的 BPM、調性和能量；接歌助手需要段落；群的名稱會用到曲風。全部在 Mixxx 裡做：

1. 曲庫左邊的側欄點「**分析**」（Analyze）。
2. 上方選「全部」顯示所有歌，按「**全選**」（或只選要分析的歌）。
3. 「分析」按鈕左邊的下拉選單選要分析什麼：

   | 選項 | 做什麼 | 什麼時候用 |
   |---|---|---|
   | Mixxx：BPM、調性、ReplayGain | Mixxx 原本的分析 | 剛加進曲庫的歌 |
   | k-means：能量 | 算響度、亮度、鼓點密度，算完自動重新分群 | 分群圖的半徑、亮度 |
   | k-means：段落（接歌助手） | 找小節線和 8 小節段落 | 接歌助手 |
   | k-means：曲風（只補沒有標籤的歌） | 判斷曲風，寫進 Mixxx 的 Genre 欄 | 檔案沒有曲風標籤的歌 |
   | **分析全部** | 先做 Mixxx 的分析，完成後再算能量、段落、補曲風 | 第一次用、加了新歌 |

4. 按「**分析**」。進度顯示在按鈕右邊；按「停止分析」可以隨時停，已經分析好的會保留。

已經分析過的歌不會重算，所以加了新歌之後，選「分析全部」再按一次就只會補新的。段落分析時，正在播和要接的歌會插隊先做，邊分析邊表演也沒問題。

#### 自動補曲風

Mixxx 不會偵測曲風，Genre 欄的內容是從音檔的標籤讀來的；很多音檔沒有寫。「k-means：曲風」會幫**Genre 是空白的歌**補上，已經有曲風的歌（包括你自己填的）絕對不會被改：

1. **先查網路（MusicBrainz）**：用「歌手 + 專輯」查專輯的曲風，查不到再查歌手的曲風。曲風是人工標的，比較可靠。同一張專輯只查一次；MusicBrainz 規定每秒最多查 1 次，所以第一次會比較慢。
2. **查不到再用聲音模型**：MTG 的 Discogs-EffNet 聽音訊，從 Discogs 的 400 種風格裡挑最像的一種。不需要網路。最像的風格分數太低時不填，寧可留白也不亂填。

結果寫進 Mixxx 曲庫的 Genre 欄（只寫進 Mixxx 的資料庫，不會改音檔），表格裡看得到，不滿意可以直接雙擊修改。補完之後群的名稱會自動更新，例如「中能量 Future Bass」。

聲音模型的授權是 CC BY-NC-SA 4.0，只能用在非商業用途（課堂作業沒問題）。模型對小眾風格（例如 kawaii future bass）不一定分得準，有些歌可能會被判成相近的大類。

### 2. K-MEANS 面板

使用 LateNight skin（Mixxx 預設）時，deck 下方會有一塊面板。工具列右邊的 **K-MEANS** 按鈕可以開關。由左到右分成三塊：

**k-means 分群（2D 圖）**

- 角度是 Camelot 調性（12 在正上方、順時針），離中心越遠 BPM 越快，顏色是群，**越亮能量越高**。圓點是小調（A），菱形是大調（B）。
- 白圈：正在播的歌。黃圈：要接的歌（黃色虛線連到它）。細圈：推薦的歌。
- 滑鼠停在點上看曲名、調性、BPM、能量。**點一下**設為要接的歌；**點兩下**直接載入沒在播的 deck。
- 上方的 **k** 改群數，**自動**讓程式用輪廓係數自己選；**3D** 在瀏覽器打開 3D 網頁。

**推薦下一首**

- 「**群內：…（維持氛圍）**」：同一群裡最接近、還沒播過的歌。
- 「**換到「…」**」：每一群一個資料夾，裡面是往那一群過渡最順的歌，用來換氣氛。點資料夾開合，開合狀態會記住。
- 每一列顯示調性、BPM（括號是和正在播的差距）、能量（↑↓→ 是比正在播的高、低、差不多）。
- **點一下**歌設為要接的歌；按右邊的「**載入**」（或點兩下）放到沒在播的 deck。正在播的 deck 永遠不會被覆蓋。

**接歌助手**

- 最上面：正在播第幾小節、第幾拍、現在是哪一段，以及「**下一段（高潮）：3 小節 1 拍**」的倒數。最後 2 小節變黃色。
- 「要接」：目前選的要接的歌，和它的段落色帶。
- 下面是**所有接歌組合**，依分數排序。每一列是「幾小節後 → 從對方第幾小節（哪一段）切入」，下一行寫理由，例如「這首接下來要進間奏，正好換歌」「對方這段有鼓，好疊拍」。不只看頭尾，歌播到一半也能接。
- 滑鼠移到某個組合上，兩個 deck 的概覽圖會用**黃線**標出切出點和切入點。滑鼠停在清單上時清單不會重排，避免點錯；已經過了的組合會變成「已過」。
- 按「**排程**」：Mixxx 會把要接的歌載入沒在播的 deck、跳到切入點、開 Sync，在那個段落邊界**自動按下 play**（誤差幾毫秒，Quantize 會再補正）。你只要專心推 crossfader 和 EQ。
- 排程之後會顯示「已排程：Deck 2 會在 3 小節 1 拍後自動起播」，可以按「取消」。正在播的歌停了、換了、你手動按了 play，或用 loop 跳過了邊界，排程會自動取消。

### 3. 整首概覽圖上的段落

每個 deck 上方那條整首歌的概覽圖，下緣多了一條**段落色帶**：

| 顏色 | 段落 |
|---|---|
| 藍灰 | 前奏 |
| 黃 | 鋪陳（build） |
| 紅 | 高潮（drop） |
| 青 | 間奏（breakdown） |
| 藍 | 律動段 |
| 灰 | 尾奏 |

顏色越深代表那段能量越低。正在播的 deck 會用白色三角形標出建議的切出點，載入要接的歌的 deck 會標出切入點；排程後，起播點是一條藍色虛線。這個色帶所有 skin 都有，不限 LateNight。

### 4. 「k-means 推薦」播放清單

推薦也會同步到 Mixxx 側欄「播放清單」裡的「**k-means 推薦**」，每次換歌自動更新。這個清單是鎖定的，不會被誤改。用 DDJ-200 的 SHIFT + jog 就能瀏覽、載入，不用碰滑鼠。

### 5. 3D 網頁（展示用）

按 K-MEANS 面板上的「3D」，或用瀏覽器開 <http://127.0.0.1:8000>（連接埠可以在偏好設定 → Add-ons 改）。適合放在第二個螢幕或課堂報告：

- **3D 圓柱**：角度是調性，高度是 BPM（對數刻度），半徑是能量。拖曳旋轉、滾輪縮放、右鍵平移。
- **播放迭代過程**：一步一步看 Lloyd 演算法；「重新冷啟動」會從 k-means++ 重新開始。
- **J 隨迭代下降**、**選 k**（手肘法、輪廓係數）、**空間權重**（能量、BPM 對距離的影響）。
- **讓正在播的調性永遠朝向鏡頭**：相容的調性會出現在正在播的歌左右。

### 6. 進階設定（偏好設定 → Add-ons）

Mixxx 的「偏好設定」（Ctrl+P，或選單 Options → Preferences）左邊最下面多了「**Add-ons**」。改完按「套用」或「確定」立刻生效，不用重開 Mixxx；設定存在 Mixxx 自己的設定檔（`mixxx.cfg` 的 `[KmeansDJ]`），重新安裝插件也不會不見。「恢復預設值」會把這一頁改回預設。

| 區塊 | 設定 | 預設 | 說明 |
|---|---|---|---|
| 後端 | Mixxx 啟動時自動啟動後端 | 開 | 關掉之後要自己用 `start-windows.bat` 或命令列開後端 |
| | 3D 網頁的連接埠 | 8000 | 8000 被別的程式占用時改這裡，後端會自動重開 |
| | 按鈕 | | 重新啟動後端、開啟紀錄檔、開啟分析資料夾、開啟 3D 網頁；旁邊顯示後端目前的狀態 |
| 分群（自動選 k） | 最少幾群、最多幾群 | 3、10 | 自動選 k 的候選範圍 |
| | 每群平均至少幾首 | 20 | 曲庫小的時候，群數上限是「歌數 ÷ 這個數字」 |
| 推薦下一首 | 「群內」列出幾首 | 12 | 推薦樹裡「群內」資料夾的歌數 |
| | 每個「換到某一群」列出幾首 | 6 | 每個橋接資料夾的歌數 |
| | 同步到「k-means 推薦」播放清單 | 開 | 關掉就不會再改那個播放清單 |
| | 播放清單：群內幾首、跨群幾首 | 10、5 | |
| 接歌助手 | 排程時自動開 Sync | 開 | 關掉的話要接的歌保持原本的 BPM，自己推 pitch |
| | 至少提前幾拍才列出接歌組合 | 4 | 太近、來不及準備的組合不列 |
| | 最多列出幾個接歌組合 | 8 | |
| 自動補曲風 | 先查 MusicBrainz | 開 | 關掉就完全不連網路 |
| | 查不到時用聲音模型判斷 | 開 | |
| | 聲音模型的最低分數 | 0.10 | 越高越保守：模型不夠確定的歌會留白 |

3D 網頁上的空間權重、顯示方式等展示用的設定還是在網頁上調。

---

## 常見問題

**K-MEANS 面板右上角顯示「後端未連線」**

面板會寫出原因：

- 「還沒安裝插件」：執行 `install-windows.bat`。
- 「啟動中…」：後端剛啟動，要載入 librosa，等幾秒。
- 「啟動失敗」：打開面板上寫的紀錄檔（`%LOCALAPPDATA%\Mixxx\kmeansdj\backend.log`），把內容貼出來找原因。

**分群圖上每首歌的亮度、半徑都一樣**

還沒算能量。到「分析」頁選「k-means：能量」再按分析。

**群的名稱一直是「xx BPM 帶」，沒有曲風**

一群裡要超過一半的歌是同一個曲風，才會用曲風命名。先用「分析」頁的「k-means：曲風」補上空白的曲風；如果整個曲庫都是同一個曲風，程式會在名稱後面加上調性或 BPM 來區分。

**補曲風時顯示「聲音模型無法使用」**

模型沒有下載成功（安裝時沒有網路）。重新執行一次 `install-windows.bat` 會重試；開發模式則執行 `python -m backend.genre --download`。

**接歌助手的小節線差一拍、段落不準**

段落分析用的是 Mixxx 的 beatgrid。先在 Mixxx 裡把那首歌的 beatgrid 修正，再到「分析」頁重新分析段落；beatgrid 改了之後舊的結果會自動失效。

**安裝器說找不到 MSVC 14.44 工具組**

打開 Visual Studio Installer →「修改」→「個別元件」，勾選「MSVC v143 - VS 2022 C++ x64/x86 建置工具」。

**3D 網頁打不開、紀錄檔寫「address already in use」**

8000 連接埠被別的程式占用了。到偏好設定 → Add-ons 把「3D 網頁的連接埠」改成別的數字（例如 8765），按套用。

**安裝器說 Mixxx 還開著**

關掉 Mixxx 再執行。編譯時 mixxx.exe 不能在執行中。

**換了別的 skin，K-MEANS 面板不見了**

面板只加在 LateNight。其他 skin 還是有概覽圖的段落色帶、「分析」頁的下拉選單和「k-means 推薦」播放清單。

---

## 開發

### 開發模式

改 Python 時不用每次重新安裝：

1. 在這個資料夾雙擊 `start-windows.bat`。第一次會建立 `.venv` 並安裝套件。
2. 它會啟動 Mixxx 和這個資料夾裡的後端，並設定 `MIXXX_KMEANSDJ_AUTOSTART=0`，叫 Mixxx 不要開安裝好的那份。改完 Python，關掉那個黑色視窗再雙擊一次就生效。

Mixxx 啟動時如果發現已經有後端在跑（佔用 UDP 9100），也會直接用那個，不會再開第二個。改 C++ 則在 `C:\mixxx` 重新編譯，或直接跑安裝器。

### 不用 Mixxx 試玩、Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m backend.server --demo                    # 隨機產生 160 首示範曲目
python -m backend.server --demo --bridge           # 再開一個終端機：
python tools/fake_mixxx.py --auto-mix 20           #   假的 Mixxx，可以測試接歌流程
python -m backend.server --db 路徑/mixxxdb.sqlite  # 讀真的 Mixxx 曲庫
```

Ubuntu 上一行指令下載 Mixxx、套 patch、編譯：`bash tools/build_mixxx_ubuntu.sh`。安裝器在 Linux 也能用：`python tools/install.py --mixxx ~/mixxx-kmeans --build-dir ~/mixxx-kmeans/build`。

### 測試

```bash
pip install pytest httpx
python -m pytest
```

段落分析的測試用 `tests/synth.py` 合成已知段落的電子音樂，不需要真的音檔。

### 版本管理建議

- 這個資料夾是一個 repo（`.gitignore` 已經排除 `.venv` 和含有你音檔路徑的快取檔）。
- Mixxx 的修改建議放在自己 fork 的 Mixxx 的 `kmeans-dj` 分支。安裝器偵測到你在分支上時，套新 patch 會自動 commit。從分支產生 patch：

  ```bat
  git diff 2.5.6 kmeans-dj > C:\kmeans-dj\mixxx-patch\kmeans-dj-bridge.patch
  ```

### 改程式要注意的地方

- **Mixxx 的 C++ 原始碼必須是純 ASCII**。Windows 是 Big5／cp932 時，MSVC 會讀錯 UTF-8 的中文。中文字串寫成 `QStringLiteral("\u63A8\u85A6")`，並且一個 `QStringLiteral` 裡只放一段字串，不要用相鄰字串拼接。
- **Visual Studio 2026 要用 v143（14.44）工具組**編譯，新版工具組拿掉了 Mixxx 2.5 的 Qt 用到的 `stdext::checked_array_iterator`。
- Mixxx 和後端用本機 UDP 溝通：後端收 9100、Mixxx 收 9101，只綁 127.0.0.1。通訊協定寫在 [`mixxx-patch/README.md`](mixxx-patch/README.md)。
- 所有計算都在後端，Mixxx 只負責畫圖和按鈕。改 Mixxx 的控制項要用 `ControlProxy`，直接呼叫 `ControlObject::set` 不會通知音訊引擎。
- 後端只用唯讀方式打開 Mixxx 的資料庫，不會改到 Mixxx 的資料。
- Windows 上不要用 `os.kill(pid, 0)` 檢查程序在不在，那會直接結束那個程序；用 `backend/server.py` 的 `process_alive()`。

---

## 原理

### 特徵空間

每首歌先放到圓柱座標，再轉成直角座標，k-means 就在這個直角座標空間裡計算距離，所以**畫面上看到的遠近就是演算法用的遠近**。

$$\theta = \frac{2\pi n}{12},\qquad r = r_0 + s_E\,E,\qquad z = s_B\cdot\frac{\log_2 \text{BPM} - \log_2 \text{BPM}_{\min}}{\log_2 \text{BPM}_{\max} - \log_2 \text{BPM}_{\min}}$$

$$\mathbf{x} = (r\cos\theta,\; r\sin\theta,\; z)$$

- $n$ 是 Camelot 編號。調性是環狀的，放在角度上，12 和 1 才會相鄰。
- 同編號的 A/B 是關係大小調，和聲上相容，所以放在同一個角度，不放進距離。
- BPM 用對數，因為從 120 推到 126 和從 160 推到 168 是差不多的幅度。
- $r_0$ 避免低能量的歌全擠在中心軸。代價是能量和調性會耦合：能量越低，不同調之間的距離越短。

### k-means

目標函數：

$$J = \sum_{i=1}^{N} \lVert \mathbf{x}_i - \boldsymbol{\mu}_{c_i} \rVert^2$$

1. **初始化（k-means++）**：第一個中心隨機選，之後依「到最近中心距離²」的比例抽樣，讓起始中心分散。冷啟動會跑 6 次，取 $J$ 最小的。
2. **指派**：$c_i = \arg\min_j \lVert \mathbf{x}_i - \boldsymbol{\mu}_j \rVert^2$
3. **更新**：$\boldsymbol{\mu}_j = \frac{1}{|C_j|}\sum_{i \in C_j} \mathbf{x}_i$
4. 重複 2、3 直到指派不再改變。

### 曲庫有新歌時（熱啟動）

- **熱啟動**：用上一輪的中心當初始值，通常 1～3 次迭代就收斂，原本的歌幾乎不會換群。
- **顏色對齊**：重新分群後，用匈牙利演算法（`scipy.optimize.linear_sum_assignment`）把新中心配對到舊中心，沿用舊顏色。不做的話，冷啟動後群的編號是隨機的，畫面上會有一大半的點變色。
- 有新歌時會順便算對照組：同樣的資料從頭冷啟動，有多少首歌會換群。

注意：熱啟動可能卡在不太好的局部最佳解，特別是大幅調整空間權重之後。這時在網頁上按「重新冷啟動」。

### 選 k

- 手肘法：畫 $J$ 對 $k$，找下降開始變平緩的地方。程式用 Kneedle 的簡化版自動找：把曲線正規化到 $[0, 1]$，取離「頭尾連線」最遠的 $k$。
- 輪廓係數：$s = \frac{b - a}{\max(a, b)}$，$a$ 是到同群其他點的平均距離，$b$ 是到最近其他群的平均距離。越接近 1 代表群分得越開。

### 自動選 k

勾選「自動」（K-MEANS 面板或網頁；安裝版預設開啟）之後：

1. 候選範圍是 $k = 3$ 到 $\min(10,\ \lfloor N / 20 \rfloor)$（3、10、20 這三個數字可以在偏好設定 → Add-ons 改）。上限讓每群平均至少 20 首歌，大約夠在同一群裡接一個小時；群切太細對 DJ 沒有用。
2. 每個 $k$ 都跑一次 k-means，算輪廓係數 $\bar{s}(k)$。
3. 取分數最高的 $\bar{s}_{\max}$；所有 $\bar{s}(k) \ge \bar{s}_{\max} - 0.02$ 的 $k$ 都算一樣好，**取其中最小的**（群越少越好記、越好用）。
4. 有新歌、能量更新或調權重之後會重新評估，但新的 $k$ 要比目前的 $k$ 高出 0.02 以上才會換，避免 $k$ 跳來跳去。
5. 手動改 $k$（K-MEANS 面板的 k、網頁的滑桿或 k 圖），會關掉自動模式。

介面會說明這次為什麼選這個 $k$，並標出手肘點（▲）和自動選的 $k$（★）。

### 群的名稱

每一群的名字都是從群內曲目的統計量用規則組出來的（`backend/naming.py`），所以每個字都說得出依據：

- **能量等級**：群內平均能量 $\bar{E}$ 落在曲庫的下、中、上三分之一，分別叫低、中、高能量。
- **主名**：群內超過一半的歌有同一個風格標籤（Mixxx 曲庫的 genre），就用它，例如「高能量 Drum and bass」；沒有的話用中位數 BPM，例如「中能量 126 BPM 帶」。
- **調性區域**：Camelot 是環狀的，不能直接平均編號，要用圓形平均：
  $$\bar{\theta} = \operatorname{atan2}\Big(\sum_i \sin\theta_i,\ \sum_i \cos\theta_i\Big),\qquad R = \frac{1}{N}\Big|\sum_i e^{i\theta_i}\Big|$$
  $R \ge 0.5$ 代表調性集中，標成「8A 附近」；否則標「調性分散」。
- **大小調**：小調超過 70% 標「小調為主」，大調超過 70% 標「大調為主」，否則「大小調混合」。
- 名字重複時，依序加上調性區域、BPM 來區分，例如「高能量 Dubstep（4A）」和「高能量 Dubstep（2A）」。

## 專案結構

```
install-windows.bat        一鍵安裝插件（呼叫 tools/install.py）
start-windows.bat          開發模式：用這個資料夾的後端啟動 Mixxx
requirements.txt
backend/
  server.py       FastAPI + WebSocket，程式進入點
  engine.py       分群狀態、推薦、自動選 k、曲庫同步
  kmeans.py       手寫 k-means、k-means++、顏色對齊、輪廓係數、手肘法
  space.py        圓柱座標映射
  keys.py         調性轉換（各種寫法 → Camelot、Mixxx key_id）
  naming.py       依群的特徵自動命名
  library.py      讀 Mixxx 資料庫、示範資料
  energy.py       用 librosa 算能量
  structure.py    段落分析：小節線、8 小節段落、段落標籤
  transitions.py  接歌組合的評分
  assist.py       接歌助手：段落快取、背景分析佇列、排程起播
  jobs.py         「分析」頁啟動的能量／段落／曲風分析
  settings.py     偏好設定 → Add-ons 的設定：檢查範圍、套用到各模組
  genre.py        補曲風：MusicBrainz 查詢 + Discogs-EffNet 聲音模型（ONNX）
  mixxx_bridge.py 和 Mixxx 用 UDP 溝通
  mixxx_ui.py     把分群圖、推薦樹、段落、接歌組合推給 Mixxx 介面
  mixxx_watch.py  （實驗性）輪詢 Mixxx 資料庫
frontend/
  index.html, main.js, style.css   3D 網頁
  vendor/three/                    Three.js r170（MIT 授權）
mixxx-patch/
  kmeans-dj-bridge.patch   對 Mixxx 2.5.6 的所有修改
  src/kmeansdj/            patch 新增的 C++ 檔案（方便閱讀）
  skin/                    LateNight 的 K-MEANS 面板
  README.md                Mixxx 編譯教學、通訊協定
tools/
  install.py               安裝器本體
  fake_mixxx.py            假的 Mixxx，不用編譯也能測試
  build_mixxx_ubuntu.sh    Ubuntu 上下載、套 patch、編譯 Mixxx
tests/
  test_core.py
  synth.py                 合成測試用的電子音樂（已知段落）
```

安裝後的位置：

```
C:\mixxx\build\kmeans\
  mixxx.exe
  kmeansdj\               插件：backend、frontend、python（專用的 Python 環境）、models（曲風模型）
%LOCALAPPDATA%\Mixxx\kmeansdj\
  energy_cache.json, structure_cache.json, genre_cache.json   分析結果
  backend.log                               後端的紀錄
```
