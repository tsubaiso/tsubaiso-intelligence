# TIエージェントスキル

TIエージェントスキル (tsubaiso-intelligence-skill) is a set of Claude skills for customers of Tsubaiso PSA and Tsubaiso IMA, the project-management and inventory-management products built on Salesforce, and of Tsubaiso ERP, the accounting product. The skills help Claude look up product data, load and update records, configure metadata, produce business documents, and support rollout, proof-of-concept, and operations decisions. The plugin bundles two connectors, Tsubaiso Atlas (semantic definitions and SOQL recipes) and Tsubaiso Knowledge (product documentation), and is used together with Salesforce's own MCP server for your org (Tsubaiso PSA and Tsubaiso IMA). For Tsubaiso ERP, the skills use the MCP server for Tsubaiso ERP. It includes two hooks that run locally and send no data: one shows a notice before Claude creates records in your org, and the other rejects a write call to your Salesforce org that does not set the writeMode "direct" (or the userType "builder" on connections that have no writeMode), so that Claude resends it with that value. The Standard and Enterprise plans of Tsubaiso Intelligence, or a trial, are required.

ツバイソ・インテリジェンス（TI）の**配布スキルパッケージ（プラグイン）**です。RobotERPツバイソ（PSA・IMA・ERP）の業務を、Claude が行うためのスキル群を収録します。

> 用語: 「ツバイソ・インテリジェンス（TI。英語の表記は Tsubaiso Intelligence）」はサービスの名前、「TIエージェントスキル」は本配布物（プラグイン）の名前です。

## 導入と使い方

本パッケージは、次の3つの接続先と組み合わせて使う。スキルはこれらの接続先から情報を取得して業務を支援する。

- ツバイソPSA/IMA の組織（Salesforce の標準 MCP サーバー）
- Tsubaiso Atlas MCP サーバー（意味・ルール・定番レシピ）
- Tsubaiso Knowledge MCP サーバー（製品の仕様・操作手順）

本パッケージは、Tsubaiso Atlas MCP サーバーと Tsubaiso Knowledge MCP サーバーの2つのコネクタ（`tsubaiso-atlas`・`tsubaiso-knowledge`）を同梱する。Claude のプラグインとして追加すると、この2つのコネクタが Claude に表示される。コネクタを接続するときは、Tsubaiso Intelligence にサインインする。組織ごとに接続先の URL が異なるため、ツバイソPSA/IMA の組織へのコネクタは同梱しない。

Atlas と Knowledge から取得できる範囲は、サーバーが利用者本人の資格で判定する。AI クライアント側に、取得範囲を設定する項目は無い。

本パッケージは2つのフックを同梱する。どちらも手元で動き、データを外部へ送らない。1つは書込前の警告フックで、Claude Code と Claude Agent SDK では、Bash と MCP の `dispatch` のすべての呼び出しの前に判定が走り、ツバイソPSA/IMA のレコードを作る呼び出しにだけ案内を出す。呼び出しは止めない（詳細は ti-core のスキルの記事 `ti-core_safety-gate.md`）。もう1つのフックは、MCP の `dispatch` でツバイソPSA/IMA へ書き込む呼び出しのうち、writeMode に `direct`（writeMode の欄が無い接続では userType に `builder`）を付けていないものを止め、付けてやり直すよう Claude に返す（詳細は ti-core のスキルの記事 `ti-core_capability-preflight.md`）。

2つのフックは、Claude を動かす端末の python3 で動く。python3 が無い端末（Windows など）では、フックは何もせずに終わり、Claude の動作は止めないが、上の案内と、writeMode・userType の確認は行われない。macOS で Command Line Tools を入れていない端末では、フックが python3 を起動したときに、Command Line Tools のインストールを求める画面が表示されることがある。その場合は Command Line Tools をインストールする。

Tsubaiso Intelligenceの概要・安全性・使い始めるまでの流れは、[製品ページ](https://tsubaiso.jp/about_tsubaiso/tsubaiso-intelligence.html)（どなたでも閲覧可）に掲載している。

導入の手順と使い方は、ツバイソヘルプデスクの記事に掲載している。手順は AI クライアントや Salesforce の画面の変更に合わせて更新する。そのため README には手順を記載せず、記事を正とする。

**記事は、サインインせずに閲覧できる記事と、ツバイソヘルプデスクへのサインインが必要な記事に分かれる。** 下表の「閲覧の条件」で区別している。

| 記事 | 対象の方 | 閲覧の条件 |
|---|---|---|
| [Tsubaiso Intelligenceセットアップ手順（システム管理者向け・標準版）](https://support.tsubaiso.jp/hc/ja/articles/62236593830681) | 組織のシステム管理者（スキルの導入・組織への配布・ツバイソPSA/IMA の組織への接続の設定） | サインインが必要 |
| [Tsubaiso Intelligence利用ガイド（全利用者共通）](https://support.tsubaiso.jp/hc/ja/articles/62236549859609) | すべての利用者（利用開始時の設定・接続の確認・更新の取得方法） | どなたでも閲覧可 |
| [Tsubaiso Intelligence利用ガイド（導入担当者編）](https://support.tsubaiso.jp/hc/ja/articles/62236566701849) | 導入を進める担当者（導入の各工程で使うスキル・Salesforce CLI からの接続） | どなたでも閲覧可 |

AI クライアント別の手順（Claude・Cursor・ChatGPT・Microsoft Copilot Studio）は、セットアップ手順（システム管理者向け・標準版）の索引から開く。索引とこれらの手順は、いずれもサインインが必要である。

記事の一覧は、ツバイソヘルプデスクの「[セットアップ](https://support.tsubaiso.jp/hc/ja/sections/62236449063705)」「[利用ガイド](https://support.tsubaiso.jp/hc/ja/sections/62236458023321)」の各セクションにある。サインインしていない場合は、サインインせずに閲覧できる記事だけが一覧に表示される。

## 収録スキル

| スキル | 内容 | 層 |
|---|---|---|
| `skills/ti-core` | 全スキル共通の土台。発火点で読む安全ゲート・出力規律・現状仕様の往復・製品知識の引き当て・フィードバック集約と、仕事の作法（成果物の版・計画の台帳と引き継ぎ・定型作業をスクリプトへ寄せる判断） | 層1（横断土台） |
| `skills/ti-reference` | PSA/IMA データ参照の知識層。意味・ルール・定番 SOQL レシピを Tsubaiso Atlas MCP から取得し、構造（型・ラベル・関係）は利用組織の describe で補完。書込前構造ゲート（write-index）は Atlas MCP の更新系ツールから構造情報を取得して判定する | 層2（能力） |
| `skills/ti-metadata` | PSA/IMA と整合したメタデータ＝カスタマイズ（カスタム項目・権限セット・入力規則・承認プロセス・FlexiPage・Flow・LWC・VF・CMDT 等）の差分方式設定 | 層2（能力） |
| `skills/ti-report` | 帳票（見積・請求・注文・納品・検収 等）のレイアウト・項目カスタマイズ | 層2（能力） |
| `skills/ti-update` | 稼働後のデータ更新全般（トランザクション作成・更新＋マスタ日常メンテの入力支援・承認前チェックの承認支援） | 層2（能力） |
| `skills/ti-data-load` | 初期一括ロード・移行投入（別環境からの一括移行・期首残高・大量デモデータ）の実行 | 層2（能力） |
| `skills/ti-spec-view` | 顧客が org へ加えたカスタマイズ仕様の可視化・ブラックボックス化の解消 | 層2（能力） |
| `skills/ti-local-automation` | 標準 MCP ツールで届かない操作（大容量・バイナリのファイル添付＋公開リンク発行、Bulk/Composite、独自 Apex REST）を、本人権限内でローカルスクリプトから行う機構 | 層2（能力） |
| `skills/ti-lifecycle` | カスタマイズを「どの実装形態で・どのフェーズで作るか」の判断（開発運用ライフサイクル） | 層3（判断） |
| `skills/ti-rollout` | TIを顧客環境で使い始めるための接続・環境セットアップの進行（MCP/コネクタ結線・接続用アプリ作成・接続キー取得・初期セットアップ・利用者の本人接続・接続後の使い始めの練習） | 層3（進行） |
| `skills/ti-onboarding` | 本番導入プロジェクトの工程進行（計画〜設計〜制作〜構築〜データ移行〜教育〜運用テスト） | 層3（進行） |
| `skills/ti-poc` | 契約前の PoC・商談・社内検証でのトライアル体験（4体験を1本のナラティブで束ねる） | 層3（進行） |
| `skills/ti-navigate` | 利用組織の実際のメニュー構成に基づく画面の場所・開き方・レコード間の移動経路の案内（ツバイソERP（会計）の画面は Atlas の画面の配置から案内） | 層2（能力） |
| `skills/ti-howto` | ツバイソPSA/IMAとツバイソERP（会計）の「できますか」「どうやりますか」「これは仕様ですか」に、製品ナレッジ（ヘルプ記事）を引いて出典つきで答える入口。可否・手順・理由をコードやメタデータから組み立てない | 層2（能力） |
| `skills/ti-selfcheck` | 接続（Tsubaiso Knowledge・Tsubaiso Atlas・ツバイソPSA）と、スキルの有無・手順の記事の有無・版を1回で点検し、○／× の表と次に行う操作を返す。Tsubaiso Knowledge に接続できないときは、その接続を × として返す | 層3（進行） |

## 本数の数え方（対外表記の根拠）

製品ページ・提案書で「スキル◯本」と書くときの定義。

| 対外表記 | 定義 | 数え方 |
|---|---|---|
| スキル | `skills/` 直下の `SKILL.md` の数 | `ls skills/*/SKILL.md \| wc -l` |
| 詳細文書を含めた本数 | 上記＋Tsubaiso Knowledge のスキルの記事のうち、各スキルの詳細の記事（`helpdesk/skill-procedure/` の記事から、スキルと同じ名前の記事と目次を除いた数） | `isoppy_list_skill_articles` の一覧を数える |

本数は、記載する時点で表の「数え方」のコマンドを実行して確認する。`ti-core` は全スキル共通の土台で、業務の種類別に数える場合は除く。**本数は改訂のたびに変わる。対外文書には「60本超」のように下限を示す表現で書く。**

## 提供の段階（正式提供とベータ）

収録スキルの機能には、**正式に提供しているもの**と、**正式提供に先立って先行提供しているもの（ベータ）**がある。ベータの機能も実装は完了していて実際に使えるが、**記述や呼び名が変わることがある**。扱いの詳細は ti-core のスキルの記事 `ti-core_beta-status.md` を参照。

| スキル | ベータとして先行提供している機能 |
|---|---|
| `skills/ti-report` | **スキル全体。** 帳票のレイアウト・項目のカスタマイズ（テンプレの作成・調整、差込、押印/DRAFT分岐、org への配置） |
| `skills/ti-spec-view` | **スキル全体。** 顧客がorgへ加えたカスタマイズ仕様の可視化（一覧・標準との差分・業務的意味・確信度と鮮度） |
| `skills/ti-onboarding` | **スキル全体。** 導入プロジェクトの工程進行（計画立案・タスク分解・Fit&Gap の整理・稼働後の新規業務の設計検討） |
| `skills/ti-update` | **承認前チェック**（スキルの記事 `ti-update_approval-support.md`）と**承認操作の代行**（スキルの記事 `ti-update_approval-execution.md`）。入力支援は正式提供 |
| `skills/ti-metadata` | **アップグレード再検証**（`§アップグレード再検証`）と**拡張アプリの導入・版上げ・設定変更・アンインストール**（スキルの記事 `ti-metadata_extension-apps.md`）。バージョンアップが既存カスタマイズへ与える影響の事前点検と、当社の拡張アプリを TI への指示で導入・版上げ・設定変更・アンインストールする手順。差分方式のメタデータ設定は正式提供 |
| `skills/ti-local-automation` | **顧客レシピの作成・配布のみ**（`§顧客レシピの作成・配布`）。ローカルスクリプトによる API 操作そのものは正式提供 |
| `skills/ti-data-load` | **自動作成シーム経由の生成のみ**（スキルの記事 `ti-data-load_migration-principles.md` §自動作成シーム経由で下流を生成する）。運用テスト・研修データの生成に用いる。一括投入・移行そのものは正式提供 |
| `skills/ti-core` | **サポート起票**（スキルの記事 `ti-core_support-escalation.md`）と**顧客カスタマイズの意味付け**（スキルの記事 `ti-core_customization-meaning.md`）。前者は未解決をまとめてサポートへ引き継ぐ導線、後者は顧客が追加したメタデータの説明欄・ヘルプテキストの読み方と確認一覧。他の共通機構は正式提供 |

**この表が、いまどれがベータかの正本。** 各スキル側の表示（スキルの記事の冒頭にある、ベータであることを示す1行と、`description` 先頭の `【ベータ】`）は、この表と一致する。**スキルの一部の機能だけがベータのときは `description` に `【ベータ】` を付けない**（付けるとスキル全体が先行提供に見えるため）。この場合、ベータであることを示す1行は、その機能を説明するスキルの記事の冒頭にある。

## 位置づけ（置き場分離）

- 本リポジトリ＝**配布スキル**（低 IP の雛形・スクリプト）。
- 各スキルの手順の本文は Tsubaiso Knowledge MCP サーバーのスキルの記事にあり、本パッケージには同梱しない（プラグイン 0.90.0 から）。各スキルの `SKILL.md` には、起動の条件と、スキルの記事を取得する指示だけを書く。本パッケージに同梱するのは、利用者の環境でしか実行できないスクリプト・フックと、スクリプトが読むテンプレートだけである。スキルの記事を取得できないときは、TI の作業を行わない。
- 意味・ルール・定番レシピの本体は Tsubaiso Atlas MCP サーバーが実行時に配信し、本パッケージには同梱しない。
- 製品の仕様・操作手順は Tsubaiso Knowledge MCP サーバーが実行時に配信し、本パッケージには同梱しない。
- 書込前構造ゲートも Atlas MCP の更新系ツールを実行時に参照する。**意味定義・構造スナップショットの同梱はゼロ**で、本パッケージにローカルの意味定義ファイルは残っていない。

## 配布と利用条件

本パッケージは低 IP のみで構成されるため、**公開マーケットプレイスとして配布**する。マーケットプレイスの登録に、招待や認証は必要としない。組織への配布の手順は、「導入と使い方」の表にあるセットアップ手順（システム管理者向け・標準版）に掲載している。更新の取得方法は、同じ表の利用ガイド（全利用者共通）に掲載している。

**スキルを利用できるのは、Tsubaiso Atlas MCP サーバーが意味・ルール・定番レシピを、Tsubaiso Knowledge MCP サーバーがスキルの記事を配信している間に限る。** 契約が終了した時点で、当社はその配信を停止する。

License: proprietary（LICENSE.md 参照）
