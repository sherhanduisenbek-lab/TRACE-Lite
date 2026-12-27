import io

import streamlit as st

import ai
import graph
import risk

PAGES = ["Обзор", "Транзакции", "Анализ рисков", "Граф связей"]
NAMES = {"transaction_id": "Операция", "timestamp": "Дата и время",
         "sender_account": "Отправитель", "receiver_account": "Получатель",
         "amount": "Сумма, ₸", "channel": "Канал", "city": "Город",
         "sender_account_age_days": "Возраст счёта, дн.", "risk_score": "Риск",
         "level": "Уровень", "reasons": "Причины", "account": "Счёт",
         "suspicious": "Подозрительных", "operations": "Операций"}

st.set_page_config(page_title="TRACE Lite", page_icon="🔎", layout="wide")


@st.cache_data
def process(content):
    df, chains = risk.analyze(risk.load(io.BytesIO(content)))
    return df, chains, risk.accounts(df)


def show(data):
    st.dataframe(data.rename(columns=NAMES), hide_index=True, width="stretch")


def open_graph(account):
    st.session_state.page = "Граф связей"
    st.session_state.account = account


def csv_bytes(data):
    return data.rename(columns=NAMES).to_csv(index=False).encode("utf-8-sig")


st.sidebar.title("TRACE Lite")
page = st.sidebar.radio("Навигация", PAGES, key="page")
file = st.sidebar.file_uploader("Загрузить transactions.csv", type="csv")
st.sidebar.caption("Оценка риска подсказывает, что проверить. Это не обвинение: "
                   "решение принимает аналитик.")

st.title("🔎 TRACE Lite")
st.caption("Follow the money. Reveal the network. Protect the people.")
if file is None:
    st.info("Загрузите CSV с транзакциями в меню слева.")
    st.stop()
try:
    df, chains, table = process(file.getvalue())
except ValueError as error:
    st.error(str(error))
    st.stop()

marked = st.session_state.setdefault("marked", set())
st.sidebar.download_button("Скачать results.csv", risk.results_csv(df),
                           "results.csv", "text/csv")
st.header(page)

if page == "Обзор":
    a, b, c, d = st.columns(4)
    a.metric("Транзакции", len(df))
    b.metric("Счета", len(table))
    c.metric("Общая сумма", risk.money(df["amount"].sum()))
    d.metric("Высокий риск", int((df["risk_score"] >= 70).sum()))
    st.subheader("С чего начать проверку")
    show(table.head(10))
    st.subheader("Операции по дням")
    st.bar_chart(df.groupby(df["timestamp"].dt.date).size(), y_label="Операций")

elif page == "Транзакции":
    query = st.text_input("Поиск по номеру операции или счёта").strip()
    city = st.selectbox("Город", ["Все города"] + sorted(df["city"].unique()))
    view = df[risk.COLUMNS]
    if query:
        found = view[["transaction_id", "sender_account", "receiver_account"]].apply(
            lambda col: col.str.contains(query, case=False, regex=False))
        view = view[found.any(axis=1)]
    if city != "Все города":
        view = view[view["city"] == city]
    st.write(f"Найдено операций: {len(view)}")
    show(view)

elif page == "Анализ рисков":
    operations, by_account, queue = st.tabs(["Операции", "Счета", "На проверке"])
    with operations:
        levels = st.multiselect("Уровень риска", ["высокий", "средний", "низкий"],
                                default=["высокий", "средний"])
        view = df[df["level"].isin(levels)].sort_values("risk_score", ascending=False)
        show(view[["transaction_id", "risk_score", "level", "reasons", "timestamp",
                   "sender_account", "receiver_account", "amount"]])
        if len(view):
            chosen = st.selectbox("Разобрать операцию", view["transaction_id"])
            row = view[view["transaction_id"] == chosen].iloc[0]
            st.write(f"**Риск {row.risk_score} из 100, уровень {row.level}.** "
                     f"{row.sender_account} → {row.receiver_account}, {risk.money(row.amount)}")
            for reason in row.reasons.split("; "):
                st.write(f"- {reason}")
            left, middle, right = st.columns(3)
            if left.button("Отметить для проверки", type="primary"):
                marked.add(chosen)
                st.toast("Операция отмечена для проверки")
            middle.button("Связи отправителя", on_click=open_graph, args=(row.sender_account,))
            right.button("Связи получателя", on_click=open_graph, args=(row.receiver_account,))
    with by_account:
        show(table)
    with queue:
        chosen_rows = df[df["transaction_id"].isin(marked)]
        if chosen_rows.empty:
            st.info("Пока пусто. Отметьте операцию на вкладке «Операции».")
        else:
            show(chosen_rows)
            st.download_button("Скачать список", csv_bytes(chosen_rows), "review.csv")

else:
    options = list(table["account"])
    if st.session_state.get("account") not in options:
        st.session_state.pop("account", None)
    account = st.selectbox("Счёт (сначала самые рискованные)", options, key="account")
    steps = st.radio("Шагов от счёта", [1, 2], horizontal=True)
    own_chains = [c for c in chains
                  if account in set(c["sender_account"]) | set(c["receiver_account"])]
    chain = None
    if own_chains:
        labels = [" → ".join([c.iloc[0].sender_account, *c["receiver_account"]])
                  + f" ({c.iloc[0].transaction_id})" for c in own_chains]
        chain = own_chains[labels.index(st.selectbox("Цепочка посредников", labels))]
    else:
        st.caption("У этого счёта цепочки посредников не найдены.")
    info = table.set_index("account").loc[account]
    st.write(f"**Риск счёта: {info.risk_score} из 100, уровень {info.level}.** {info.reasons}")
    figure = graph.draw(df, table, account, steps, chain)
    st.plotly_chart(figure)
    st.caption("Цвет: синий — низкий риск, оранжевый — средний, красный — высокий. "
               "Чёрный контур — выбранный счёт, красные стрелки — цепочка. "
               "Показано не больше 40 соседей.")
    if chain is not None:
        show(chain[["transaction_id", "timestamp", "sender_account",
                    "receiver_account", "amount"]])

    history = df[(df["sender_account"] == account) | (df["receiver_account"] == account)]
    history = history.sort_values("risk_score", ascending=False)
    left, middle, right = st.columns(3)
    left.download_button("Скачать отчёт по счёту", csv_bytes(history), f"{account}.csv")
    middle.download_button("Скачать граф", figure.to_html(include_plotlyjs="cdn"),
                           f"{account}_graph.html")
    if right.button("Объяснить этот счёт (ИИ)"):
        try:
            with st.spinner("Готовлю справку"):
                text = ai.explain(info, history, account)
            if text:
                st.info("Черновик ИИ, проверьте перед использованием.\n\n" + text)
            else:
                st.warning("Добавьте GEMINI_API_KEY в .streamlit/secrets.toml")
        except Exception as error:
            st.error(f"Не удалось получить ответ ИИ: {error}")
