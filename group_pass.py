"""Групповой разбор («Связи», с 2.4.0): ищет в архиве группы похожих по смыслу файлов и предлагает перенести их пачками.

Это не разбор «файл за файлом» (step8_decide.py), а взгляд сверху: берётся всё, что уже устроено (файлы в разобранных папках
и ваши решения из decisions.jsonl – они весят вдвое больше), и всё, что ещё лежит в «разобрать…». По готовым эмбеддингам
(DATA/emb, их считает шаг 6) для каждого неразобранного файла находятся ближайшие устроенные, папки голосуют (вес – близость в 4-й степени,
как в step7_knn.py). Файлы, которые тянет в одну и ту же папку, собираются в пачку «перенести эти N файлов в папку X».
Уверенность каждого файла поднимается или понижается по согласованности группы (насколько пачка плотная вокруг своего центра):
разрозненную пачку программа осторожнее, файл, не похожий на остальных, из пачки исключается.
Вторая часть – «лежат не там»: файл в разобранной папке, непохожий на остальные файлы своей папки и явно ближе к другой, –
предлагается к переносу такими же пачками (по папке-цели).

Работает без облака и без видеокарты (numpy, только процессор), с лимитом времени. Файлы НЕ переносятся: результат –
DATA/group_suggestions.jsonl (по пачке на строку); принять или отклонить пачку можно во вкладке «Связи» – принятие идёт
тем же путём, что решение в таблице разбора (decisions.jsonl + live_exec), с записью в журнал.
Журнал решений по пачкам – DATA/group_state.jsonl; отклонённая пара «файл – папка» повторно не предлагается.
Если эмбеддингов нет – разбор не запускается и объясняет, что нужно (шаг 6 конвейера: step6_embed.py, Ollama).

  python group_pass.py run [--minutes N]      пересчитать предложения
  python group_pass.py status                 что есть сейчас
"""
import collections, datetime, hashlib, json, os, re, sys, time

import numpy as np

import common
from common import DATA

OUT = "group_suggestions.jsonl"
STATE = "group_state.jsonl"
STATUS = "group_status.json"
UNSORTED = re.compile(r"разобрать|перенести|неразобр", re.I)
QUAR = "_Карантин_Архивариус"
PARAMS = {
    "k": 10,                  # сколько ближайших устроенных файлов голосует
    "human_weight": 2.0,      # вес файла, который вы положили сами
    "min_share": 0.5,         # доля голосов папки-лидера
    "min_sim": 0.70,          # близость к лучшему голосующему файлу этой папки
    "min_size": 3,            # минимальный размер пачки «из очереди»
    "min_file_conf": 50,      # файл с меньшей уверенностью в пачку не входит
    "min_pack_conf": 60,      # пачка с меньшей (медианной) уверенностью не показывается
    "cluster_drop": 0.25,     # файл, у которого сходство с центром пачки ниже среднего на столько, из пачки исключается
    "min_folder": 5,          # «лежат не там»: папка должна быть не меньше
    "own_abs": 0.60,          # «лежат не там»: сходство с остальными файлами своей папки ниже этого …
    "own_z": 1.5,             # … и ниже среднего по папке на столько отклонений
    "other_share": 0.7, "other_sim": 0.8,   # «лежат не там»: доля голосов и близость к папке-цели
    "gap": 0.12,              # папка-цель должна быть ближе родной хотя бы на столько
    "min_size_misplaced": 1, "min_conf_misplaced": 70,
    "chunk": 1000,
}


def p(*a):
    return os.path.join(DATA, *a)


def now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _jsonl(path):
    try:
        f = open(path, encoding="utf-8-sig")
    except OSError:
        return
    with f:
        for l in f:
            try:
                j = json.loads(l)
            except ValueError:
                continue
            if isinstance(j, dict):
                yield j


# ---------- эмбеддинги ----------
class NoEmbeddings(Exception):
    """Нет данных для работы; текст понятен человеку."""


def load_embeddings(emb_dir=None):
    """(ids, V, сведения): векторы из DATA/emb/part_*.npz, нормированные. Если размерности разные (меняли модель эмбеддингов),
    берётся та, которой больше всего."""
    import glob
    d = emb_dir or p("emb")
    parts = sorted(glob.glob(os.path.join(d, "part_*.npz")))
    if not parts:
        raise NoEmbeddings("Нет эмбеддингов (папка %s пуста). Нужен шаг 6 конвейера – он считает смысловые векторы текстов "
                           "(python step6_embed.py, нужна Ollama с моделью qwen3-embedding:8b). Без них искать связи нельзя." % d)
    by_dim = collections.defaultdict(dict)
    for f in parts:
        try:
            z = np.load(f, allow_pickle=False)
            ids, v = z["ids"].tolist(), z["v"].astype(np.float32)
        except Exception:
            continue
        for i, x in zip(ids, v):
            by_dim[v.shape[1]][i] = x
    if not by_dim:
        raise NoEmbeddings("Файлы эмбеддингов в %s не читаются: пересчитайте шаг 6." % d)
    dim = max(by_dim, key=lambda k: len(by_dim[k]))
    other = sum(len(x) for k, x in by_dim.items() if k != dim)
    ids = list(by_dim[dim])
    V = np.vstack([by_dim[dim][i] for i in ids])
    V /= np.linalg.norm(V, axis=1, keepdims=True) + 1e-9
    return ids, V, {"dim": dim, "vectors": len(ids), "other_dim": other}


# ---------- решения человека ----------
def decision_labels():
    """{ключ: подпись папки, куда ВЫ положили файл «Диск/путь»} по decisions.jsonl (последнее решение; undo снимает);
    {ключ, …} решений «в карантин» и вообще всех решённых человеком ключей."""
    last = {}
    for j in _jsonl(p("decisions.jsonl")):
        if j.get("key"):
            last[j["key"]] = j
    labels, quar = {}, set()
    for k, j in last.items():
        d = j.get("decision")
        if d == "move" and j.get("to") and not j.get("rename_only") and j.get("choice") != "fix_name":
            labels[k] = j["to"].strip("/")
        elif d == "quarantine":
            quar.add(k)
    return labels, quar


def decided_keys():
    import scheduled_pass as SP
    return SP.human_keys()


def label_of(row):
    return (row.get("root") or "") + "/" + (row.get("folder") or "").strip("/")


def decision_folder(label, root):
    """Что передать решению «move»: путь внутри диска файла или «Диск/путь» для другого диска (как compare_server.place)."""
    if label.startswith(root + "/"):
        return label[len(root) + 1:]
    return label


def _junk(r):
    n = (r.get("name") or "").lower()
    return (r.get("mime") == "application/vnd.google-apps.shortcut" or n.endswith((".lnk", ".url", ".tmp")) or n.startswith("~$")
            or r.get("name") == "_О папке.txt")


def build_items(rows, ids, human_labels, quar, decided):
    """Строки индекса с эмбеддингами → элементы анализа. pending – ещё в «разобрать…», не решён человеком."""
    idx = {r["id"]: r for r in rows if r.get("id")}
    items, vec_rows = [], []
    for n, i in enumerate(ids):
        r = idx.get(i)
        if not r or _junk(r) or QUAR in (r.get("folder") or ""):
            continue
        k = r.get("key")
        if k in quar:
            continue
        label = human_labels.get(k) or label_of(r)
        pending = bool(UNSORTED.search(r.get("folder") or "")) and k not in decided
        if not pending and (k in decided and k not in human_labels or UNSORTED.search(label) or QUAR in label):
            continue  # решено без переноса или лежит во входной папке по решению – примером не служит
        items.append({"key": k, "id": i, "root": r.get("root") or "", "folder": r.get("folder") or "", "name": r.get("name") or "",
                      "md5": r.get("md5") or "", "label": label, "pending": pending, "human": k in human_labels})
        vec_rows.append(n)
    return items, vec_rows


# ---------- сам анализ ----------
def _clip(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def _file_conf(share, topsim, coh):
    """Уверенность файла в пачке 0–99: голоса папки × близость к лучшему примеру × согласованность группы."""
    sf = _clip((topsim - 0.6) / 0.3)
    cn = _clip((coh - 0.5) / 0.4)
    return int(min(99, round(float(100 * share * (0.7 + 0.3 * sf) * (0.85 + 0.3 * cn)))))


def _vote(sims, labs, ws, k):
    """(лидер, доля голосов, лучшая близость лидера, лучшие индексы лидера) по k ближайшим."""
    w, best = collections.defaultdict(float), {}
    for n, (s, l, wt) in enumerate(zip(sims, labs, ws)):
        if s <= 0:
            continue
        w[l] += (float(s) ** 4) * float(wt)
        if l not in best:
            best[l] = float(s)
    if not w:
        return None
    tot = sum(w.values()) or 1e-9
    lead = max(w, key=w.get)
    return lead, float(w[lead] / tot), float(best[lead])


def _topk(S, k):
    k = min(k, S.shape[1])
    part = np.argpartition(-S, k - 1, axis=1)[:, :k]
    rows = np.arange(S.shape[0])[:, None]
    order = np.argsort(-S[rows, part], axis=1)
    return part[rows, order]


def _is_related(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _files_word(n):
    return "файл" if n % 10 == 1 and n % 100 != 11 else "файла" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "файлов"


def _pack_id(kind, target, keys):
    return hashlib.sha1((kind + "|" + target + "|" + ",".join(sorted(keys))).encode("utf-8")).hexdigest()[:10]


def analyze(items, V, params=None, deadline=None, stop=None, rejected=frozenset(), now=None):
    """items – из build_items, V – их векторы (та же последовательность). Возвращает {"packs": [...], "stats": {...}}.
    rejected – пары (ключ, подпись папки), отклонённые раньше. deadline – unix-время; stop – функция «пора остановиться»."""
    P = dict(PARAMS)
    P.update(params or {})
    t0 = time.time()
    timed_out = [False]

    def out_of_time():
        if (deadline and time.time() >= deadline) or (stop and stop()):
            timed_out[0] = True
        return timed_out[0]

    ref = [i for i, it in enumerate(items) if not it["pending"]]
    pend = [i for i, it in enumerate(items) if it["pending"]]
    stats = {"pending": len(pend), "refs": len(ref), "unplaced": 0, "timed_out": False}
    packs = []
    if not ref:
        stats["note"] = "нет разобранных файлов с эмбеддингами: не с чем сравнивать"
        return {"packs": packs, "stats": stats}
    R = V[ref]
    ref_label = [items[i]["label"] for i in ref]
    ref_w = np.array([P["human_weight"] if items[i]["human"] else 1.0 for i in ref], dtype=np.float32)
    root_ids = {r: n for n, r in enumerate(sorted({it["root"] for it in items}))}
    ref_root = np.array([root_ids[items[i]["root"]] for i in ref])
    ref_md5 = np.array([items[i]["md5"] for i in ref])
    ref_human = [items[i]["human"] for i in ref]

    # --- 1. очередь: куда тянет каждый файл ---
    placed = collections.defaultdict(list)     # цель -> [(индекс элемента, доля, близость, примеры)]
    for c0 in range(0, len(pend), P["chunk"]):
        if out_of_time():
            break
        ch = pend[c0:c0 + P["chunk"]]
        S = V[ch] @ R.T
        S[ref_root[None, :] != np.array([root_ids[items[i]["root"]] for i in ch])[:, None]] = -1   # только свой диск
        top = _topk(S, P["k"])
        for r_i, i in enumerate(ch):
            ti = top[r_i]
            sims = S[r_i, ti]
            res = _vote(sims, [ref_label[j] for j in ti], ref_w[ti], P["k"])
            if not res:
                stats["unplaced"] += 1
                continue
            lead, share, topsim = res
            if share < P["min_share"] or topsim < P["min_sim"] or (items[i]["key"], lead) in rejected:
                stats["unplaced"] += 1
                continue
            ex = sorted((j for j in ti if ref_label[j] == lead), key=lambda j: not ref_human[j])[:3]   # ваши решения – первыми
            placed[lead].append((i, share, topsim, ex))
    for target, mem in placed.items():
        ids_ = [m[0] for m in mem]
        Vm = V[ids_]
        c = Vm.mean(0)
        c /= np.linalg.norm(c) + 1e-9
        cos = Vm @ c
        coh = float(cos.mean())
        keep = [n for n, x in enumerate(cos) if x >= coh - P["cluster_drop"]]
        if len(keep) != len(mem):
            mem = [mem[n] for n in keep]
            Vm = V[[m[0] for m in mem]]
            c = Vm.mean(0)
            c /= np.linalg.norm(c) + 1e-9
            cos = Vm @ c
            coh = float(cos.mean())
        files = []
        for (i, share, topsim, ex), cs in zip(mem, cos):
            conf = _file_conf(share, topsim, coh)
            if conf >= P["min_file_conf"]:
                it = items[i]
                files.append({"key": it["key"], "name": it["name"], "folder": it["folder"], "root": it["root"], "conf": conf,
                              "base_conf": _file_conf(share, topsim, 0.7), "sim": round(topsim, 3), "share": round(share, 2),
                              "to_centre": round(float(cs), 3), "_ex": ex})
        if len(files) < P["min_size"]:
            continue
        confs = sorted(f["conf"] for f in files)
        med = confs[len(confs) // 2]
        if med < P["min_pack_conf"]:
            continue
        exs, seen = [], set()
        for f in sorted(files, key=lambda f: -f["conf"]):
            for j in f["_ex"]:
                it = items[ref[j]]
                if it["key"] not in seen and len(exs) < 4:
                    seen.add(it["key"])
                    exs.append({"name": it["name"], "folder": it["label"], "human": it["human"]})
        for f in files:
            f.pop("_ex")
        exs.sort(key=lambda e: not e["human"])
        packs.append(_make_pack("pending", target, files, exs, coh, med, now))

    # --- 2. разобранные, но, вероятно, лежащие не там ---
    if not out_of_time():
        packs += _misplaced(items, V, ref, R, ref_label, ref_w, ref_root, ref_md5, ref_human, root_ids, P, rejected, out_of_time, now)
    stats["timed_out"] = timed_out[0]
    stats["seconds"] = round(time.time() - t0, 1)
    packs.sort(key=lambda x: (-(x["conf"] * min(x["size"], 20)), x["target"]))
    return {"packs": packs, "stats": stats}


def _misplaced(items, V, ref, R, ref_label, ref_w, ref_root, ref_md5, ref_human, root_ids, P, rejected, out_of_time, now):
    by_label = collections.defaultdict(list)
    for n, lab in enumerate(ref_label):
        by_label[lab].append(n)
    cent = {}
    cands = []                                  # (n, own, mean, std)
    for lab, ns in by_label.items():
        if len(ns) < P["min_folder"]:
            continue
        Vg = R[ns]
        tot = Vg.sum(0)
        c = tot / (np.linalg.norm(tot) + 1e-9)
        cent[lab] = c
        loo = tot[None, :] - Vg
        own = (Vg * loo).sum(1) / (np.linalg.norm(loo, axis=1) + 1e-9)
        mu, sd = float(own.mean()), float(own.std())
        for n, o in zip(ns, own):
            if not ref_human[n] and o < min(P["own_abs"], mu - P["own_z"] * sd):
                cands.append((n, float(o), mu))
    placed = collections.defaultdict(list)
    for n, own, mu in cands:
        if out_of_time():
            break
        i = ref[n]
        s = R @ V[i]
        s[n] = -1
        s[ref_root != ref_root[n]] = -1
        if ref_md5[n]:
            s[ref_md5 == ref_md5[n]] = -1
        ti = _topk(s[None, :], P["k"])[0]
        res = _vote(s[ti], [ref_label[j] for j in ti], ref_w[ti], P["k"])
        if not res:
            continue
        lead, share, topsim = res
        mine = ref_label[n]
        if (lead == mine or _is_related(lead, mine) or share < P["other_share"] or topsim < P["other_sim"]
                or (items[i]["key"], lead) in rejected or lead not in cent or UNSORTED.search(lead) or QUAR in lead):
            continue
        if float(cent[lead] @ V[i]) < own + P["gap"]:
            continue
        ex = [j for j in ti if ref_label[j] == lead][:3]
        placed[lead].append((i, share, topsim, ex, own, mu))
    packs = []
    for target, mem in placed.items():
        Vm = V[[m[0] for m in mem]]
        c = Vm.mean(0)
        c /= np.linalg.norm(c) + 1e-9
        coh = float((Vm @ c).mean()) if len(mem) > 1 else 0.7
        files = []
        for i, share, topsim, ex, own, mu in mem:
            it = items[i]
            conf = _file_conf(share, topsim, coh)
            files.append({"key": it["key"], "name": it["name"], "folder": it["folder"], "root": it["root"], "conf": conf,
                          "base_conf": _file_conf(share, topsim, 0.7), "sim": round(topsim, 3), "share": round(share, 2),
                          "own_sim": round(own, 2), "own_mean": round(mu, 2), "from": it["label"], "_ex": ex})
        confs = sorted(f["conf"] for f in files)
        med = confs[len(confs) // 2]
        if len(files) < P["min_size_misplaced"] or med < P["min_conf_misplaced"]:
            continue
        exs, seen = [], set()
        for f in files:
            for j in f["_ex"]:
                it = items[ref[j]]
                if it["key"] not in seen and len(exs) < 4:
                    seen.add(it["key"])
                    exs.append({"name": it["name"], "folder": it["label"], "human": it["human"]})
            f.pop("_ex")
        packs.append(_make_pack("misplaced", target, files, exs, coh, med, now))
    return packs


def _make_pack(kind, target, files, exs, coh, med, now=None):
    n = len(files)
    root = files[0]["root"] if files else ""
    short = target[len(root) + 1:] if target.startswith(root + "/") else target
    names = ", ".join("«%s»" % f["name"] for f in files[:3])
    human = [e for e in exs if e["human"]]
    if kind == "pending":
        title = "Перенести %d %s в «%s»" % (n, _files_word(n), short)
        if human:
            why = "Вы раньше положили в эту папку похожее: %s. В очереди ещё %d таких же по смыслу: %s%s." % (
                ", ".join("«%s»" % e["name"] for e in human[:3]), n, names, " и др." if n > 3 else "")
        else:
            why = "В этой папке уже лежат похожие файлы (%s), и в очереди ещё %d таких же по смыслу: %s%s." % (
                ", ".join("«%s»" % e["name"] for e in exs[:3]), n, names, " и др." if n > 3 else "")
        why += " Группа согласована на %d%%%s." % (round(coh * 100), (": уверенность поднята" if coh >= 0.8 else ": файлы разнородны, уверенность снижена" if coh < 0.6 else ""))
    else:
        title = "Проверить %d %s: ближе к «%s»" % (n, _files_word(n), short)
        why = ("Разобранные файлы, которые непохожи на остальное в своей папке и по смыслу ближе к «%s» (там лежат, например, %s): %s%s. "
               "Это только догадка по содержанию – посмотрите файлы." % (short, ", ".join("«%s»" % e["name"] for e in exs[:3]), names, " и др." if n > 3 else ""))
    return {"id": _pack_id(kind, target, [f["key"] for f in files]), "ts": now or now_iso(), "kind": kind, "target": target, "root": root,
            "title": title, "why": why, "conf": med, "size": n, "coherence": round(coh, 2), "files": files, "examples": exs}


# ---------- журнал решений по пачкам ----------
def state_rows():
    return list(_jsonl(p(STATE)))


def _log_state(**kw):
    kw = dict({"ts": now_iso()}, **kw)
    with open(p(STATE), "a", encoding="utf-8") as f:
        f.write(json.dumps(kw, ensure_ascii=False) + "\n")


def rejected_pairs():
    return {(k, r["target"]) for r in state_rows() if r.get("op") == "reject" for k in r.get("keys", [])}


# ---------- запуск ----------
def status():
    try:
        return json.load(open(p(STATUS), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run(deadline=None, stop_file=None, params=None, emb_dir=None, rows=None):
    """Пересчитать предложения. Возвращает {"ok", "packs", "files", "misplaced", "note", "need", "seconds"}."""
    t0 = time.time()
    rows = common.load_index() if rows is None else rows
    if not rows:
        res = {"ok": False, "need": "индекс", "note": "Нет индекса файлов (index.csv): сначала шаг 1 конвейера."}
        _write_status(res)
        return res
    try:
        ids, V, info = load_embeddings(emb_dir)
    except NoEmbeddings as e:
        res = {"ok": False, "need": "эмбеддинги", "note": str(e), "packs": 0, "files": 0}
        _write_status(res)
        return res
    labels, quar = decision_labels()
    items, vec_rows = build_items(rows, ids, labels, quar, decided_keys())
    if not items:
        res = {"ok": False, "need": "эмбеддинги", "note": "Эмбеддинги есть, но не подходят ни к одному файлу индекса: пересчитайте шаг 6.", "packs": 0, "files": 0}
        _write_status(res)
        return res
    A = analyze(items, V[vec_rows], params, deadline, (lambda: bool(stop_file and os.path.exists(stop_file))), rejected_pairs())
    packs = A["packs"]
    tmp = p(OUT + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for pk in packs:
            f.write(json.dumps(pk, ensure_ascii=False) + "\n")
    os.replace(tmp, p(OUT))
    st = A["stats"]
    no_emb = sum(1 for r in rows if UNSORTED.search(r.get("folder") or "") and r.get("id") not in set(ids) and not _junk(r))
    res = {"ok": True, "ts": now_iso(), "packs": len(packs), "files": sum(x["size"] for x in packs),
           "misplaced": sum(x["size"] for x in packs if x["kind"] == "misplaced"), "pending": st["pending"], "refs": st["refs"],
           "unplaced": st["unplaced"], "no_embeddings": no_emb, "dim": info["dim"], "vectors": info["vectors"], "seconds": round(time.time() - t0, 1),
           "timed_out": st["timed_out"], "note": ("время вышло: разобрана часть очереди" if st["timed_out"] else st.get("note", ""))}
    _write_status(res)
    return res


def _write_status(res):
    try:
        tmp = p(STATUS + ".tmp")
        json.dump(res, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, p(STATUS))
    except OSError:
        pass


# ---------- чтение для интерфейса ----------
def list_packs():
    """Пачки для вкладки «Связи»: решённые человеком файлы и отклонённые пары скрыты, пустые пачки убраны."""
    done = decided_keys()
    rej = rejected_pairs()
    out = []
    for pk in _jsonl(p(OUT)):
        files = [f for f in pk.get("files", []) if f["key"] not in done and (f["key"], pk["target"]) not in rej]
        if not files:
            continue
        pk = dict(pk, files=files, size=len(files))
        out.append(pk)
    return {"packs": out, "status": status(), "pending_total": sum(p_["size"] for p_ in out if p_["kind"] == "pending"),
            "misplaced_total": sum(p_["size"] for p_ in out if p_["kind"] == "misplaced")}


def _default_saver(items, exec_now):
    import compare_server as C
    recs = C.save_decisions(items)
    if recs and exec_now:
        C.live_apply(recs)
    return recs


def accept(pack_id, keys=None, exec_now=True, saver=None):
    """Принять пачку (или её часть: keys): решения «перенести» записываются как из таблицы разбора и, если exec_now, выполняются."""
    pk = next((x for x in list_packs()["packs"] if x["id"] == pack_id), None)
    if not pk:
        raise ValueError("такой пачки нет (возможно, её файлы уже разобраны) – обновите список")
    want = set(keys) if keys else {f["key"] for f in pk["files"]}
    files = [f for f in pk["files"] if f["key"] in want]
    if not files:
        raise ValueError("не выбрано ни одного файла")
    items = [{"key": f["key"], "decision": "move", "folder": decision_folder(pk["target"], f["root"]), "from": "group", "choice": "group",
              "edited": False} for f in files]
    recs = (saver or _default_saver)(items, exec_now)
    got = {r["key"] for r in recs if r.get("key")}
    bad = [r["key"] for r in recs if (r.get("exec") or {}).get("ok") is False]
    _log_state(op="accept", id=pack_id, kind=pk["kind"], target=pk["target"], keys=sorted(got), executed=bool(exec_now),
               failed=bad)
    return {"ok": True, "saved": len(got), "asked": len(files), "failed": bad, "executed": bool(exec_now)}


def reject(pack_id, keys=None):
    pk = next((x for x in list_packs()["packs"] if x["id"] == pack_id), None)
    if not pk:
        raise ValueError("такой пачки нет – обновите список")
    want = set(keys) if keys else {f["key"] for f in pk["files"]}
    ks = [f["key"] for f in pk["files"] if f["key"] in want]
    _log_state(op="reject", id=pack_id, kind=pk["kind"], target=pk["target"], keys=ks)
    return {"ok": True, "rejected": len(ks)}


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a.pop(0) if a and not a[0].startswith("-") else "run"
    if cmd == "run":
        mins = a[a.index("--minutes") + 1] if "--minutes" in a else None
        r = run(deadline=time.time() + float(mins) * 60 if mins else None)
        print(json.dumps(r, ensure_ascii=False))
    elif cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    else:
        sys.exit("команды: run [--minutes N], status")


if __name__ == "__main__":
    main()
