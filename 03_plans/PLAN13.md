# PLAN13 — `open-in-cmux`: cmux 2 の新 CLI に移行する（`cmux tree` / `cmux markdown open` の廃止）

> Status: Superseded · Depends-on: PLAN6, PLAN10 · Superseded by: PLAN14

## Summary（サマリー）
- **What:** cmux 2.0.0 で `cmux tree` と `cmux markdown` スコープが消えたため、`open_in_cmux.py` はレイアウトも読めず、フォールバックの分割も失敗して何も開けない。新 CLI（`identify` / `session snapshot` / `pane … neighbor` / `tab list` / `open` / `tab … move`）に置き換え、PLAN6・PLAN10 の「どこに開くか」の挙動を保つ。
- **How:** まず cmux 2 の JSON の形と `cmux open` の置き場所をユーザーが実機で確かめ（Phase 0、Claude のサンドボックスからはソケットに届かない）、その結果で cmux 呼び出し部分だけを差し替える。開き先の判定ロジック（`choose_target`）と「hook/CLI は常に exit 0・stdout 無出力」は維持。
- **要確認:** 4 件 — (1) Phase 0 の実機確認をユーザーが行うか (2) cmux 1 互換を捨てるか (3) `--surface` を `--pane` に改めるか (4) ファイルタブを任意のペインに置けない場合の扱い。
- **Next:** ユーザーが要確認に回答し、Phase 0 の出力を次の PROMPT に貼る → Claude が実装・テスト・ドキュメント更新。

Source: `02_prompts/PROMPT13.md`. Date: 2026-12-17

[[PLAN6]]（右のペインにタブで開く）と [[PLAN10]]（既存の markdown ペインを使う）の**挙動は変えず**、cmux との
やり取りだけを cmux 2 に合わせる。両 PLAN は置き換えない（Implemented のまま）。

## 原因

PROMPT13 のログ:

```
open_in_cmux.py: layout not available (cmux exited 2: {"code":"usage.invalid",…,"message":"unknown resource scope \"tree\". Did you mean `cmux identify`?",…}); opening a new split
open_in_cmux.py: cmux exited 2: cmux: unknown resource scope "markdown".
open: 03_plans/PLAN6.md (failed)
```

インストール済みは `cmux 2.0.0 (edc33293…)`（`cmux --version` で確認）。cmux 2 は CLI が作り直されており、
スクリプトが使う 3 つのコマンドのうち 2 つが無く、残る 1 つもオプションが変わった:

| スクリプトの呼び出し（`open_in_cmux.py`） | cmux 2 | 結果 |
|---|---|---|
| `cmux tree --json --workspace <ws>`（`read_layout`, 153 行） | `tree` スコープが無い（`usage.invalid`） | `LayoutError` → 「新しい分割」へフォールバック |
| `cmux markdown open <path> --workspace <ws> [--surface <s>] --focus false`（`split_command`, 192 行） | `markdown` スコープが無い | exit 2 → `open: … (failed)` |
| `cmux open <path> --workspace <ws> --pane <p> --no-focus`（`plan_open`, 185 行） | `open` はあるが `--pane` が無い。`--workspace` は `ws_…` 形式 | 今回は未到達だが、レイアウトが読めても失敗する |

ID の体系も変わった。cmux の端末内の環境変数は `CMUX_WORKSPACE_ID` / `CMUX_SURFACE_ID` が UUID のまま残る一方、
cmux 2 のセレクタは `ws_…` / `screen_…` / `pane_…` / `tab_…` / `term_…`（および `caller` / `current` / `focused`）。
新たに `CMUX_TUI_TERMINAL_ID=term_…` が入る。旧 `surface:<n>` 参照（`--surface` の書式）も無くなった。

スクリプト側のエラー処理は設計どおり動いている（watch はログを出して続行、hook/CLI は exit 0）。直すべきは cmux との
インターフェースだけ。

## cmux 2 で分かっていること（オフラインのヘルプ・`cmux docs` から）

| やりたいこと | cmux 2 のコマンド | 確度 |
|---|---|---|
| 自分（呼び出し元）の位置 | `cmux --json identify` → `caller.workspace` / `caller.screen` / `caller.pane` / `caller.tab` / `caller.terminal_id` | ヘルプに明記 |
| レイアウト全体 | `cmux --json session current snapshot` → `workspaces`, `screens`（各 `layout` ツリー）, `panes`, `tabs`, … | ヘルプに明記。`layout` ツリーの形は未確認 |
| 右隣のペイン | `cmux --json pane caller neighbor right` → `pane.id`（無ければ `pane: null`） | ヘルプに明記 |
| ペインのタブ一覧 | `cmux --json tab list --pane <pane>`（`tab.list`） | 種類（markdown/ファイル）を示すフィールド名は未確認 |
| ファイルを開く | `cmux open <path> [--no-focus]`（markdown は既定で描画表示。`--as-text` でソース表示） / `cmux file open --path <p> --where tab\|editor` | 開く場所は「呼び出し元のところ」と読めるが未確認。`--json` で新タブの id が返るか未確認 |
| タブを別ペインへ | `cmux tab <tab> move --workspace <ws> --screen <scr> --pane <pane> --index <n>`（`tab.move`） | ファイル（markdown）タブにも効くか未確認 |
| 右に新しい分割として | アプリ操作 `cmux tab <tab> move-to-new-split` / `move-to-pane-right`、または `cmux pane caller split --right`（ただしこれは端末を作る） | 挙動未確認 |

## 設計

### 方針

- cmux とのやり取りを `open_in_cmux.py` 内の小さな関数群（`identify()` / `snapshot()` / `open_tab()` / `move_tab()`）に
  まとめる。開き先の判定 `choose_target`（PLAN6 → PLAN10 の順）は**そのまま**使い、入力となるレイアウトを
  cmux 2 の snapshot から組み立てる（フィールド名の対応は Phase 0 の結果で決める）。
- 位置の基準は環境変数の UUID ではなく `caller`（cmux 2 が呼び出し元の端末から解決する）。`--workspace` は渡さない。
- 標準ライブラリのみ・Python 3.9+・hook/CLI は常に exit 0 / stdout 無出力、は変えない。

### 開く手順（予定）

1. **基準ペイン:** `cmux --json identify` の `caller.pane`（`--pane` 指定時はそのセレクタを `cmux --json pane <sel> show` で解決）。
2. **レイアウト:** `cmux --json session current snapshot` から基準ペインのある screen の `layout` と、各ペインのタブ種類を得る。
3. **開き先:** `choose_target(layout, panes, base)`（右側のペインのうち markdown タブのあるもの → 右側の左上 →
   右に無ければ他の markdown ペイン → 無ければ分割）。
4. **開く:** `cmux --json open <path> --no-focus` で開き、返った tab id を
   - 開き先ペインがあれば `cmux tab <tab> move … --pane <target>` で移す、
   - 無ければ右に新しい分割へ移す（`move-to-new-split` 等、Phase 0 で決めた方法）。
   `cmux open` 自体がペイン指定を受け付けると Phase 0 で分かれば、移動は省く。
5. **フォールバック:** レイアウトが読めなければ `cmux open <path> --no-focus` だけ行い、cmux の既定の場所に開く
   （旧 `markdown open` による分割の代わり）。警告文 `layout not available (…); opening where cmux puts it` に変える。

cmux の呼び出しは 1 ファイルあたり最大 4 回（identify, snapshot, open, move）。各 5 秒のタイムアウトは維持。
watch モードでは identify の結果を起動時に 1 度だけ取ってキャッシュしてよい（基準ペインは変わらない）。

### その他の変更

- **cmux 内の判定:** `CMUX_WORKSPACE_ID` に加え `CMUX_TUI_TERMINAL_ID` があれば cmux 内とみなす（どちらか）。
- **エラー表示:** cmux 2 は stderr に JSON（`{"code":…,"message":…}`）を出すので、JSON なら `message` だけを警告に使う。
- **watch の `--surface`:** 要確認 3 に従う。
- **cmux 1:** 要確認 2 に従う。

### テスト（`test_open_in_cmux.py`）

- 偽 `cmux` を cmux 2 のサブコマンド（`identify` / `session … snapshot` / `open` / `tab … move` / `pane … show`）で振り分ける形に
  書き直す。返す JSON は Phase 0 の実機出力を縮めたものをフィクスチャにする。
- 既存ケース（右にペインあり / markdown ペインあり / 分割 / レイアウト失敗 / cmux 失敗でも exit 0 / cmux 外では何もしない /
  `CMUX_BUNDLED_CLI_PATH` へのフォールバック / watch）を新しい呼び出しで保つ。
- 追加: stderr が JSON のときの警告文、`CMUX_TUI_TERMINAL_ID` だけある場合。

### ドキュメント

`SKILL.md`・`README.md`・`CLAUDE.md`（概要の「where it opens」と `cmux tree` / `surface:<n>` の記述）、スクリプト冒頭の
docstring を cmux 2 の用語（pane / tab / セレクタ）に合わせる。

## Phase 0 — 実機確認（ユーザーが cmux のターミナルで実行）

Claude の Bash サンドボックスからは cmux のソケットに届かない（`identify` が `app.unreachable … Operation not permitted`）。
次をプロジェクトのルートで実行し、出力を次の PROMPT に貼ってほしい（長い snapshot は該当 screen 部分だけでよい）。
事前に、ワークスペースを「左: 端末 / 右: markdown タブのあるペイン」にしておくと 1 回で分かる。

```sh
cmux --version
cmux --json identify
cmux --json session current snapshot
cmux --json pane caller neighbor right
cmux --json tab list --pane <上で得た右ペインの id>
cmux --json open "$PWD/03_plans/PLAN6.md" --no-focus      # どのペインに開いたか、JSON に tab id があるか
cmux --json tab <開いたタブの id> move --pane <右ペインの id>   # 必須オプションが足りなければエラー文をそのまま
cmux action describe "file open" --json
cmux action describe "tab move-to-new-split" --json
cmux --json open "$PWD/03_plans/PLAN6.md" --no-focus --workspace "$CMUX_WORKSPACE_ID"   # UUID が通るか
```

確かめたいこと: (a) snapshot の `layout` ツリーの形（分割方向と子の順） (b) markdown タブを見分けるフィールド
(c) `cmux open` の置き場所と返り値 (d) ファイルタブを別ペイン・新しい分割へ移せるか (e) UUID が `--workspace` に通るか。

## 検証（実装後、ユーザー）

PLAN6 / PLAN10 の V 項目を cmux 2 でやり直す: 右にペインあり → そこにタブ、右に無く他に markdown ペインあり → そこにタブ、
どちらも無い → 右に分割、フォーカスが端末に残る、cmux 外・cmux 失敗でも Claude を止めない。

## Items Requiring Confirmation（要確認）

1. **Phase 0 の実機確認** — cmux 2 の JSON の形とファイルタブの置き方は、サンドボックスの制約で Claude からは確かめられない。
   options: A. ユーザーが上の Phase 0 を実行し、出力を次の PROMPT に貼る / B. 確認せずヘルプの記述だけで実装し、実機で直す。
   (Recommendation: A。フィールド名を推測で書くとテストが偽の形に合ってしまい、実機で再び失敗するため)
2. **cmux 1 との互換** — options: A. cmux 2 専用にし、`tree` / `markdown open` の経路は削除 / B. `cmux --version` で
   判別して両方を残す。(Recommendation: A。この Mac は cmux 2 に更新済みで、両対応はテストとコードが倍になる)
3. **watch の `--surface` オプション** — 旧書式 `surface:<n>` は cmux 2 に無い。
   options: A. `--pane <selector>` に改名し（`pane_…` / `tab_…` / `term_…` / 名前を受け付ける）、`--surface` は同義の別名として残す /
   B. `--surface` の名前のまま cmux 2 のセレクタを受け付ける / C. オプションを廃止し、常に監視の端末のペインを基準にする。
   (Recommendation: A)
4. **ファイルタブを任意のペインに置けなかった場合**（Phase 0 で `tab move` がファイルタブに効かない等と分かったとき） —
   options: A. cmux の既定の置き場所に開くだけにし、PLAN6 / PLAN10 の配置は諦めてその旨を SKILL.md に書く /
   B. アプリ操作（`move-to-pane-right` 等）の組み合わせで近い挙動を作る / C. 改めて PLAN を立てる。
   (Recommendation: 結果次第。B が 1〜2 コマンドで済むなら B、そうでなければ A)
