#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data_cleanup.py — デモ・PoC・リハーサルのデータを、起点の案件から下流まで、子から親の順に無効にする

手順の本文: ti-data-load の記事「デモ・PoCのデータの片付け」

使い方
    python3 data_cleanup.py {片付けの設定.yml}            # 確かめるだけ（既定）。対象・件数・順番を出し、何も書き込まない
    python3 data_cleanup.py {片付けの設定.yml} --apply    # 無効にする。終わったら読み戻して、有効のまま残る件数を出す
    python3 data_cleanup.py {片付けの設定.yml} --apply --reject-approvals
                                                         # 承認済み・申請中のレコードを却下してから無効にする。
                                                         # 承認者本人の許可を得たときだけ付ける（付けなければ、そのレコードは無効にせず一覧に残す）。
                                                         # 承認済みのレコードは申請し直してから却下するため、承認者へ申請の通知が届く
    結果は設定と同じフォルダに 片付け_{日時}_{dry-run|apply}.json で残す
    exit 0=（apply）残り0／（dry-run）対象を出せた  1=残りがある  2=設定・組織の誤りで止めた

片付けの設定（YAML）
    org: my-demo-org                  # sf CLI の別名
    org_id: 00D000000000000           # 組織ID（15桁か18桁）。別の組織を指していたら止める
    projects: "{外部IDの項目} LIKE 'DEMO-PJ-%'"   # 起点の案件の絞り込み（WHERE の中身）。必須
    roles: "{外部IDの項目} LIKE 'DEMO-RL-%'"      # 省略可。デモで作った社員部門マスタ
    depts: "{外部IDの項目} LIKE 'DEMO-DP-%'"      # 省略可。デモで作った部門（最後に無効にする）
    marker: 【デモ】                  # 起点の案件・配下でたどった案件・社員部門マスタ・部門の名前がすべてこれを含むこと（残すレコードを守る）
    protect: "{外部IDの項目} LIKE 'KEEP-PJ-%'"    # 省略可。残す案件。起点か配下でたどった案件に入ったら止める
    lock_fields: ["{ロックの項目}"]   # 省略可。締めのほかに、立っていればロックを外してから無効にする項目（ti-reference の意味定義で引く）

やること
    1. 起点の案件の配下を、describe の子の参照（childRelationships）を深さ5までたどって集める。無効の項目を持つオブジェクトで、
       有効なレコードだけ。絞り込みの無いクエリは打たない（起点の Id の IN だけで引く）。
       配下でたどった案件（親案件・社内取引統括案件の参照）にも marker と protect の確かめを掛ける。
       案件以外のもので、所属の案件が集めた案件の外にあるもの（別の参照でたどった、ほかの案件のレコード）があれば止める。
       所属の案件の項目を持たないもの（請求予定明細など）は、案件を持つ見出しへの参照の先で確かめる＝見出しが集めた対象に無く、
       見出しの所属の案件が集めた案件の外なら止める。
       社員部門マスタ・部門の配下はたどらない（担当者・次の承認者・工数などの参照から、案件の配下の外の伝票を拾うため）。
       確かめるだけの一覧には、各レコードの起点の案件・たどった段数・所属の案件を出す
    2. 製品が親と一緒に無効にするもの（明細・案件メンバー・管理会計2）は、たどるが自分では無効にしない。
       案件の予算（管理会計2・案件・区分1）だけは生成元が無いので、編集可にしてから無効にする（配下でたどった案件の予算も同じ）
    3. 深いもの（参照のつながりが長いもの）から無効にする。締め済みは先にまとめてロックを外す（却下が要るため無効にしないものは外さない）。
       承認済み・申請中は、--reject-approvals のときだけ却下してから無効にする（承認の API で却下する。匿名の Apex は使わない）。
       明細の単位が商品の単位と違う見出しは、先に明細の単位を直す
    4. 「関連するレコードが無効ではない」のエラーは、本文の参照元（[Id]）が 1. で集めた対象に入っているときだけ、
       先に無効にして再試行する（深さ3まで）。対象の外なら無効にせず、失敗として一覧に残す
    5. 社員部門マスタ → 部門 の順で最後に無効にする。案件の配下の外に参照元が残っていれば、4. のとおり失敗として残る
    6. 読み戻して、有効のまま残るレコードを一覧にする。管理会計2は製品が数分後に無効にするので、最大6分待って読み直す
    7. 途中で止まっても、同じ設定で流し直せば、有効のまま残るものだけを処理する（無効にしたものは引かない）
    削除しない。名前に「[無効]」を手で付けない（製品が付ける）。無効を有効へ戻さない（管理会計が作り直される）
"""
__version__ = "1.1.0"

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse

try:
    import yaml
except ImportError:  # pragma: no cover
    print("PyYAML が要る（pip install pyyaml）", file=sys.stderr)
    sys.exit(2)

API = "v62.0"
P = "tb_PSA__"
INV = P + "tb_IsInvalid__c"
LOCKS = [P + "tb_IsClosed__c"]  # 設定の lock_fields を main で足す
MAXDEPTH = 5
# 製品が親と一緒に無効にするもの（たどるが、自分では無効にしない）
CASCADE = {P + o for o in ("tb_ProjectMember__c", "tb_QuoteDetail__c", "tb_SalesOrderDetail__c",
                           "tb_PurchaseOrderDetail__c", "tb_ManagementAccounting2__c")}
# 単位を直してから無効にする見出しと、その明細
HEADER_DETAIL = {P + "tb_Quote__c": (P + "tb_QuoteDetail__c", P + "tb_Quote__c"),
                 P + "tb_SalesOrder__c": (P + "tb_SalesOrderDetail__c", P + "tb_SalesOrder__c"),
                 P + "tb_PurchaseOrder__c": (P + "tb_PurchaseOrderDetail__c", P + "tb_PurchaseOrder__c")}
APPROVED = ("承認済", "申請中")
REF_ERR = re.compile(r"無効ではない|無効になっていない|is not invalid", re.I)
ID_IN_BRACKETS = re.compile(r"\[([a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?)\]")
COMMENT = "デモ・リハーサルの片付け（無効化）のため"


class Org:
    """REST は sf api request rest で呼ぶ（sf はトークンを表に出さない）。sf の起動は1回1〜2秒かかるので、
    子の参照のクエリと describe は composite/batch で25件ずつまとめる"""

    def __init__(self, alias, org_id):
        self.alias = alias
        r = subprocess.run(["sf", "org", "display", "-o", alias, "--json"], capture_output=True, text=True)
        try:
            res = json.loads(r.stdout)["result"]
        except (json.JSONDecodeError, KeyError):
            print(f"組織 {alias} に接続できない（利用者が sf org login web でログインしてから流し直す）", file=sys.stderr)
            sys.exit(2)
        if not str(res.get("id", "")).startswith(str(org_id)[:15]):
            print(f"組織が違う（{alias} は {res.get('id')}、設定は {org_id}）。止めた", file=sys.stderr)
            sys.exit(2)
        self._desc, self._prefix = {}, None

    def call(self, method, path, body=None):
        args = ["sf", "api", "request", "rest", f"/services/data/{API}{path}", "--method", method, "--include", "-o", self.alias]
        fn = None
        if body is not None:
            fd, fn = tempfile.mkstemp(suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
            args += ["--body", "@" + fn]
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=300)
        finally:
            if fn:
                os.unlink(fn)
        # --include の出力は、状態の行・ヘッダの行が続き、空行を挟まずに本文（{ か [ で始まる行）が来る
        lines = r.stdout.splitlines()
        m = re.match(r"HTTP/\S+\s+(\d+)", lines[0].strip()) if lines else None
        st = int(m.group(1)) if m else 0
        start = next((i for i, ln in enumerate(lines) if ln[:1] in ("{", "[")), len(lines))
        raw = "\n".join(lines[start:]).strip()
        try:
            return st, (json.loads(raw) if raw else None)
        except json.JSONDecodeError:
            return st, (raw or r.stderr)[:500]

    def batch(self, urls):
        """GET の URL（/services/data/vXX 以降）を25件ずつまとめて呼び、[(status, result)] を同じ順で返す"""
        out = []
        for part in chunks(urls, 25):
            st, res = self.call("POST", "/composite/batch", {"batchRequests": [{"method": "GET", "url": f"{API}{u}"} for u in part]})
            if st != 200 or not isinstance(res, dict):
                out += [(st, res)] * len(part)
                continue
            out += [(x.get("statusCode"), x.get("result")) for x in res.get("results", [])]
        return out

    def query(self, soql):
        st, res = self.call("GET", "/query?q=" + urllib.parse.quote(soql))
        if st != 200:
            raise RuntimeError(f"{soql[:120]} → {res}")
        recs = res["records"]
        while not res.get("done") and res.get("nextRecordsUrl"):
            st, res = self.call("GET", res["nextRecordsUrl"].split(f"/services/data/{API}", 1)[1])
            recs += res["records"]
        return recs

    def query_many(self, soqls):
        """複数のクエリをまとめて流す。2,000件を超える続きは1件ずつ引く。失敗したクエリは None"""
        res = []
        for soql, (st, r) in zip(soqls, self.batch(["/query?q=" + urllib.parse.quote(s) for s in soqls])):
            if st != 200 or not isinstance(r, dict):
                res.append(None)
                continue
            recs = r["records"]
            while not r.get("done") and r.get("nextRecordsUrl"):
                _, r = self.call("GET", r["nextRecordsUrl"].split(f"/services/data/{API}", 1)[1])
                recs += r["records"]
            res.append(recs)
        return res

    def preload(self, objs):
        need = [o for o in dict.fromkeys(objs) if o not in self._desc]
        for o, (st, r) in zip(need, self.batch([f"/sobjects/{o}/describe" for o in need])):
            self._desc[o] = r if st == 200 and isinstance(r, dict) else {"fields": [], "childRelationships": []}

    def describe(self, obj):
        if obj not in self._desc:
            self.preload([obj])
        return self._desc[obj]

    def has(self, obj, field):
        return any(f["name"] == field for f in self.describe(obj)["fields"])

    def label(self, obj):
        return self.describe(obj).get("label") or obj.replace(P, "")

    def obj_of(self, rid):
        if self._prefix is None:
            st, res = self.call("GET", "/sobjects")
            self._prefix = {s["keyPrefix"]: s["name"] for s in (res or {}).get("sobjects", []) if s.get("keyPrefix")}
        return self._prefix.get(rid[:3])

    def update(self, obj, rid, vals):
        st, res = self.call("PATCH", f"/sobjects/{obj}/{rid}", vals)
        return "OK" if st in (200, 204) else (json.dumps(res, ensure_ascii=False) if not isinstance(res, str) else res)[:600]

    def approvals(self, action, context_id):
        """承認の API（/process/approvals）で Submit か Reject を1件送る。(ok, 新しい作業項目の Id の一覧 または エラー文)"""
        st, res = self.call("POST", "/process/approvals",
                            {"requests": [{"actionType": action, "contextId": context_id, "comments": COMMENT}]})
        if st == 200 and isinstance(res, list) and res and res[0].get("success"):
            return True, res[0].get("newWorkitemIds") or []
        return False, str(res)[:300]

    def action(self, name, inputs):
        st, res = self.call("POST", f"/actions/custom/apex/{P}{name}", {"inputs": inputs})
        return st == 200, res


def ids_in(ids):
    return "(" + ",".join(f"'{i}'" for i in ids) + ")"


def chunks(xs, n=150):
    xs = list(xs)
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def project_ref(org, obj):
    """案件への参照の項目（tb_Project__c）があれば True。名前が同じでも、案件への参照でなければ False"""
    pobj = P + "tb_Project__c"
    return obj != pobj and any(f.get("name") == pobj and f.get("type") == "reference" and pobj in (f.get("referenceTo") or [])
                               for f in org.describe(obj).get("fields", []))


def cols(org, obj, extra=None):
    c = ["Id"]
    for f in ("Name", INV, P + "tb_ApprovalProcess__c", *LOCKS):
        if f == "Name" or org.has(obj, f):
            c.append(f)
    if project_ref(org, obj):  # 所属の案件を、確かめるだけの一覧に出し、集めた案件の外に属するものを止める
        c += [P + "tb_Project__c", P + "tb_Project__r.Name"]
    if extra:
        c.append(extra)
    return ",".join(dict.fromkeys(c))


def header_refs(org, obj):
    """所属の案件の項目を持たないオブジェクト（請求予定明細など）の、案件を持つオブジェクト（見出し）への参照の項目"""
    if project_ref(org, obj):
        return []
    fs = [(f["name"], [t for t in (f.get("referenceTo") or []) if t.endswith("__c")])
          for f in org.describe(obj).get("fields", []) if f.get("type") == "reference" and f.get("name", "").endswith("__c")]
    org.preload(t for _, ts in fs for t in ts)
    return [n for n, ts in fs if any(project_ref(org, t) for t in ts)]


def strays(org, tree):
    """集めた案件の外の案件に属するもの（別の参照でたどった、ほかの案件のレコード）の説明の一覧。
    所属の案件の項目を持つものはその値で、持たないものは見出しへの参照の先で確かめる。見出しが集めた対象に無ければ、
    無効のものも含めて見出しの所属の案件を引き、集めた案件の外（か空）なら外のものとする"""
    pobj = P + "tb_Project__c"
    pj_ids = {rid for rid, (obj, r, d) in tree.items() if obj == pobj}
    out = [f"{org.label(obj)} {r.get('Name') or rid}（所属の案件 {(r.get(P + 'tb_Project__r') or {}).get('Name') or r[P + 'tb_Project__c']}）"
           for rid, (obj, r, d) in tree.items() if obj != pobj and r.get(P + "tb_Project__c") and r[P + "tb_Project__c"] not in pj_ids]
    by_obj, outside = {}, {}
    for rid, (obj, r, d) in tree.items():
        if obj != pobj:
            by_obj.setdefault(obj, []).append(rid)
    for obj, ids in by_obj.items():
        fs = header_refs(org, obj)
        for part in (chunks(ids) if fs else []):
            for r in org.query(f"SELECT Id,Name,{','.join(fs)} FROM {obj} WHERE Id IN {ids_in(part)}"):
                for f in fs:
                    if r.get(f) and r[f] not in tree:
                        outside.setdefault(r[f], []).append(f"{org.label(obj)} {r.get('Name') or r['Id']}")
    by_hobj = {}
    for ref in outside:
        hobj = org.obj_of(ref)
        if hobj and project_ref(org, hobj):
            by_hobj.setdefault(hobj, []).append(ref)
    for hobj, refs in by_hobj.items():
        for part in chunks(refs):
            for h in org.query(f"SELECT Id,Name,{P}tb_Project__c,{P}tb_Project__r.Name FROM {hobj} WHERE Id IN {ids_in(part)}"):
                if h.get(P + "tb_Project__c") not in pj_ids:
                    pj = (h.get(P + "tb_Project__r") or {}).get("Name") or "なし"
                    out += [f"{x}（見出し {org.label(hobj)} {h.get('Name')}・所属の案件 {pj}）" for x in outside[h["Id"]]]
    return out


def retire_projects(org, run, projects):
    """projects: [(rec, depth)]。案件の予算（管理会計2・案件・区分1）を編集可にして無効にしてから、深い案件から無効にする。
    予算は生成元が無く、製品が案件と一緒に無効にしないため。配下でたどった案件（親案件の参照）も同じ"""
    ma2 = P + "tb_ManagementAccounting2__c"
    for part in chunks([r["Id"] for r, d in projects]):
        for b in org.query(f"SELECT Id,Name FROM {ma2} WHERE {P}tb_Project__c IN {ids_in(part)} AND {P}tb_Type__c = '案件' "
                           f"AND {P}tb_Classification__c = '区分1' AND {INV} = false"):
            run.log(f"  予算 {b['Name']} → 編集可にして無効")
            if run.apply:
                res = org.update(ma2, b["Id"], {P + "tb_Editable__c": True, INV: True})
                if res != "OK":
                    run.failed.append({"object": ma2, "id": b["Id"], "name": b["Name"], "error": res[:300]})
    run.retire_all([(P + "tb_Project__c", r) for r, d in sorted(projects, key=lambda x: -x[1]) if not r.get(INV)])


# ---------------------------------------------------------------- 集める


def collect(org, roots, exclude=()):
    """roots: {obj: {id: rec}}。子の参照を深さ MAXDEPTH までたどり、{id: (obj, rec, depth)} を返す。depth は見つかった最も深い段。
    rec["_via"] に、たどってきた親の Id を入れる（確かめるだけの一覧で起点の案件を出すため）"""
    found = {}
    for obj, recs in roots.items():
        for rid, r in recs.items():
            found[rid] = (obj, r, 0)
    level = {obj: set(recs) for obj, recs in roots.items()}
    for depth in range(1, MAXDEPTH + 1):
        org.preload(level)
        rels = [(rel.get("childSObject", ""), rel.get("field"), pobj) for pobj in level
                for rel in org.describe(pobj).get("childRelationships", [])]
        rels = [(c, f, p) for c, f, p in rels if c.endswith("__c") and f and c not in exclude]
        org.preload(c for c, _, _ in rels)
        jobs = [(c, f, f"SELECT {cols(org, c, f)} FROM {c} WHERE {f} IN {ids_in(part)} AND {INV} = false")
                for c, f, p in rels if org.has(c, INV) for part in chunks(level[p])]
        nxt = {}
        for (cobj, fld, _), recs in zip(jobs, org.query_many([s for _, _, s in jobs])):
            for r in recs or []:  # 引けない参照（項目の権限など）は飛ばす。残りは読み戻しで出る
                prev = found.get(r["Id"])
                if prev and prev[2] >= depth:
                    continue
                r["_via"] = r.get(fld)
                found[r["Id"]] = (cobj, r, depth)
                nxt.setdefault(cobj, set()).add(r["Id"])
        if not nxt:
            break
        level = nxt
    return found


def roots_of(org, obj, where):
    if not where:
        return {}
    # 無効にした起点も引く。途中で止まって起点だけ先に無効になっていても、流し直せば配下の有効なものを集め直せる
    recs = org.query(f"SELECT {cols(org, obj)}, {P}tb_ExId__c FROM {obj} WHERE ({where})")
    return {r["Id"]: r for r in recs}


def active(recs):
    return [r for r in recs.values() if not r.get(INV)]


# ---------------------------------------------------------------- 無効にする


class Runner:
    def __init__(self, org, apply, reject_approvals=False, targets=None):
        self.org, self.apply, self.reject_approvals = org, apply, reject_approvals
        self.failed, self.done = [], 0
        self.needs_approval = []  # 却下が要るのに --reject-approvals が無いため、無効にしなかったもの
        self.rejected = set()  # この実行で却下を済ませたもの
        self.targets = targets or {}  # {id: (obj, rec, depth)}。集めた対象。参照エラーの再試行はこの中だけ
        self.target15 = {rid[:15] for rid in self.targets}  # エラー文の [Id] は15桁のことがあるため、先頭15桁で照らす

    def log(self, msg):
        print(msg, flush=True)

    def where(self, r):
        """確かめるだけの一覧に添える、起点の案件・たどった段数・所属の案件"""
        rid, depth, seen = r["Id"], None, set()
        hit = self.targets.get(rid)
        if hit:
            depth = hit[2]
        while rid in self.targets and self.targets[rid][2] > 0 and rid not in seen:
            seen.add(rid)
            rid = self.targets[rid][1].get("_via")
        root = self.targets.get(rid, (None, {}, 0))[1].get("Name") or rid
        pj = (r.get(P + "tb_Project__r") or {}).get("Name")
        parts = [f"起点 {root}" + (f" から{depth}段" if depth else "")] if depth is not None else []
        if pj:
            parts.append(f"所属の案件 {pj}")
        return f"（{'・'.join(parts)}）" if parts else ""

    def unlock_close(self, obj, rid):
        res = []
        if self.org.has(obj, P + "tb_TbToUnlock8__c"):
            res.append(self.org.update(obj, rid, {P + "tb_TbToUnlock8__c": True}))
        if self.org.has(obj, P + "tb_IsClosed__c"):
            res.append(self.org.update(obj, rid, {P + "tb_IsClosed__c": False}))
        return res

    def reject(self, rid):
        """申請中なら保留中の作業項目を却下する。承認済みなら申請し直してから却下する（承認の API だけを使う）"""
        wis = [w["Id"] for w in self.org.query(
            "SELECT Id FROM ProcessInstanceWorkitem WHERE ProcessInstance.TargetObjectId = "
            f"'{rid}' AND ProcessInstance.Status = 'Pending'")]
        if not wis:
            ok, res = self.org.approvals("Submit", rid)
            if not ok:
                return False, f"申請し直せない: {res}"
            wis = res
        for wid in wis:
            ok, res = self.org.approvals("Reject", wid)
            if not ok:
                return False, f"却下できない: {res}"
        return True, ""

    def fix_units(self, header_obj, header_ids):
        dobj, fk = HEADER_DETAIL[header_obj]
        for part in chunks(header_ids):
            recs = self.org.query(f"SELECT Id,Name,{P}tb_UnitOfMeasure__c,{P}tb_Product__r.{P}tb_StandardUnit__c,{P}tb_Product__r.{P}tb_SalesUnit__c "
                                  f"FROM {dobj} WHERE {fk} IN {ids_in(part)} AND {INV} = false")
            for r in recs:
                p = r.get(P + "tb_Product__r") or {}
                std = p.get(P + "tb_StandardUnit__c")
                if std and r.get(P + "tb_UnitOfMeasure__c") not in {std, p.get(P + "tb_SalesUnit__c")}:
                    self.log(f"  単位を直す {r['Name']}: {r.get(P + 'tb_UnitOfMeasure__c')} → {std}")
                    if self.apply:
                        ok, res = self.org.action("TbInvocableDetailUpdater", [{"recordId": r["Id"], "sObjectType": dobj,
                                                  "fieldValuesJson": json.dumps({P + "tb_UnitOfMeasure__c": std})}])
                        if not ok:
                            self.log(f"    単位を直せない: {str(res)[:200]}")

    def retire(self, obj, r, depth=0):
        """却下（承認済・申請中）→ 無効。参照元が有効で拒否されたら、参照元を先に無効にして再試行。'OK' かエラー文"""
        name = r.get("Name") or r["Id"]
        st = r.get(P + "tb_ApprovalProcess__c")
        if st in APPROVED and not self.reject_approvals:
            self.log(f"  {self.org.label(obj)} {name}（{st}）{self.where(r)} → 却下が要るため無効にしない（承認者の許可を得て --reject-approvals）")
            if r["Id"] not in {x["id"] for x in self.needs_approval}:
                self.needs_approval.append({"object": obj, "id": r["Id"], "name": name, "status": st})
            return "SKIP"
        self.log(f"  {self.org.label(obj)} {name}{'（' + st + '→却下）' if st in APPROVED else ''}{self.where(r)} → 無効")
        if not self.apply:
            return "OK"
        if st in APPROVED and r["Id"] not in self.rejected:
            ok, msg = self.reject(r["Id"])
            if ok:
                self.rejected.add(r["Id"])
            if not ok:
                self.log(f"    {msg}")
        res = self.org.update(obj, r["Id"], {INV: True})
        if res != "OK" and any(r.get(f) is not None for f in LOCKS):
            self.unlock_close(obj, r["Id"])
            res = self.org.update(obj, r["Id"], {INV: True})
        if res != "OK" and REF_ERR.search(res) and depth < 3:
            for ref in dict.fromkeys(ID_IN_BRACKETS.findall(res)):
                if ref[:15] not in self.target15:  # 集めた対象の外は無効にしない（確かめるだけの一覧に出ていないため）
                    self.log(f"    参照元 {ref} は対象の外のため無効にしない")
                    continue
                robj = self.org.obj_of(ref)
                if not robj or not self.org.has(robj, INV):
                    continue
                recs = self.org.query(f"SELECT {cols(self.org, robj)} FROM {robj} WHERE Id = '{ref}' AND {INV} = false")
                for rr in recs:
                    self.log(f"    参照元を先に無効にする: {self.org.label(robj)} {rr.get('Name')}")
                    self.retire(robj, rr, depth + 1)
            res = self.org.update(obj, r["Id"], {INV: True})
        if res == "OK":
            self.done += 1
        else:
            self.log(f"    無効にできない: {res[:300]}")
            self.failed.append({"object": obj, "id": r["Id"], "name": name, "error": res[:300]})
        return res

    def retire_all(self, items, passes=3):
        """items: [(obj, rec)]。順番の都合で拒否されたものは、全体を一巡してから再試行する"""
        for i in range(passes):
            before = len(self.failed)
            left = [(o, r) for o, r in items if self.retire(o, r) not in ("OK", "SKIP")]
            if not left or not self.apply:
                return
            if i < passes - 1:  # 再試行するものは失敗の一覧から外す
                del self.failed[before:]
                items = left
                time.sleep(5)


# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description="デモ・PoC・リハーサルのデータの片付け（無効化）")
    ap.add_argument("config")
    ap.add_argument("--apply", action="store_true", help="無効にする（省略時は確かめるだけ）")
    ap.add_argument("--reject-approvals", action="store_true",
                    help="承認済み・申請中のレコードを却下してから無効にする（承認者本人の許可を得たときだけ）")
    a = ap.parse_args()

    try:
        with open(a.config, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError) as e:
        print(f"設定を読めない: {e}", file=sys.stderr)
        return 2
    for k in ("org", "org_id", "projects", "marker"):
        if not cfg.get(k):
            print(f"設定に {k} が無い", file=sys.stderr)
            return 2

    if not re.fullmatch(r"[a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?", str(cfg["org_id"])):
        print(f"設定の org_id は15桁か18桁の組織IDにする（{cfg['org_id']}）", file=sys.stderr)
        return 2
    LOCKS.extend(f for f in (cfg.get("lock_fields") or []) if f not in LOCKS)
    org = Org(cfg["org"], cfg["org_id"])
    mode = "apply" if a.apply else "dry-run"
    started = dt.datetime.now()
    print(f"{'無効にする' if a.apply else '確かめるだけ（--apply で無効にする）'}  組織 {cfg['org']}")

    pobj, robj, dobj = P + "tb_Project__c", P + "tb_DeptEmployeeRole__c", P + "tb_DepartmentMaster__c"
    pjs = roots_of(org, pobj, cfg["projects"])
    roles = roots_of(org, robj, cfg.get("roles"))
    depts = roots_of(org, dobj, cfg.get("depts"))

    # 当日のデモのレコードを守る
    bad = [r.get("Name") for recs in (pjs, roles, depts) for r in recs.values() if cfg["marker"] not in (r.get("Name") or "")]
    if bad:
        print(f"起点の名前に「{cfg['marker']}」が無いものがある。止めた: {bad[:10]}", file=sys.stderr)
        return 2
    prot = set()
    if cfg.get("protect"):
        prot = {r["Id"] for r in org.query(f"SELECT Id FROM {pobj} WHERE ({cfg['protect']})")}
        if prot & set(pjs):
            print("当日のデモの案件（protect）が対象に入っている。止めた", file=sys.stderr)
            return 2

    print(f"起点: 案件 {len(pjs)}件・社員部門マスタ {len(roles)}件・部門 {len(depts)}件")
    for r in pjs.values():
        print(f"  案件 {r.get(P + 'tb_ExId__c')} {r.get('Name')}")
    if not (pjs or roles or depts):
        print("片付けるものはない")
        result = {"mode": mode, "org": cfg["org"], "started": started.isoformat(timespec="seconds"), "targets": 0, "remaining": 0, "remaining_list": [], "failed": []}
        write_result(a.config, started, mode, result)
        return 0

    tree = collect(org, {pobj: pjs}, exclude=(robj, dobj)) if pjs else {}
    # 配下でたどった案件（親案件・社内取引統括案件の参照）にも、起点と同じ守りを掛ける
    sub_pjs = [r for rid, (obj, r, d) in tree.items() if obj == pobj and d > 0]
    bad = [r.get("Name") for r in sub_pjs if cfg["marker"] not in (r.get("Name") or "")]
    if bad:
        print(f"配下でたどった案件の名前に「{cfg['marker']}」が無いものがある。止めた: {bad[:10]}", file=sys.stderr)
        return 2
    if prot & {r["Id"] for r in sub_pjs}:
        print("当日のデモの案件（protect）が、配下でたどった案件に入っている。止めた", file=sys.stderr)
        return 2
    # 案件以外のものは、所属の案件（無ければ見出しの所属の案件）が集めた案件の中にあること（ほかの案件のレコードを無効にしない）
    stray = strays(org, tree)
    if stray:
        print(f"集めた案件の外の案件に属するものがある。止めた: {stray[:10]}", file=sys.stderr)
        return 2
    # 社員部門マスタ・部門の配下はたどらない。担当者・次の承認者・工数などの参照から、案件の配下の外の伝票を拾うため。
    # 案件の配下の外に参照元が残れば、無効にするときに失敗として一覧に残る（Runner.retire）
    targets = dict(tree)
    for obj, recs in ((robj, roles), (dobj, depts)):
        for rid, r in recs.items():
            targets.setdefault(rid, (obj, r, 0))

    run = Runner(org, a.apply, a.reject_approvals, targets)
    by_obj = {}
    for rid, (obj, r, d) in targets.items():
        if r.get(INV):  # 先に無効になった起点は数えない
            continue
        by_obj.setdefault(obj, 0)
        by_obj[obj] += 1
    print("\n対象（オブジェクトごとの有効な件数。* は製品が親と一緒に無効にする）")
    for obj, n in sorted(by_obj.items(), key=lambda x: -x[1]):
        print(f"  {'*' if obj in CASCADE else ' '} {org.label(obj)}（{obj}）{n}件")

    # 1. 締め済みのロックを先にまとめて外す
    # 却下が要るのに --reject-approvals が無いものは無効にしないので、ロックも外さない（外れたまま有効で残るため）
    closed = [(obj, r) for obj, r, d in tree.values() if obj not in CASCADE and any(r.get(f) for f in LOCKS)
              and (a.reject_approvals or r.get(P + "tb_ApprovalProcess__c") not in APPROVED)]
    print(f"\n[1] 締め済みのロックを外す {len(closed)}件")
    if a.apply:
        for obj, r in closed:
            run.unlock_close(obj, r["Id"])

    # 1b. 承認済み・申請中の見出しを先にまとめて却下する（承認のロックが残ったままだと、配下の明細を無効にできない）
    pending = [(obj, r) for obj, r, d in targets.values()
               if obj not in CASCADE and r.get(P + "tb_ApprovalProcess__c") in APPROVED]
    if a.reject_approvals:
        print(f"\n[1b] 承認済み・申請中を先に却下する {len(pending)}件")
        for obj, r in pending:
            run.log(f"  {org.label(obj)} {r.get('Name')}（{r.get(P + 'tb_ApprovalProcess__c')}）→ 却下")
            if a.apply:
                ok, msg = run.reject(r["Id"])
                if ok:
                    run.rejected.add(r["Id"])
                else:
                    run.log(f"    {msg}")
    elif pending:
        print(f"\n[1b] 承認済み・申請中 {len(pending)}件は、却下が要るため無効にしない（承認者の許可を得て --reject-approvals）")

    # 2. 明細の単位を直す
    print("\n[2] 明細の単位を商品の単位へ直す")
    for hobj in HEADER_DETAIL:
        hids = [rid for rid, (obj, r, d) in tree.items() if obj == hobj]
        if hids:
            run.fix_units(hobj, hids)

    # 3. 深いものから無効にする（案件は 4. で予算のあとに）
    items = sorted(((obj, r, d) for obj, r, d in tree.values() if obj not in CASCADE and obj != pobj and d > 0), key=lambda x: -x[2])
    print(f"\n[3] 案件の配下を深いものから無効にする {len(items)}件")
    run.retire_all([(o, r) for o, r, d in items])

    # 4. 案件の予算（管理会計2・案件・区分1）→ 案件（配下でたどった案件を深いものから、起点の案件は最後）
    print("\n[4] 案件の予算（管理会計2・案件・区分1）→ 案件")
    retire_projects(org, run, [(r, d) for obj, r, d in tree.values() if obj == pobj])

    # 5. 社員部門マスタ → 部門（部門は最後）
    print("\n[5] 社員部門マスタ → 部門")
    run.retire_all([(robj, r) for r in active(roles)])
    run.retire_all([(dobj, r) for r in active(depts)])

    result = {"mode": mode, "org": cfg["org"], "started": started.isoformat(timespec="seconds"),
              "start": {"projects": len(pjs), "roles": len(roles), "depts": len(depts)},
              "targets": sum(by_obj.values()), "by_object": by_obj, "done": run.done, "failed": run.failed,
              "needs_approval": run.needs_approval}
    if not a.apply:
        result.update(remaining=None, remaining_list=[])
        path = write_result(a.config, started, mode, result)
        print(f"\n確かめるだけで終えた（無効にするには --apply）。結果: {path}")
        return 0

    # 6. 読み戻し。管理会計2は製品が数分後に無効にするので待つ
    print("\n[6] 読み戻し（有効のまま残るもの）")
    all_ids = {}
    for rid, (obj, r, d) in targets.items():
        all_ids.setdefault(obj, []).append(rid)
    for obj, recs in ((pobj, pjs), (robj, roles), (dobj, depts)):
        all_ids.setdefault(obj, []).extend(recs)
    remaining = []
    for wait in (0, 60, 120, 180):  # 合わせて最大6分
        if wait:
            print(f"  管理会計2などが残っている。{wait}秒待って読み直す")
            time.sleep(wait)
        remaining = []
        for obj, ids in all_ids.items():
            if obj in CASCADE and obj != P + "tb_ManagementAccounting2__c":
                continue
            for part in chunks(set(ids)):
                for r in org.query(f"SELECT Id,Name FROM {obj} WHERE Id IN {ids_in(part)} AND {INV} = false"):
                    remaining.append({"object": obj, "id": r["Id"], "name": r.get("Name")})
        if not remaining or all(x["object"] != P + "tb_ManagementAccounting2__c" for x in remaining):
            break
    for x in remaining[:50]:
        print(f"  有効のまま: {org.label(x['object'])} {x['name']} {x['id']}")
    print(f"  有効のまま {len(remaining)}件・無効にできなかった {len(run.failed)}件・却下が要るため無効にしなかった {len(run.needs_approval)}件")
    result.update(remaining=len(remaining), remaining_list=remaining[:200])
    path = write_result(a.config, started, mode, result)
    print(f"結果: {path}")
    return 0 if not remaining else 1


def write_result(config, started, mode, result):
    out = os.path.join(os.path.dirname(os.path.abspath(config)), f"片付け_{started:%Y%m%d_%H%M%S}_{mode}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return out


if __name__ == "__main__":
    sys.exit(main())
