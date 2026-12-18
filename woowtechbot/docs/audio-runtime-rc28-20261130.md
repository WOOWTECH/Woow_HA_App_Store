# rc.28 音訊能力核對（2026-11-30）

HA rc.28 已具有音訊產生、編碼、解碼工具。本輪另發現並修正候選程式的音訊附件下載缺陷；沒有安裝新音訊依賴，也沒有改正式映像。尚無證據確認「約兩分鐘搞笑健美擺姿配樂」任務實際在此 HA 執行；只讀檢查現有三個 bot 各至多 100 則主對話訊息及其四個 task 的 metadata，未命中該任務，未窮盡歷史或其他服務。需核對該連線的服務 origin、bot／task 與原始錯誤，不能據此斷言任務不在 HA。

手機線回報截圖標題為「兩分鐘搞笑健美配樂」，產物是「肌肉秀大暴走—搞笑人聲版.wav」、14.6 MB、`Download/woowtech agent`。截圖沒有套件名稱、完整錯誤或來源服務身分；另一張 android-qa-ha 截圖屬於不同 QA 對話，不能借用其身分。原始 WAV 尚未交付本線，手機目前有 owner 操作跡象，因此沒有讀取手機檔案或接管裝置。

| 項目 | rc.28 容器實際結果 |
| --- | --- |
| FFmpeg／ffprobe | `/opt/omb-tools/bin/` 已存在；FFmpeg 9.0.2 |
| LAME | 已存在 |
| Python | 工具環境 3.12.16 |
| NumPy／SciPy | 2.5.5／1.18.1，已存在 |
| pydub、librosa、soundfile、pretty_midi、mido | 指定工具 Python 環境未安裝 |
| sox、fluidsynth、timidity、musescore | PATH 未找到 |
| torch、torchaudio、audiocraft、transformers | 指定工具 Python 環境未安裝；未證明存在本機文字生成音樂模型 |

測試使用正式 rc.28 的相同 image ID `sha256:447bffad2b5014ba0adab4dd9d37bcd1536b04efbfb07f45f5b43e086bf61b2d`，獨立 network-none 容器、512 MiB RAM、單 CPU、暫存目錄。NumPy 逐秒合成低音、鼓點、滑音，產生 120 秒雙聲道 PCM，再用 FFmpeg 轉檔及全部重新解碼。測試完成後容器與暫存音訊已移除。

| 格式 | codec | 時長 | 取樣率 | 結果 |
| --- | --- | --- | --- | --- |
| WAV | pcm_s16le | 120.0 秒 | 44100 Hz | 通過 |
| MP3 | mp3／libmp3lame | 120.0 秒 | 44100 Hz | 通過 |
| M4A | aac | 120.0 秒 | 44100 Hz | 通過 |
| OGG | opus／libopus | 120.0065 秒 | 48000 Hz | 通過 |
| FLAC | flac | 120.0 秒 | 44100 Hz | 通過 |

這證明程式合成與轉檔能力，不是自然語言音樂模型、專業編曲品質、手機播放／分享或使用者原始配樂任務完成。缺少某個便利 Python 套件，不等於缺少整體音訊能力；應先確認原始錯誤是 import、執行環境、PATH、編碼器、模型還是輸出交付。

## 中文口白與混音

HA 的設定檔未選 TTS 聲音，未配置 ElevenLabs／Fish／Gemini TTS 金鑰、外部 Chatterbox URL 或 OpenAI／xAI／DeepSeek provider key。程式本身具有相關 TTS 介面，但不能由程式支援推論服務可用。內建 system voice 使用 macOS `/usr/bin/say`，不是 Linux HA 容器的離線中文 TTS。

正式 HA 的唯讀 `POST /api/tts/prepare` 能力檢查回 HTTP 200、`ready:false`；沒有請求外部語音合成、寫入設定或消耗 TTS 服務。

第二輪用同映像生成 120 秒測試伴奏，在 0、20、40、60、80、100 秒安排重拍；每次重拍後一秒加入兩秒的調變音調，僅作側鏈測試訊號。FFmpeg `sidechaincompress`、`amix`、`alimiter`、`loudnorm` 完成閃避、混音、限幅與響度處理，相關參數語意見 [FFmpeg 音訊濾鏡文件](https://ffmpeg.org/ffmpeg-filters.html#sidechaincompress)。

實測側鏈作用時伴奏相對原本音量降低 18.58–18.63 dB；訊號停止後恢復原設定音量。正規化輸出為 −16.38 LUFS，true peak −6.73 dBTP；混音後 MP3、M4A 都保留 120 秒並可重新解碼。這些數值驗證訊號處理，不是人聲清晰度評分，也不是通用最佳混音參數。原始人聲錄音若已含糊、失真或被音樂掩蓋，必須先檢查乾聲／TTS 來源，不能承諾事後混音一定恢復語意。

待可讀素材到位，先分別聽乾聲與伴奏、確認國語字詞與節奏，再以原始素材重跑閃避與響度流程，保留 WAV 母帶及 MP3／M4A 發送檔。最後由 Android／iOS 實機驗證喇叭／耳機播放、下載、分享及分享後重新開啟。單靠 FFmpeg 解碼成功不等於這些步驟完成。

## 附件下載的已確認缺陷與候選修正

rc.28 實際隔離 HTTP 測試：WAV／MP3 的上傳 201、下載 200、Range 206、bytes 相同與未授權拒絕均通過；M4A／OGG／FLAC 上傳同樣 201，但下載與 Range 回 404。原因是寫入端接受格式，讀取端 `mimeForExt` 缺少對應，而不是 FFmpeg 不支援。

候選 patch `0022-audio-download-mimes.patch` 補上 M4A、AAC、OGG、Opus、FLAC 的固定 audio MIME 對照，沿用檔名限制、授權、no-store 與既有 Range 處理。不開放任意副檔名，也沒有更改音訊編碼器或 TTS 設定。這只修復附件交付，不處理原始 WAV 的人聲清晰度。

附件測試 79 項通過；從固定來源重建及 server 型別編譯／bundle 成功。實際 rc.28 容器掛載候選 index 後，WAV、MP3、M4A、OGG、FLAC、AAC、Opus 七種格式均驗證上傳 201、下載 200、位元組相同、Range 206、正確 MIME、no-store、未授權拒絕及刪除成功。原版與候選證據見 [下載比較 JSON](validation/audio-download-20261130.json)。

本分支疊在原生 Bearer 推播 [PR #39](https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on/pull/39) 上，沒有合併或發布。兩項修改共同執行的 101 項測試、完整 server 型別檢查與 bundle、add-on 檢查均通過；八個修改來源檔與從固定上游重新準備的來源完全相同。最終共同編譯的 index 在 rc.28 隔離容器再次通過上述七種格式及 23 項原生 Bearer API 驗證。後者使用假模型及隔離資料，沒有真手機或實際 FCM 送達證據。原生推播契約詳見 [契約文件](native-android-push-contract.md)。

本機 `ffmpeg -L` 回報此二進位為 GPL-3.0-or-later；不能把所有 FFmpeg build 一概當作 LGPL。官方說明確認授權依啟用元件而不同：[FFmpeg license](https://ffmpeg.org/legal.html)。NumPy 套件 metadata 列出 BSD-3-Clause、0BSD、MIT、Zlib、CC0-1.0；主專案授權見 [NumPy license](https://numpy.org/doc/stable/license.html)。SciPy 主專案為 BSD 三條款，見 [SciPy LICENSE](https://github.com/scipy/scipy/blob/main/LICENSE.txt)。這是依賴盤點，未完成整個映像所有轉接依賴與來源材料的分發盤點。

正式音訊 image 差異為零；附件修正候選只替換重建的 server index，沒有新增工具、Python 套件或模型權重。沒有把伺服器二進位搬入手機 App，也沒有把手機 App 套件視為已安裝到後端。手機上架及非上架版本需各自核對實際封裝與授權；文字生成音樂模型需另選模型／服務、驗證資源及模型權重授權，不能由安裝 FFmpeg 推論已具備。

機器證據及可重現程式：[JSON](validation/audio-rc28-isolated-20261130.json)、[合成與轉檔測試](../scripts/fixtures/audio-runtime-acceptance.py)。

可用全新可丟棄容器重跑合成與混音測試：

```sh
docker run --rm -i --network none --memory 512m --memory-swap 512m --cpus 1 \
  --tmpfs /tmp:rw,size=128m --user 0 --entrypoint /opt/omb-tools/bin/python3 \
  ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.28 - \
  < scripts/fixtures/audio-runtime-acceptance.py
```

執行前應比對映像 ID；本案是 private 映像，需既有合法 pull 權限。此測試不讀正式資料、不連外、不輸出或保留使用者音訊。
