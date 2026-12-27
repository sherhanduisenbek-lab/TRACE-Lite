"""Справка по счёту через Gemini. Ключ: GEMINI_API_KEY."""
import json
import os
import urllib.request

import streamlit as st


def api_key():
    try:
        return os.getenv("GEMINI_API_KEY") or st.secrets.get("GEMINI_API_KEY")
    except Exception:
        return None


def explain(info, operations, account):
    key = api_key()
    if not key:
        return None
    # в запрос уходят только посчитанные признаки, без номеров счетов и городов
    facts = [{"операция": r.transaction_id,
              "направление": "исходящая" if r.sender_account == account else "входящая",
              "сумма": float(r.amount), "время": str(r.timestamp),
              "риск": int(r.risk_score), "причины": r.reasons}
             for r in operations.head(10).itertuples()]
    prompt = ("Ты помощник аналитика банка. Напиши по-русски короткую справку (до 120 слов) "
              "по счёту, ссылаясь на номера операций. Используй только эти факты, никого "
              "не обвиняй, в конце предложи, что проверить.\n"
              f"Риск счёта: {info['risk_score']}. Операции: "
              f"{json.dumps(facts, ensure_ascii=False)}")
    model = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(request, timeout=40) as response:
        answer = json.load(response)
    return answer["candidates"][0]["content"]["parts"][0]["text"]
