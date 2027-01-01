# OpenReady 官方插件

OpenReady 是個人助理。它看你的來源（行事曆、信箱等），有事就告訴你。這個 repo 放官方插件。

OpenReady 的網頁直接讀 `index.json`。新插件推上來就會出現，不用改網頁。

| 插件 | 做什麼 |
|---|---|
| `calendar` | 用 ICS 網址讀行事曆（Google、iCloud、Outlook、其他） |
| `feeds` | 網站有新文章時告訴你（RSS、Atom） |

## 收哪些插件

只用服務的官方方法：有文件的 API、IMAP、CalDAV、ICS、RSS、webhook。

不收：

- 讀瀏覽器的 cookie
- 假裝是某個 app
- 爬網頁抓資料
- 繞過任何檢查

## 插件的限制

- 只讀。不送出任何東西。
- 只有 Python 3.10 以上和標準函式庫。
- 只連卡片上寫的主機。
- 沒有 `[guard]`、`workdays`、`SKILL.md`。排程只能 `tell`。
- 不印出密碼和秘密網址，錯誤訊息也一樣。
- 不放公司名稱、內部網址和個人資料。

## 怎麼寫一個

1. 建立 `plugins/<名稱>/`。名稱用小寫英文、數字和 `-`。
2. 寫 `plugin.json`：網頁卡片的內容。每段文字要有 `zh-TW` 和 `en`。照 `plugins/calendar/plugin.json` 寫。
3. 寫 `openready/source.toml` 和程式。格式看 OpenReady 的 `guide/connect.md`。
   - 程式第一行是 `#!/usr/bin/env python3`，而且要能執行。
   - 帳號從 stdin 讀一行 JSON：`{"accounts": [{"entry": "...", "url": "..."}]}`。
   - 讀不到就用非 0 結束，第一行 stderr 寫使用者能做什麼。
4. 寫 `tests/test_*.py`。用假資料，不連網路。檔名在整個 repo 不能重複。
5. 圖示是一條 24×24 的 SVG path。

## 怎麼測

```
python3 -m unittest                 # 所有測試
python3 tools/index.py              # 檢查所有插件，寫 index.json
python3 tools/index.py --check      # 只檢查 index.json 是不是最新
```

## 怎麼發布

1. `python3 tools/index.py --sign <金鑰>`，寫 `index.json` 和 `index.json.sig`。
2. 一起 commit，然後 push。

`index.json` 不要手改。內容有變，`serial` 加 1。OpenReady 不接受比看過的小的 `serial`。

收回插件時，保留資料夾，在 `plugin.json` 加 `"gone": {"zh-TW": "原因", "en": "reason"}`。

## 授權

[Apache-2.0](LICENSE)。
