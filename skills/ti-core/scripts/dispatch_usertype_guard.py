#!/usr/bin/env python3
"""dispatch_usertype_guard.py — Salesforceの接続の dispatch で書き込むときに、画面の制約を受けない指定
（userType「builder」、または writeMode「direct」）を付けさせる。

Claude Code の PreToolUse フックとして、配布プラグインの plugin.json から dispatch_usertype_guard.sh を経て呼ばれる。

## なぜ要るか

Headless 360 の `dispatch` は `userType` を受け取る。ツールの説明は「参考情報」としつつ、
`discover` の説明は業務の操作なら `business` を付けるよう促す。ところが `business` を付けると、
書き込みが Salesforce の画面（Lightning）と同じ制約で検査される＝ページレイアウトの必須・参照のみ、
自由入力の選択リスト（ToDoの件名など）の選択肢の制限がかかり、メール記録は作成できない。
指定なしも、接続の経路によって `business` と同じ扱いになる（検証組織で 2026-10-26 に確認。
Claude のコネクタでは通り、同じユーザーが直接 MCP で接続すると拒否された）。
`builder` なら、接続しているユーザーが「アプリケーションのカスタマイズ」の権限を持つとき REST API と
同じ扱いで通る。権限を持たないユーザーでは `builder` は無視されるだけで害は無い。

2026年12月から、`userType` の欄が無く、代わりに `writeMode`（`direct`／`checked`）を受け取る接続がある。
検証組織で 2026-12-15 に確かめた結果は次のとおりで、`writeMode` があるときは `userType` でなく
`writeMode` が効く（システム管理者の接続。Subject だけを指定した ToDo の作成）。

- `writeMode: direct`（`userType: builder` も指定）＝ 201 で作成できる
- `writeMode: checked`（`userType: builder` も指定）＝ 400（画面の必須の検査で拒否）

2026-12-20 に別の検証組織の接続で取り直しても同じだった（`userType: builder` だけ＝201、
`writeMode: direct`＋`userType: builder`＝201、`writeMode: checked`＋`userType: builder`＝400）。
`writeMode: direct` だけ（`userType` なし）の結果は、このフックが止めていたため未確認。

`userType` だけを求めると、この接続では欄が無いため指定できず、すべての書き込みが止まる。

スキルの規律（ti-core の description の (4)）だけでは、読まれずに素通りすることがあるため、
道具の層で止める。

## 何をするか・しないか

- ツール名が `__dispatch` で終わり、method が GET 以外で、url が Salesforce の接続のパス
  （`/services/`・`/headless/` で始まる。絶対URLや先頭の / が無い形もパスの部分で見る）で、
  画面の制約を受けない指定が無いとき、permissionDecision=deny と理由を返す。
  `writeMode` に値があれば `direct` だけを通し（`checked` は `userType: builder` があっても止める）、
  `writeMode` が無ければ `userType: builder` だけを通す（`business`・指定なし・その他の値は止める）。
  POST でも参照の `parameterizedSearch`（日本語の名前で引く経路）は止めない
  モデルは理由に従い、ツールの入力の定義にある欄を指定して同じ呼び出しをやり直す。
  フックはツールの入力の定義を読めないため、理由には両方の欄の指定を書く
- それ以外は何も出さない（権限の確認の流れに触れない。allow は返さない）
- どの入力でも exit 0。読めない入力・想定外の形は黙って通す
- 標準ライブラリだけで動く

自己検証: `python3 dispatch_usertype_guard.py --selftest`
"""
import json
import sys
from urllib.parse import urlsplit

REASON = (
    "[TI] Salesforceの接続の dispatch で書き込むときは、画面の制約を受けない指定を付ける。"
    "ツールの入力の定義に writeMode の欄があれば writeMode に direct、userType の欄があれば userType に builder を指定して、"
    "同じ呼び出しをやり直す。ほかの値（checked・business）や指定なしだと、"
    "画面のページレイアウトの制約（必須・参照のみ・選択リスト値）で検査され、メール記録の作成も拒否される。"
    "direct・builder でも同じエラーなら、接続しているユーザーの権限（アプリケーションのカスタマイズを持たない）による検査なので、"
    "エラーの種類ごとに次の操作を選ぶ。必須と示された項目は値を指定して再送信する。"
    "件名が選択リスト値に無いと拒否されたら、選択リスト値で業務上の要件を満たせるならその値で再送信する。"
    "選択リスト値に無い件名の設定・メール記録の作成・要求から除けない参照のみの項目への書き込みは、"
    "更新用のコネクタ（createSobjectRecord・updateSobjectRecord）が会話のツールにあればそれで、"
    "無ければ ti-local-automation（本人権限のローカル実行）で実行する。どちらも使えなければ、"
    "Salesforce の画面から登録するよう利用者に伝える。詳細はスキルの記事 helpdesk/skill-procedure/ti-core_capability-preflight.md。")


# Headless 360 の dispatch が受け取る相対パスの頭（ツールの説明の例: /services/data/…・/headless/invoke/…）。
# 同じ名前の dispatch を持つ別の MCP の呼び出しを、誤って止めないために限る
SF_PATH_PREFIXES = ("/services/", "/headless/")


def detect(event):
    """止めるべき呼び出しなら True。"""
    tool = event.get("tool_name") or ""
    tin = event.get("tool_input") or {}
    if not isinstance(tin, dict):
        return False
    if not (tool.startswith("mcp__") and tool.endswith("__dispatch")):
        return False
    if str(tin.get("method") or "").upper() in ("", "GET"):
        return False
    # 絶対URL（https://…/services/…）や先頭の / が無い形（services/…）も、パスだけを取り出して見る
    path = urlsplit(str(tin.get("url") or "").strip()).path.rstrip("/").lower()
    if not path.startswith("/"):
        path = "/" + path
    if not path.startswith(SF_PATH_PREFIXES):  # Salesforce の接続でない dispatch は止めない
        return False
    if path.endswith("/parameterizedsearch"):  # POST だが参照（組織のデータを変えない）
        return False
    write_mode = str(tin.get("writeMode") or "").strip().lower()
    if write_mode:  # writeMode があるときは、接続は userType でなく writeMode に従う
        return write_mode != "direct"
    return str(tin.get("userType") or "").strip().lower() != "builder"


def build_output():
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON,
        },
    }


def main():
    try:
        event = json.load(sys.stdin)
        if isinstance(event, dict) and detect(event):
            print(json.dumps(build_output(), ensure_ascii=False))
    except Exception:  # 想定外の入力では何もしない
        pass
    return 0


def selftest():
    url = "/services/data/v66.0/sobjects/Task"
    cases = [
        ("POST・business", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "body": {"Subject": "x"}, "userType": "business"}}, True),
        ("PATCH・business（大文字）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "PATCH", "url": url + "/00T000000000001", "userType": "Business"}}, True),
        ("DELETE・business", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "DELETE", "url": url + "/00T000000000001", "userType": "business"}}, True),
        ("POST・指定なし", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "body": {"Subject": "x"}}}, True),
        ("POST・空文字", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "userType": ""}}, True),
        ("POST・builder", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "userType": "builder"}}, False),
        ("PATCH・Builder（大文字・前後の空白）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "PATCH", "url": url + "/00T000000000001", "userType": " Builder "}}, False),
        ("POST・writeMode direct（userType の欄が無い接続）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "body": {"Subject": "x"}, "writeMode": "direct"}}, False),
        ("DELETE・writeMode Direct（大文字・前後の空白）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "DELETE", "url": url + "/00T000000000001", "writeMode": " Direct "}}, False),
        ("POST・writeMode checked", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "writeMode": "checked"}}, True),
        ("POST・writeMode checked＋userType builder（writeMode が効く）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "writeMode": "checked", "userType": "builder"}}, True),
        ("POST・writeMode 空文字＋userType builder", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "writeMode": "", "userType": "builder"}}, False),
        ("POST・writeMode 空文字", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url, "writeMode": ""}}, True),
        ("GET・business（dispatch）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "GET", "url": url, "userType": "business"}}, False),
        ("GET・指定なし（dispatch）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "GET", "url": url}}, False),
        ("dispatch_readonly・business", {"tool_name": "mcp__x__dispatch_readonly", "tool_input": {
            "method": "GET", "url": url, "userType": "business"}}, False),
        ("POST・指定なし・parameterizedSearch（参照）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": "/services/data/v66.0/parameterizedSearch", "body": {"q": "x"}}}, False),
        ("POST・指定なし・/headless/ のパス", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": "/headless/invoke/platform/named-credential"}}, True),
        ("POST・指定なし・絶対URL", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": "https://example.my.salesforce.com" + url, "body": {"Subject": "x"}}}, True),
        ("POST・指定なし・先頭の / が無いパス", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "method": "POST", "url": url.lstrip("/"), "body": {"Subject": "x"}}}, True),
        ("POST・指定なし・Salesforce でないパス（別の MCP の dispatch）", {"tool_name": "mcp__y__dispatch", "tool_input": {
            "method": "POST", "url": "/api/v1/items", "body": {"name": "x"}}}, False),
        ("POST・指定なし・url なし", {"tool_name": "mcp__y__dispatch", "tool_input": {
            "method": "POST"}}, False),
        ("method なし（dispatch）", {"tool_name": "mcp__x__dispatch", "tool_input": {
            "url": url}}, False),
        ("無関係（Bash）", {"tool_name": "Bash", "tool_input": {"command": "git status"}}, False),
        ("入力の形が違う", {"tool_name": "mcp__x__dispatch", "tool_input": "POST"}, False),
    ]
    ng = 0
    for label, ev, want in cases:
        got = detect(ev)
        mark = "✓" if got == want else "✗"
        ng += got != want
        print(f"{mark} {label}: {'止める' if got else '通す'}")
    return 1 if ng else 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv[1:] else main())
