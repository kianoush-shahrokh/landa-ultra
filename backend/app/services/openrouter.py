import os
import json
import re
from pathlib import Path
from dotenv import load_dotenv
import httpx
from fastapi import HTTPException
from json_repair import repair_json

BASE_DIR = Path(__file__).resolve().parent.parent.parent
env_path = BASE_DIR / ".env"
load_dotenv(dotenv_path=env_path, override=True)


class OpenRouterService:
    def __init__(self):
        self.api_key = os.getenv("OPENROUTER_API_KEY")
        if not self.api_key and env_path.exists():
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("OPENROUTER_API_KEY="):
                        self.api_key = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                        break

        if not self.api_key:
            raise ValueError("کلید OPENROUTER_API_KEY در فایل .env یافت نشد.")

        self.url = "https://openrouter.ai/api/v1/chat/completions"
        self.proxy_url = "http://127.0.0.1:12334"

    def _extract_json(self, raw_text: str) -> dict:
        if not raw_text or not raw_text.strip():
            raise ValueError("پاسخ مدل خالی است.")

        cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

        try:
            return json.loads(repair_json(cleaned))
        except Exception:
            start_idx = cleaned.find("{")
            if start_idx != -1:
                return json.loads(repair_json(cleaned[start_idx:]))

        raise ValueError(f"ساختار معتبر JSON یافت نشد: {cleaned[:120]}")

    async def chat_completion_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1000
    ) -> dict:
        model_name = os.getenv("DEFAULT_MODEL", "google/gemini-2.0-flash-exp:free").strip()

        # فقط ۲ پیام مستقیم بدون کانتکست یا متن‌های اضافی
        payload = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt.strip()},
                {"role": "user", "content": user_prompt.strip()}
            ],
            "temperature": temperature,
            "max_tokens": max_tokens
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://127.0.0.1:8000"
        }

        timeout = httpx.Timeout(90.0, connect=25.0)

        try:
            async with httpx.AsyncClient(proxy=self.proxy_url, timeout=timeout, verify=False) as client:
                response = await client.post(self.url, json=payload, headers=headers)

            if response.status_code == 200:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                return self._extract_json(content)

            err_text = response.text
            raise HTTPException(status_code=response.status_code, detail=err_text)

        except httpx.RequestError as exc:
            raise HTTPException(status_code=504, detail=f"خطای ارتباط با اوپن‌روتر: {str(exc)}")


openrouter_service = OpenRouterService()