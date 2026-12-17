# PLAN17 — `open-in-cmux`: cmux 2 の新 CLI に移行する（分割の作り方を確定）

> Status: Superseded · Depends-on: PLAN6, PLAN10 · Superseded by: PLAN18

## Summary（サマリー）
- **What:** [[PLAN16]] の次版。PLAN16 の要確認への回答（PROMPT17: 1. B / 2. B）を反映した。Phase 0b の分割でフォーカスは移っていなかった（ペインの `focused` は人の入力先を表さない）。分割は **B: 先に `pane <base> split --right` で右にペインを作り、そこに `file.open` してから仮の端末を閉じる**。
- **How:** その他は PLAN16 のまま: cmux 2 専用、`identify` + `session current snapshot` のツリー（`split` / `viewport`、dock 列は除く）で開き先を決め（PLAN6 → PLAN10）、`file.open --target <pane>` で開く。watch の `--surface` は `--pane` に改名（`--surface` は別名）。
- **要確認:** None.
- **Watch out:** B は実機で未確認。実装の前にユーザーが Phase 0c を実行する。B が動かなければ A（基準ペインに開いて `tab.moveToNewSplit`、Phase 0b で確認済み）で実装する。回答 1 によりフォーカスを戻す処理は不要。
- **Next:** ユーザーが Phase 0c の出力（と、貼った端末にカーソルが残ったか）を次の PROMPT に貼る → Claude が実装・テスト・ドキュメント更新 → ユーザーが実機で検証。

Source: `02_prompts/PROMPT17.md`（[[PLAN16]] の要確認への回答。PROMPT17 で PLAN16 を名指ししている）. Date: 2026-12-17

Replaces [[PLAN16]]（PLAN16 ← [[PLAN15]] ← [[PLAN14]] ← [[PLAN13]]）. [[PLAN6]]（右のペインにタブで開く）と [[PLAN10]]
（既存の markdown ペインを使う）の**挙動は変えず**、cmux とのやり取りだけを cmux 2 に合わせる。PLAN6 / PLAN10 は
置き換えない（Implemented のまま）。

## Decisions

PROMPT14 による PLAN13 の要確認への決定（1–4）、PROMPT15 による PLAN14 の要確認への決定（5）、PROMPT17 による
PLAN16 の要確認への決定（6–7）。PROMPT16 は Phase 0b の結果だけ（決定 4 の条件「置けない」には当たらなかった）:

| # | 項目 | 決定 | 出典 |
|---|---|---|---|
| 1 | Phase 0 の実機確認 | A. ユーザーが実行し出力を貼った（下の「実機確認の結果」） | PROMPT14 |
| 2 | cmux 1 との互換 | A. cmux 2 専用。`tree` / `markdown open` / `open --pane` の経路は削除 | PROMPT14 |
| 3 | watch の `--surface` | A. `--pane <selector>` に改名し、`--surface` は同義の別名として残す | PROMPT14 |
| 4 | ファイルタブを任意のペインに置けない場合 | C. 改めて PLAN を立てる（Phase 0b で、置けることが分かった） | PROMPT14 |
| 5 | 画面端に固定された dock 列を「右のペイン」に数えるか | A. `dock` のある列は数えない。右の判定からも、markdown ペイン探しからも外す | PROMPT15 |
| 6 | Phase 0b の分割でフォーカスは新しいペインへ移ったか | B. 移らなかった。ペインの `focused: true` は人の入力先ではない。フォーカスを戻す処理は入れない | PROMPT17 |
| 7 | 分割の作り方 | B. 先に `pane <base> split --right` で右にペインを作り、そこに開いてから仮の端末を閉じる（Phase 0c で確かめ、動かなければ A） | PROMPT17 |

## 原因（PLAN13 から）

PROMPT13 のログ:

```
open_in_cmux.py: layout not available (cmux exited 2: {"code":"usage.invalid",…,"message":"unknown resource scope \"tree\". Did you mean `cmux identify`?",…}); opening a new split
open_in_cmux.py: cmux exited 2: cmux: unknown resource scope "markdown".
open: 03_plans/PLAN6.md (failed)
```

インストール済みは `cmux 2.0.0 (edc33293…)`。cmux 2 は CLI が作り直されており、スクリプトの 3 つの呼び出しはどれも使えない:

| スクリプトの呼び出し（`open_in_cmux.py`） | cmux 2 |
|---|---|
| `cmux tree --json --workspace <ws>`（`read_layout`） | `tree` スコープが無い（`usage.invalid`） |
| `cmux markdown open <path> --workspace <ws> [--surface <s>] --focus false`（`split_command`） | `markdown` スコープが無い |
| `cmux open <path> --workspace <ws> --pane <p> --no-focus`（`plan_open`） | `--pane` が無い。`--workspace` は「http(s) の URL にしか使えない」（実機で確認） |

ID の体系も変わった。cmux の端末には `CMUX_WORKSPACE_ID` / `CMUX_SURFACE_ID`（UUID）が残るが、cmux 2 のセレクタは
`ws_…` / `screen_…` / `pane_…` / `tab_…` / `term_…`。旧 `surface:<n>` は無い。スクリプトのエラー処理自体は設計どおり
（watch はログを出して続行、hook/CLI は exit 0）で、直すのは cmux とのインターフェースだけ。

## 実機確認の結果（PROMPT14 の Phase 0 出力から）

監視を右の列で起動した状態（左: Claude の端末ペイン / 右: 監視の端末と markdown タブ（PLAN13.md）のあるペイン）での出力。

**`cmux --json identify`** — 呼び出し元は `caller` にある:

```json
"caller": {"pane": "pane_9a9d…", "screen": "screen_1800…", "tab": "tab_bd73…",
           "terminal_id": "term_97ff…", "workspace": "ws_ab67…", "column": 1, "is_caller": true, …}
```

**`cmux --json session current snapshot`** — 140 KB。使うのは次の部分:

- `screens[]`: `id`, `workspace_id`, `layout.root`（レイアウトのツリー）
- `panes[]`: `id`, `screen_id`, `name`, `focused`
- `tabs[]`: `id`, `pane_id`, `name`, `content_kind`（`terminal` / `conversation`）, `content_id`, `extra`
- `terminals[]`: `id`, `tab_id`

レイアウトのノードは 3 種類（このワークスペースの例を短縮）:

```json
{"kind": "split", "direction": "horizontal", "ratio": 0.48, "split_id": "split_…",
 "first":  {"kind": "leaf", "pane_id": "pane_c4b7…", "tab_ids": […], "active_tab_id": "…"},
 "second": {"kind": "leaf", "pane_id": "pane_9a9d…", "tab_ids": […], "active_tab_id": "…"}}

{"kind": "viewport", "base_width": 0.5,
 "columns": [{"column_id": "…", "width": 0.5, "root": {"kind": "leaf", …},
              "dock": {"edge": "left", "mode": "docked", "pinned": true, "role": "agent_chat", …}}]}
```

`horizontal` は左右の分割で `first` が左（Claude の端末 = `first`、監視 = `second`、identify の `column: 1` と一致）。
`viewport` は左右に並ぶ列で、`columns` は左から順。上下の分割は今回の出力に無かった（`direction` は `horizontal` 以外を
上下とみなす）。

markdown タブ:

```json
{"id": "tab_5390…", "pane_id": "pane_9a9d…", "content_kind": "conversation", "content_id": "browser_05f8…",
 "extra": {"conversation": {"page": "markdown", "route": "/…/03_plans/PLAN13.md"}, …}}
```

他の `conversation` タブは `page` が `files-pane` / `home-dock`。

**`cmux --json pane caller neighbor right`** → `{"pane":null}`（監視が右端なので正しい）。

**`cmux action describe "file open" --json`** — `id: "file.open"`, **`targets: ["pane"]`**, `focuses: false`,
`waits_for_result: true`。引数 `path`（絶対パス）, `where`（`tab` 既定 / `editor`）, `asText`, `machine`。
説明: 「`--where tab` はそのペインの file pages に表示する」。→ **ペインを指定して markdown を開ける。**

**`cmux action describe "tab move-to-new-split" --json`** — `id: "tab.moveToNewSplit"`, `targets: ["tab"]`,
`focuses: false`, 引数 `direction`（`right` / `down` / `left` / `up`）。

アプリ操作は `cmux action run <id> [--target ID] [--<argument> VALUE]... [--wait]` で対象を渡す（`cmux action --help`）。

**正しく実行されなかったもの:**

- `cmux --json open "$PWD/03_plans/PLAN6.md" --no-focus  # …` → zsh は対話時に `#` をコメントにしない
  （`interactivecomments` が既定で無効）ため `#` がファイル名として渡り、`…/# is not a file cmux can open`。
- `tab list --pane <…>` / `tab <…> move …` → `<…>` がリダイレクトと解釈されて zsh の構文エラー。
- `open … --workspace "$CMUX_WORKSPACE_ID"` → `--workspace applies only to http and https URLs`（これは有効な結果）。

`cmux open` は使わない方針にした（`file.open` がペインを対象に取れるため）ので、前の 2 つは Phase 0b で `file.open` と
`tab.moveToNewSplit` を直接確かめた（次節）。

## Phase 0b の結果（PROMPT16 の出力から）

基準ペイン `P` = `pane_c4b7…`（端末タブ 3 つ、選択中は 3 つ目）で実行。

| 確認項目 | 結果 |
|---|---|
| (a) `file.open --target <pane>` が指定ペインにタブで開くか | **開く。** `P` の末尾（index 3）に markdown タブ（PLAN6.md）が足され、`P` の中で選択中（`focused: true`）になった。それまで選択中だった端末タブは `focused: false` に |
| (b) `file.open` の結果に新タブの id があるか | **無い。** `{"action":"file.open","created":[],"ran":true,"waited":true,"resolved":{"kind":"pane","id":"pane_c4b7…"},…}` |
| (c) `tab list` の JSON の形 | snapshot の `tabs[]` と同じオブジェクトの**配列**（`id`, `pane_id`, `index`, `content_kind`, `extra.conversation.page/route`, `focused`, …） |
| (d) `tab.moveToNewSplit --direction right` で右に新しいペインができるか | **できる。** 結果は `{"ran":true,"created":[],…}`。直後の `pane caller neighbor right` が新ペイン `pane_5797…` を返し、その **`focused` が `true`** |
| (e) 同じペインに 2 つ目の markdown を開くと | **タブが増える**（PLAN6.md が index 0、PLAN10.md が index 1 で選択中）。置き換わらない |

読み取れること:

- 成功の判定は exit 0（と `ran: true`）。
- 新タブの id は「開く前後の `tab list --pane` の差分」で求める。差分が無ければ（同じファイルが既に開いていた等）、
  `extra.conversation.route` が開いたパスと一致する markdown タブ。
- **基準ペインに開いてから移す方法（A）では、移すまでの間、基準ペイン（監視の端末）の表示が markdown タブに切り替わる。**
  移した後に基準ペインでどのタブが選択されるかは未確認。
- **(d) の新ペインが `focused: true`** だったが、ユーザーによると人のフォーカス（カーソル）は移らなかった（決定 6）。
  ペインの `focused` は人の入力先を表さないので、開き先の判定にもフォーカスの確認にも使わない。

## 設計

### 方針

- cmux 2 専用（決定 2）。cmux 呼び出しは `open_in_cmux.py` 内の小さな関数（`identify()` / `snapshot()` /
  `list_tabs()` / `open_in_pane()` / `open_in_new_split()`）にまとめる。
- 位置の基準は `identify` の `caller.pane`（環境変数の UUID は使わない）。`--workspace` は渡さない。
- 開き先の判定 `choose_target`（PLAN6 → PLAN10 の順）は変えず、入力を cmux 2 の snapshot から作る。
- 標準ライブラリのみ・Python 3.9+・hook/CLI は常に exit 0 / stdout 無出力、は変えない。

### レイアウトの読み方

- `children(node)`: `split` → `[first, second]`、`viewport` → `dock` の無い列の `root`（`[c["root"] for c in columns
  if not c.get("dock")]`、決定 5）、`leaf` → なし。dock 列の中のペインはレイアウトに無いものとして扱うので、
  右の判定にも、markdown ペイン探し（`leaf_panes(layout)` で回る）にも出てこない。基準ペイン自体が dock 列の中に
  あるときは「レイアウトに無い」（`LayoutError`）となり、下の 6 のフォールバックで開く。
- `is_side_by_side(node)`: `split` で `direction == "horizontal"`、または `viewport`。
- `leaf_panes(node)`: `leaf` の `pane_id` を左（first / 先の列）から順に。
- `right_subtree(node, pane)`: 今の実装と同じ考え方（`pane` を含む子の、左右並びでの次の兄弟。`viewport` では
  それ以降の列すべてを一つの「右側」として扱う）。
- markdown ペイン: `tabs[]` のうち `content_kind == "conversation"` かつ `extra.conversation.page == "markdown"` の
  `pane_id` の集合。
- 対象の screen: 基準ペインの `panes[].screen_id` → `screens[].layout.root`。

### 開く手順

1. **基準ペイン:**
   - 既定: `cmux --json identify` の `caller.pane`。watch では起動時に 1 度だけ取ってキャッシュ（監視の端末は動かない）。
   - `--pane <selector>`（watch のみ、決定 3）: snapshot の中で解決する。`pane_…` はそのまま、`tab_…` → `tabs[].pane_id`、
     `term_…` → `terminals[].tab_id` → `pane_id`、それ以外は `panes[].name` / `tabs[].name` の完全一致。
     見つからなければ watch 起動時に理由を出して exit 1（旧書式 `surface:<n>` もここで弾かれる）。
2. **レイアウト:** `cmux --json session current snapshot`。
3. **開き先:** `choose_target(layout, markdown_panes, base)`:
   右側にペインがあれば、その中で markdown タブのあるもの → 無ければ右側の左上。右に無ければ基準ペイン以外で
   markdown タブのあるペイン（左上に近い順）。どれも無ければ分割。
4. **開く（開き先あり）:** `cmux --json action run file.open --target <pane> --path <abs> --where tab --wait`。
   そのペインの末尾に markdown タブが足され、そのペインで選択中になる（Phase 0b (a)(e)）。
5. **開く（分割、決定 7 の B）:**
   `cmux --json pane <base> split --right`（ヘルプ: 「split は `--focus` が無ければフォーカスを動かさない」、
   新ペインの `value.pane_id` と `value.terminal_id` を返す。フィールド名は Phase 0c で確定）→
   `file.open --target <新ペイン>` → `cmux --json terminal <仮の端末> close` で、split が作った仮の端末を閉じる。
   基準ペインには触れない。
   - `file.open` が失敗したら、仮の端末は閉じずに残す（空のペインが消えて何も起きなかったように見えるより、
     失敗が目に見える方がよい）。警告は 1 行。
   - 仮の端末を閉じるのに失敗しても、markdown は開けているので成功（`how` は `new split`）とし、警告を 1 行出す。
   - **Phase 0c で B が動かないと分かった場合の代わり（A、Phase 0b で確認済み）:** 開く前に
     `cmux --json tab list --pane <base>` → `file.open --target <base>` → もう一度 `tab list` → 増えたタブ（増えて
     いなければ `extra.conversation.route` が path と一致する markdown タブ）→
     `cmux --json action run tab.moveToNewSplit --target <tab> --direction right --wait`。決定 6 によりフォーカスを
     戻す処理は入れない。A と B は両方は実装せず、Phase 0c の結果でどちらか一方にする。
6. **レイアウトが読めないとき:** `cmux --json action run file.open --path <abs> --where tab --wait`（対象なし = アプリが
   決める場所）。警告は `layout not available (…); opening where cmux puts it`。

成功の判定は各呼び出しの exit 0。cmux の呼び出しは 1 ファイルあたり、開き先ありで最大 3 回（identify, snapshot,
file.open）、分割で最大 5 回（B: + pane split, terminal close。代わりの A なら最大 6 回: + tab list ×2,
moveToNewSplit）。watch では identify を起動時の 1 回にまとめる。各 5 秒のタイムアウトは維持。

### その他

- **cmux 内の判定:** `CMUX_WORKSPACE_ID` または `CMUX_TUI_TERMINAL_ID` があれば cmux 内とみなす。
- **エラー表示:** cmux 2 は stderr に JSON（`{"code":…,"message":…}`）または `cmux: …` の 1 行を出す。JSON なら
  `message` だけを警告に使う。
- **戻り値の `how`:** `tab in <pane>` / `new split` / `where cmux puts it`（watch のログ `open: … (<how>)` に出る）。

### テスト（`test_open_in_cmux.py`）

- 偽 `cmux` を cmux 2 の呼び出し（`--json identify` / `--json session current snapshot` / `--json action run file.open …` /
  分割用の呼び出し（B: `--json pane … split --right` と `--json terminal … close`。代わりの A なら
  `--json tab list --pane …` と `--json action run tab.moveToNewSplit …`））で振り分ける形に書き直す。返す JSON は Phase 0b の
  形（`file.open` の結果は `created: []`、`tab list` は配列）に合わせる。
- フィクスチャは上の形を縮めた合成 JSON（実機の id・パスは使わない）: 左右 2 ペイン、3 列、上下分割入り、
  `viewport`（dock 列あり／なし）、markdown タブあり／なし。
- 既存ケースを新しい呼び出しで保つ: 右にペインあり（markdown あり／なし）/ 右に無く他に markdown ペイン / 分割 /
  レイアウト失敗 / cmux 失敗でも exit 0 / cmux 外では何もしない / `CMUX_BUNDLED_CLI_PATH` へのフォールバック / watch。
- 追加: stderr が JSON のときの警告文、`CMUX_TUI_TERMINAL_ID` だけある場合、`--pane` の各セレクタと `--surface` 別名、
  解決できない `--pane` で watch が exit 1、分割（B: 新ペインに開いて仮の端末を閉じる順序、`file.open` が失敗したら
  閉じないこと、閉じるのに失敗しても開けていれば `new split` で exit 0。代わりの A なら新タブ id の 2 通りの求め方）、
  dock 列（右端のチャット dock、markdown タブのある dock）が開き先に選ばれないこと、基準ペインが dock 列の中なら
  フォールバックになること。

### ドキュメント

`SKILL.md`・`README.md`・`CLAUDE.md`（「where it opens」の説明、`cmux tree` / `surface:<n>` / `--surface` の記述）と
スクリプト冒頭の docstring を cmux 2 の用語（pane / tab / セレクタ）と `--pane` に合わせる。

## 実装の手順

1. **Phase 0b:** 済み（PROMPT16、上の「Phase 0b の結果」）。
2. **Phase 0c（ユーザー、実装の前に必須）:** cmux のターミナルでプロジェクトのルートから、下のブロックを
   そのまま貼る（コメントも `<…>` も含まない）。右に新しいペインができるので、確認後に閉じてよい。

   ```sh
   P=$(cmux --json identify | python3 -c 'import json,sys; print(json.load(sys.stdin)["caller"]["pane"])'); echo "base pane: $P"
   S=$(cmux --json pane "$P" split --right); echo "$S"
   N=$(printf '%s' "$S" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("value",d)["pane_id"])'); echo "new pane: $N"
   K=$(printf '%s' "$S" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("value",d)["terminal_id"])'); echo "temp terminal: $K"
   cmux --json action run file.open --target "$N" --path "$PWD/03_plans/PLAN6.md" --where tab --wait
   cmux --json terminal "$K" close
   cmux --json tab list --pane "$N"
   cmux --json pane "$P" show
   cmux --json pane "$N" show
   ```

   確かめること: (f) `split` の JSON に `pane_id` / `terminal_id` があるか (g) 仮の端末を閉じても新ペインが
   markdown タブ 1 つで残るか (h) **貼り終えた後、カーソル（フォーカス）が貼った端末に残っているか**（目で見て、
   PROMPT に一言書く）。途中でエラーになったら、その出力をそのまま貼ればよい。
   (f) か (g) がうまく行かなければ、分割は代わりの A で実装する（決定 7）。
3. **実装（Claude）:** 上の設計。分割は Phase 0c の結果で B か A のどちらか。
4. **テスト（Claude）:** `python3 .claude/skills/open-in-cmux/test_open_in_cmux.py` が通ること。
5. **ドキュメント（Claude）:** 上の一覧。
6. **検証（ユーザー、実機）:** 下の V 項目。

## 検証

PLAN6 / PLAN10 の V 項目を cmux 2 でやり直す:

- V1 右にペインあり（markdown タブあり）→ そのペインにタブで開く。
- V2 右にペインあり（markdown タブなし、複数）→ 右側の左上のペインにタブで開く。
- V3 右に無く、他に markdown タブのあるペイン → そこにタブで開く。
- V4 どれも無い → 右に新しい分割として開き、続く 2 つ目は同じペインにタブで開く。
- V5 どの場合もフォーカスは端末に残る（特に V4 の分割）。B なら仮の端末が残っていないこと、A なら基準ペインで
  元の端末タブが選択された状態に戻ることも見る。
- V6 cmux 外で hook/CLI → 何もせず exit 0。cmux が失敗 → stderr に 1 行、exit 0（watch はログを出して続行）。
- V7 `--watch --pane <pane_…|tab_…|term_…|名前>` / `--surface` 別名 / 解決できないセレクタで exit 1。
- V8 右端にエージェントチャットの dock 列があっても、そこには開かない（V1–V4 のどれかの場所に開く）。

## Items Requiring Confirmation（要確認）

None.
