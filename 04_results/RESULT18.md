# RESULT18 — PLAN18 の実装: `open-in-cmux` を cmux 2 の CLI に移行

## Summary（サマリー）
- **What:** [[PLAN18]] を実装した。`open_in_cmux.py` は cmux 2 の `identify` / `session current snapshot` / `action run file.open` / `pane … split` / `terminal … close` で開き先を決めて開く。cmux 1 の経路は削除。テストを cmux 2 の形の偽 `cmux` で書き直し、85 件すべて通過。
- **Changes:** `.claude/skills/open-in-cmux/open_in_cmux.py`、`test_open_in_cmux.py`、`SKILL.md`、`README.md`、`CLAUDE.md`。
- **要確認:** None.
- **Watch out:** **起動中の監視は古いコードのまま**（Python は起動時に読み込む）。Ctrl-C で止めて起動し直すこと。`--surface surface:<n>` で起動していた場合は `--pane <id>` に変える（cmux 1 の書式は起動時に exit 1）。
- **Next:** ユーザーが監視を起動し直し、下の V1–V8 を実機で確かめる → 結果を次の PROMPT に書く → 通れば PLAN18 を Implemented にして commit。

Source: チャットでの指示「implement @03_plans/PLAN18.md and write results in RESULT18.md」（PROMPT ファイルなし。番号は PLAN18 / PROMPT18 に合わせた）. Date: 2026-12-17

## Task

[[PLAN18]]（Confirmed）の設計どおりに `open-in-cmux` を cmux 2 に移行し、テストとドキュメントを合わせ、結果をこのファイルに書く。

## Result

### 変更したファイル

| ファイル | 内容 |
|---|---|
| `.claude/skills/open-in-cmux/open_in_cmux.py` | cmux 2 版に書き直し（下記） |
| `.claude/skills/open-in-cmux/test_open_in_cmux.py` | 偽 `cmux` を Python で書き直し、cmux 2 の呼び出しに答える形に。テスト 85 件 |
| `.claude/skills/open-in-cmux/SKILL.md` | cmux 2 専用であること、開く場所（dock 列、分割後に端末を閉じる、フォールバック）、`--pane` |
| `README.md` | 同上（英語） |
| `CLAUDE.md` | 概要の Spec に PLAN18 と cmux 2 の呼び出しを追記 |

`.claude/skills/open-in-cmux/` は全プロジェクト共通の実体（symlink 経由）なので、変更はすでに全プロジェクトに効いている。

### `open_in_cmux.py` の中身（PLAN18 との対応）

- **基準ペイン:** `cmux --json identify` の `caller.pane`。watch では起動時に 1 回だけ聞く（失敗したらファイルごとに聞き直す）。
  watch の `--pane <selector>`（別名 `--surface`）は snapshot の中で解決: `pane_…` → そのまま、`tab_…` → そのタブのペイン、
  `term_…` → その端末のタブのペイン、それ以外はペイン名・タブ名の完全一致（`name:` で名前に限定）。見つからなければ
  起動時に `pane not found: …` で exit 1。
- **レイアウト:** `cmux --json session current snapshot` の `screens[].layout.root`。ノードは `leaf` / `split`
  （`horizontal` = 左右、`first` が左）/ `viewport`（`columns` が左から順）。**`dock` のある列は除く**（決定 5）。
- **markdown ペイン:** `tabs[]` のうち `content_kind == "conversation"` かつ `extra.conversation.page == "markdown"` のペイン。
- **開き先:** `choose_target`（PLAN6 → PLAN10 の順は変えず）。右にペイン → その中の markdown ペイン、無ければ左上。
  右に無ければ基準以外の markdown ペイン（左上から）。どちらも無ければ分割。
- **開く:** `cmux --json action run file.open --target <pane> --path <abs> --where tab --wait`。
- **分割（決定 7 の B）:** `pane <base> split --right` → 新ペイン（`value.pane_id`）に `file.open` →
  仮の端末（`value.terminal_id`）を `terminal <id> close`。`file.open` が失敗したら仮の端末は残す。閉じるのに失敗しても、
  開けていれば成功（`new split`）として警告 1 行。`split` の結果に `pane_id` が無ければ何も開かない。
- **フォールバック:** snapshot / identify が読めない、基準ペインがレイアウトに無い（dock 列の中を含む）、`--pane` が
  解決できない → `file.open` を対象なしで実行（cmux が決める場所）。警告 `layout not available (…); opening where cmux puts it`。
- **cmux 内の判定:** `CMUX_WORKSPACE_ID` または `CMUX_TUI_TERMINAL_ID`。`CMUX_SURFACE_ID` はもう使わない。
- **エラー表示:** stderr が JSON なら `message` だけ（例: `cmux exited 2: file.open unavailable: …`）。
- **変えていないもの:** PLAN/RESULT と PROMPT の番号照合、監視のファイル検出、hook/CLI は常に exit 0・stdout 無出力、
  タイムアウト（各呼び出し 5 秒）。

### テスト

```
$ python3 .claude/skills/open-in-cmux/test_open_in_cmux.py
...
Ran 85 tests in 30.187s

OK
```

主な追加: 右のペイン・既存 markdown ペイン・分割（呼び出し順 `snapshot → identify → split → file.open → close`）、
分割の失敗 5 通り（split 失敗 / `pane_id` 無し / `terminal_id` 無し / `file.open` 失敗で端末を閉じない / close 失敗でも成功）、
`files-pane` は markdown に数えない、`viewport` の列と dock 列（右の dock に開かない・dock の markdown を使わない・
基準が dock の中ならフォールバック）、フォールバック 7 通り、JSON エラーは `message` だけ、`CMUX_TUI_TERMINAL_ID` だけで
cmux 内、`--pane` の各セレクタと `--surface` 別名、解決できない `--pane` / snapshot が取れない場合の exit 1、
監視では identify を 1 回だけ。

途中、テストの `start()` が失敗メッセージ用に監視の stderr を先に読んでいたため全体が止まった（テスト側の不具合）。
失敗時だけ読むように直してから全件を流した。

### 実機での検証（ユーザー）

監視を起動し直してから（プロジェクトのルートで `python3 ~/.claude-personal/skills/open-in-cmux/open_in_cmux.py --watch`）、
新しい PLAN / RESULT を書かせて確かめる。

- V1 右にペインあり（markdown タブあり）→ そのペインにタブで開く。
- V2 右にペインあり（markdown タブなし、複数）→ 右側の左上のペインにタブで開く。
- V3 右に無く、他に markdown タブのあるペイン → そこにタブで開く。
- V4 どれも無い → 右に新しい分割として開き（仮の端末は残らない）、続く 2 つ目は同じペインにタブで開く。
- V5 どの場合もフォーカス（カーソル）は端末に残る（Phase 0c の (h) は未報告なので、ここで確かめる）。
- V6 cmux 外で hook/CLI → 何もせず exit 0。cmux が失敗 → stderr に 1 行、exit 0（監視はログを出して続行）。
- V7 `--watch --pane <pane_…|tab_…|term_…|名前>` / `--surface` 別名 / 解決できないセレクタで exit 1。
- V8 右端にエージェントチャットの dock 列があっても、そこには開かない。

監視のログ（`open: … (tab in pane_…)` / `(new split)` / `(where cmux puts it)` / `(failed)`）と、出ていれば stderr の警告を
貼ってもらえれば、どの経路を通ったか分かる。

### commit について

commit はしていない。作業ツリーには、この実装のほかに前の実行のファイル（`02_prompts/PROMPT17.md`、`PROMPT18.md`、
`03_plans/PLAN17.md`、`PLAN18.md`、`PLAN16.md` の Status 変更）も未 commit で残っている。

## Items Requiring Confirmation（要確認）

None.
