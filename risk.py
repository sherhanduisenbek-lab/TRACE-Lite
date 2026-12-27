"""Правила риска. Запуск `python risk.py transactions.csv` создаёт results.csv."""
import sys

import pandas as pd

COLUMNS = ["transaction_id", "timestamp", "sender_account", "receiver_account",
           "amount", "channel", "city", "sender_account_age_days"]


def load(source):
    try:
        df = pd.read_csv(source, encoding="utf-8-sig")
    except Exception as error:
        raise ValueError(f"Не удалось прочитать CSV: {error}")
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError("В файле нет колонок: " + ", ".join(missing))
    if df.empty:
        raise ValueError("В файле нет ни одной операции.")
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    for col in ("amount", "sender_account_age_days"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    bad = df[COLUMNS].isna().any(axis=1) | (df["amount"] <= 0)
    if bad.any():
        lines = ", ".join(str(i + 2) for i in df.index[bad][:5])
        raise ValueError(f"Пустые или неверные значения в строках: {lines}")
    if df["transaction_id"].duplicated().any():
        raise ValueError("Номера операций (transaction_id) повторяются.")
    return df.sort_values("timestamp").reset_index(drop=True)


def level(score):
    return "высокий" if score >= 70 else "средний" if score >= 40 else "низкий"


def money(value):
    return f"{value:,.0f} ₸".replace(",", " ")


def analyze(df):
    rows = df.to_dict("records")
    hits = [{} for _ in rows]
    big = max(df["amount"].quantile(0.85), 30000)
    medium = df["amount"].median()
    minutes = lambda n: pd.Timedelta(minutes=n)

    def add(i, rule, points, text):
        if points > hits[i].get(rule, (0, ""))[0]:
            hits[i][rule] = (points, text)

    by_sender, by_receiver = {}, {}
    for i, r in enumerate(rows):
        by_sender.setdefault(r["sender_account"], []).append(i)
        by_receiver.setdefault(r["receiver_account"], []).append(i)

    for own in by_sender.values():
        series = [own[0]]
        for i in own[1:] + [None]:
            if i is not None and rows[i]["timestamp"] - rows[series[-1]]["timestamp"] <= minutes(10):
                series.append(i)
                continue
            if len(series) >= 4:
                first = rows[series[0]]["timestamp"]
                span = (rows[series[-1]]["timestamp"] - first).seconds // 60
                for j in series:
                    add(j, "burst", 55, f"Серия из {len(series)} переводов за {span} мин")
                    if first.hour < 6:
                        add(j, "night", 20, f"Серия переводов ночью, в {rows[j]['timestamp']:%H:%M}")
            series = [i]

    links = []
    for i, r in enumerate(rows):
        sender, receiver = r["sender_account"], r["receiver_account"]
        amount, time = r["amount"], r["timestamp"]
        own = by_sender[sender]
        before = [j for j in own if j < i]
        is_big = amount >= big
        new_receiver = all(rows[j]["receiver_account"] != receiver for j in before)

        others = [rows[j]["amount"] for j in own if j != i]
        if len(others) >= 3 and amount >= 30000:
            ratio = amount / pd.Series(others).median()
            if ratio >= 5:
                add(i, "ratio", 40 if ratio >= 8 else 30,
                    f"Сумма в {ratio:.0f} раз выше обычной для счёта")
        if time.hour < 6 and is_big:
            add(i, "night", 20, f"Крупный перевод ночью, в {time:%H:%M}")
        if new_receiver and is_big and before:
            add(i, "new", 15, "Крупный перевод новому получателю")
        if r["sender_account_age_days"] < 30 and is_big:
            add(i, "young", 20,
                f"Счёту всего {r['sender_account_age_days']:.0f} дн., а сумма крупная")

        near = lambda v: any(t * 0.96 <= v < t for t in (50000, 100000, 500000, 1000000))
        if near(amount):
            series = [j for j in own if near(rows[j]["amount"])
                      and time <= rows[j]["timestamp"] <= time + minutes(1440)]
            add(i, "near", 25, "Сумма чуть ниже круглого порога")
            if len(series) >= 3:
                for j in series:
                    add(j, "near", 70, f"Переводов чуть ниже порога за сутки: {len(series)}")

        window = [j for j in by_receiver[receiver]
                  if time <= rows[j]["timestamp"] <= time + minutes(1440)
                  and rows[j]["amount"] >= medium]
        people = {rows[j]["sender_account"] for j in window}
        if len(people) >= 5:
            for j in window:
                add(j, "fan", 70, f"Получатель за сутки собрал деньги от {len(people)} счетов")

        # транзит: деньги пришли и в течение часа ушли дальше
        if is_big:
            incoming = [j for j in by_receiver.get(sender, [])
                        if time - minutes(60) <= rows[j]["timestamp"] < time]
            matched = [j for j in incoming if 0.7 <= amount / rows[j]["amount"] <= 1.05][-1:]
            total = sum(rows[j]["amount"] for j in incoming)
            if not matched and incoming and 0.7 <= amount / total <= 1.05:
                matched = incoming
            for j in matched:
                wait = (time - rows[j]["timestamp"]).seconds // 60
                add(i, "transit", 70, f"Отправил дальше полученные деньги через {wait} мин")
                add(j, "transit", 70, f"Получатель переслал деньги дальше через {wait} мин")
                links.append((j, i))

        # свой признак 1: деньги по кругу возвращаются отправителю
        if is_big:
            stack = [[i]]
            while stack:
                path = stack.pop()
                tail = rows[path[-1]]
                for j in by_sender.get(tail["receiver_account"], []):
                    step = rows[j]
                    if not (tail["timestamp"] < step["timestamp"] <= time + minutes(2880)
                            and 0.7 <= step["amount"] / tail["amount"] <= 1.05):
                        continue
                    if step["receiver_account"] == sender:
                        for k in path + [j]:
                            add(k, "cycle", 70,
                                f"Деньги прошли по кругу и вернулись на {sender}")
                    elif len(path) < 3:
                        stack.append(path + [j])

    # свой признак 2: сумму раздробили на части и снова собрали на одном счёте
    for i, r in enumerate(rows):
        if r["amount"] < big:
            continue
        parts = [j for j in by_sender.get(r["receiver_account"], [])
                 if minutes(0) < rows[j]["timestamp"] - r["timestamp"] <= minutes(60)
                 and rows[j]["amount"] < 0.7 * r["amount"]]
        if len(parts) < 2 or not 0.7 <= sum(rows[j]["amount"] for j in parts) / r["amount"] <= 1.05:
            continue
        add(i, "split", 70, f"Получатель сразу раздробил сумму на {len(parts)} перевода")
        for j in parts:
            add(j, "split", 70, "Часть крупной суммы, раздробленной сразу после получения")
            links.append((i, j))
        onward = {}
        for j in parts:
            for k in by_sender.get(rows[j]["receiver_account"], []):
                if minutes(0) < rows[k]["timestamp"] - rows[j]["timestamp"] <= minutes(60):
                    onward.setdefault(rows[k]["receiver_account"], []).append((j, k))
        for target, pairs in onward.items():
            if len(pairs) >= 2:
                for k in [i] + [x for pair in pairs for x in pair]:
                    add(k, "gather", 70, f"Сумму раздробили и снова собрали на {target}")

    # свой признак 3: собрал деньги от многих и вывел крупной суммой
    collectors = {rows[i]["receiver_account"]: rows[i]["timestamp"]
                  for i, found in enumerate(hits) if "fan" in found}
    for account, since in collectors.items():
        for i in by_sender.get(account, []):
            if rows[i]["amount"] >= big and rows[i]["timestamp"] > since:
                add(i, "cashout", 70, "Собрал деньги от многих счетов и отправил одной суммой")
                links.extend((j, i) for j in by_receiver[account] if "fan" in hits[j])

    # защита от ложной тревоги: плановые выплаты (например, зарплата)
    for account, own in by_sender.items():
        group = df.loc[own]
        if (account not in by_receiver and len(own) >= 10
                and group["timestamp"].dt.date.nunique() == 1
                and group["timestamp"].dt.hour.between(9, 17).all()
                and group["sender_account_age_days"].min() >= 365
                and group["receiver_account"].nunique() == len(own)):
            for i in own:
                hits[i] = {"payroll": (20, f"Похоже на плановую выплату: {len(own)} "
                                           "получателей за один день, проверка не срочная")}

    scores, reasons = [], []
    for found in hits:
        ordered = sorted(found.values(), reverse=True)
        scores.append(min(100, sum(p for p, _ in ordered)))
        reasons.append("; ".join(t for _, t in ordered[:3]) or "Признаки риска не найдены")
    result = df.assign(risk_score=scores, level=[level(s) for s in scores], reasons=reasons)
    return result, find_chains(result, links)


def find_chains(df, links):
    following = {}
    for first, second in links:
        following.setdefault(first, []).append(second)
    targets = {second for _, second in links}
    chains = []

    def walk(path):
        options = [j for j in following.get(path[-1], []) if j not in path]
        if not options or len(path) >= 6:
            chains.append(df.loc[path])
        else:
            for j in options:
                walk(path + [j])

    for start in following:
        if start not in targets and len(chains) < 100:
            walk([start])
    return sorted(chains, key=lambda c: (len(c), c["amount"].sum()), reverse=True)


def accounts(df):
    table = []
    for account in sorted(set(df["sender_account"]) | set(df["receiver_account"])):
        own = df[(df["sender_account"] == account) | (df["receiver_account"] == account)]
        top = own.loc[own["risk_score"].idxmax()]
        risky = int((own["risk_score"] >= 70).sum())
        score = min(100, int(top["risk_score"]) + 5 * max(0, risky - 1))
        table.append({"account": account, "risk_score": score, "level": level(score),
                      "suspicious": risky, "operations": len(own), "reasons": top["reasons"]})
    return pd.DataFrame(table).sort_values(["risk_score", "suspicious"], ascending=False)


def results_csv(df):
    ordered = df.sort_values("transaction_id")[["transaction_id", "risk_score"]]
    return ordered.to_csv(index=False)


if __name__ == "__main__":
    scored, _ = analyze(load(sys.argv[1] if len(sys.argv) > 1 else "transactions.csv"))
    with open("results.csv", "w", encoding="utf-8", newline="") as file:
        file.write(results_csv(scored))
    print(f"Готово. Подозрительных операций: {(scored.risk_score >= 70).sum()}")
