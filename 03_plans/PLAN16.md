# PLAN16 — `open-in-cmux`: cmux 2 の新 CLI に移行する（Phase 0b の結果を反映）

> Status: Superseded · Depends-on: PLAN6, PLAN10 · Superseded by: PLAN17

## Summary（サマリー）
- **What:** [[PLAN15]] の次版。PROMPT16 の Phase 0b の実機出力を反映した。`file.open --target <pane>` は指定ペインの末尾に markdown タブを足して選択し、2 つ目も置き換えずタブが増える。`tab.moveToNewSplit --direction right` で右に新しいペインができる。→ 決定 4 の「置けない場合」には当たらず、この方針で実装できる。
- **How:** 変わった点は 3 つ。(1) `file.open` の結果に新タブの id は無い（`created: []`）ので、開く前後の `tab list` の差分で求める (2) `tab list` は snapshot の `tabs[]` と同じ形の配列 (3) **分割したとき、新しいペインが `focused: true` になった** — フォーカスが端末から移った可能性がある。分割の作り方はこれに関わるので要確認にした。その他（cmux 2 専用、snapshot のツリー、dock 列を除く、`--pane`）は PLAN15 のまま。
- **要確認:** 2 件 — (1) Phase 0b の分割でフォーカスが実際に新しいペインへ移ったか (2) 分割の作り方: A. 基準ペインに開いて `tab.moveToNewSplit` / B. 先に `pane split --right` で空のペインを作ってそこに開き、仮の端末を閉じる。
- **Next:** ユーザーが要確認に答え、B を選ぶなら Phase 0c の出力も貼る → Claude が実装・テスト・ドキュメント更新 → ユーザーが実機で検証。

Source: `02_prompts/PROMPT16.md`（Phase 0b の出力。「PLAN15 を PLAN16 として更新」と指示）. Date: 2026-12-17

Replaces [[PLAN15]]（PLAN15 ← [[PLAN14]] ← [[PLAN13]]）. [[PLAN6]]（右のペインにタブで開く）と [[PLAN10]]
（既存の markdown ペインを使う）の**挙動は変えず**、cmux とのやり取りだけを cmux 2 に合わせる。PLAN6 / PLAN10 は
置き換えない（Implemented のまま）。

## Decisions

PROMPT14 による PLAN13 の要確認への決定（1–4）と、PROMPT15 による PLAN14 の要確認への決定（5）。PROMPT16 は
Phase 0b の結果だけで、新しい決定は無い（決定 4 の条件「置けない」には当たらないと分かった）:

| # | 項目 | 決定 | 出典 |
|---|---|---|---|
| 1 | Phase 0 の実機確認 | A. ユーザーが実行し出力を貼った（下の「実機確認の結果」） | PROMPT14 |
| 2 | cmux 1 との互換 | A. cmux 2 専用。`tree` / `markdown open` / `open --pane` の経路は削除 | PROMPT14 |
| 3 | watch の `--surface` | A. `--pane <selector>` に改名し、`--surface` は同義の別名として残す | PROMPT14 |
| 4 | ファイルタブを任意のペインに置けない場合 | C. 改めて PLAN を立てる（Phase 0b でそう分かったら実装を止め、新 PLAN にする） | PROMPT14 |
| 5 | 画面端に固定された dock 列を「右のペイン」に数えるか | A. `dock` のある列は数えない。右の判定からも、markdown ペイン探しからも外す | PROMPT15 |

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
- **(d) の新ペインが `focused: true`。** snapshot では呼び出し元の（人が見ている）ペインが `focused: true` だったので、
  分割でフォーカスが新ペインへ移った可能性が高い（`describe` の `focuses: false` とは食い違う）。ブロックを貼って
  実行していたため、後続のコマンドは影響を受けずに流れた。→ 要確認 1。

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
5. **開く（分割）:** 作り方は要確認 2。候補:
   - **A. 基準ペインに開いてから移す（Phase 0b で動作確認済み）:**
     開く前に `cmux --json tab list --pane <base>` → `file.open --target <base>` → もう一度 `tab list` → 増えたタブ
     （増えていなければ `extra.conversation.route` が path と一致する markdown タブ）→
     `cmux --json action run tab.moveToNewSplit --target <tab> --direction right --wait`。
     移すまでの間、基準ペインの表示が markdown タブに切り替わる。要確認 1 でフォーカスが移ると分かった場合は、
     分割前の snapshot で `focused: true` だったペインを控え、分割後に `cmux pane <そのペイン> focus` で戻す。
   - **B. 先に空のペインを作る（未確認、Phase 0c で確かめる）:**
     `cmux --json pane <base> split --right`（ヘルプ: 「split は `--focus` が無ければフォーカスを動かさない」、
     新ペインの `value.pane_id` と `value.terminal_id` を返す）→ `file.open --target <新ペイン>` →
     `cmux --json terminal <仮の端末> close` で、split が作った仮の端末を閉じる。基準ペインには触れない。
6. **レイアウトが読めないとき:** `cmux --json action run file.open --path <abs> --where tab --wait`（対象なし = アプリが
   決める場所）。警告は `layout not available (…); opening where cmux puts it`。

成功の判定は各呼び出しの exit 0。cmux の呼び出しは 1 ファイルあたり、開き先ありで最大 3 回（identify, snapshot,
file.open）、分割で A は最大 7 回（+ tab list ×2, moveToNewSplit, pane focus）、B は最大 5 回（+ pane split,
terminal close）。watch では identify を起動時の 1 回にまとめる。各 5 秒のタイムアウトは維持。

### その他

- **cmux 内の判定:** `CMUX_WORKSPACE_ID` または `CMUX_TUI_TERMINAL_ID` があれば cmux 内とみなす。
- **エラー表示:** cmux 2 は stderr に JSON（`{"code":…,"message":…}`）または `cmux: …` の 1 行を出す。JSON なら
  `message` だけを警告に使う。
- **戻り値の `how`:** `tab in <pane>` / `new split` / `where cmux puts it`（watch のログ `open: … (<how>)` に出る）。

### テスト（`test_open_in_cmux.py`）

- 偽 `cmux` を cmux 2 の呼び出し（`--json identify` / `--json session current snapshot` / `--json action run file.open …` /
  分割用の呼び出し（A: `--json tab list --pane …` と `--json action run tab.moveToNewSplit …` と `pane … focus`、
  B: `--json pane … split --right` と `--json terminal … close`））で振り分ける形に書き直す。返す JSON は Phase 0b の
  形（`file.open` の結果は `created: []`、`tab list` は配列）に合わせる。
- フィクスチャは上の形を縮めた合成 JSON（実機の id・パスは使わない）: 左右 2 ペイン、3 列、上下分割入り、
  `viewport`（dock 列あり／なし）、markdown タブあり／なし。
- 既存ケースを新しい呼び出しで保つ: 右にペインあり（markdown あり／なし）/ 右に無く他に markdown ペイン / 分割 /
  レイアウト失敗 / cmux 失敗でも exit 0 / cmux 外では何もしない / `CMUX_BUNDLED_CLI_PATH` へのフォールバック / watch。
- 追加: stderr が JSON のときの警告文、`CMUX_TUI_TERMINAL_ID` だけある場合、`--pane` の各セレクタと `--surface` 別名、
  解決できない `--pane` で watch が exit 1、分割（A なら新タブ id の 2 通りの求め方とフォーカスの戻し、
  B なら仮の端末を閉じること、閉じるのに失敗しても exit 0）、
  dock 列（右端のチャット dock、markdown タブのある dock）が開き先に選ばれないこと、基準ペインが dock 列の中なら
  フォールバックになること。

### ドキュメント

`SKILL.md`・`README.md`・`CLAUDE.md`（「where it opens」の説明、`cmux tree` / `surface:<n>` / `--surface` の記述）と
スクリプト冒頭の docstring を cmux 2 の用語（pane / tab / セレクタ）と `--pane` に合わせる。

## 実装の手順

1. **Phase 0b:** 済み（PROMPT16、上の「Phase 0b の結果」）。
2. **Phase 0c（ユーザー、要確認 2 で B を選ぶ場合だけ）:** cmux のターミナルでプロジェクトのルートから、下のブロックを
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
   PROMPT に一言書く）。途中でエラーになったら、その出力をそのまま貼ればよい。B がうまく行かなければ A にする。
3. **実装（Claude）:** 上の設計と、要確認への回答。
4. **テスト（Claude）:** `python3 .claude/skills/open-in-cmux/test_open_in_cmux.py` が通ること。
5. **ドキュメント（Claude）:** 上の一覧。
6. **検証（ユーザー、実機）:** 下の V 項目。

## 検証

PLAN6 / PLAN10 の V 項目を cmux 2 でやり直す:

- V1 右にペインあり（markdown タブあり）→ そのペインにタブで開く。
- V2 右にペインあり（markdown タブなし、複数）→ 右側の左上のペインにタブで開く。
- V3 右に無く、他に markdown タブのあるペイン → そこにタブで開く。
- V4 どれも無い → 右に新しい分割として開き、続く 2 つ目は同じペインにタブで開く。
- V5 どの場合もフォーカスは端末に残る（特に V4 の分割。Phase 0b では分割後に新ペインが `focused: true` だった）。
  A の場合は、分割の間も基準ペインで元の端末タブが選択されたままか（移した後に戻るか）も見る。
- V6 cmux 外で hook/CLI → 何もせず exit 0。cmux が失敗 → stderr に 1 行、exit 0（watch はログを出して続行）。
- V7 `--watch --pane <pane_…|tab_…|term_…|名前>` / `--surface` 別名 / 解決できないセレクタで exit 1。
- V8 右端にエージェントチャットの dock 列があっても、そこには開かない（V1–V4 のどれかの場所に開く）。

## Items Requiring Confirmation（要確認）

1. **Phase 0b の分割でフォーカスは新しいペインへ移ったか** — `tab.moveToNewSplit` の直後、`pane caller neighbor right`
   が返した新ペインが `focused: true` だった。出力だけでは、人の入力先が実際に移ったのか（その場合 PLAN6 の
   「フォーカスは端末のまま」が崩れる）が分からない。
   options: A. 移った（カーソルが markdown のペインに行った） / B. 移らなかった / C. 覚えていない（Phase 0c の (h) か、
   実装後の V5 で確かめる）。
2. **分割（右にペインも markdown ペインも無いとき）の作り方** — 上の「開く手順」5。
   options: A. 基準ペインに開いてから `tab.moveToNewSplit` で右へ移す（Phase 0b で動作確認済み。移すまで基準ペインの
   表示が一瞬 markdown に切り替わる。要確認 1 が A ならフォーカスを戻す処理を足す） /
   B. 先に `pane split --right` で右にペインを作り、そこに開いてから仮の端末を閉じる（基準ペインに触れず、ヘルプでは
   フォーカスも動かさない。未確認なので Phase 0c が要る。仮の端末が一瞬見える）。
   (Recommendation: B。基準ペイン（監視や Claude の端末）の表示を切り替えず、フォーカスの扱いもヘルプで保証されて
   いる。Phase 0c で動かなければ A にする)
