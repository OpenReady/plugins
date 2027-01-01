# 網站有新文章

讀網站公開的 RSS 2.0 或 Atom。只讀。

- 貼網頁的網址也可以。網頁在 `<head>` 提供同一個主機的訂閱網址時，直接用它。
- 訂閱網址在另一個主機時，程式印出那個網址，請使用者改貼。
- 轉到另一個主機的網址不跟。程式說出新的主機。
- 有 DOCTYPE 實體宣告的 XML 不讀。
- 只列最近 `OPENREADY_DAYS` 天的文章。沒有日期的訂閱列最前面 10 篇。

規格：https://www.rssboard.org/rss-specification 、https://www.rfc-editor.org/rfc/rfc4287
