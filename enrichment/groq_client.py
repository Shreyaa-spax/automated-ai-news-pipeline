import os
from typing import Dict, Any, Optional
from groq import Groq
from enrichment.llm_client import BaseLLMClient, EXTRACTION_PROMPT

class GroqClient(BaseLLMClient):
    def __init__(self, api_key: str = None, model_name: str = "llama-3.3-70b-versatile"):
        self.api_key = api_key or os.getenv("GROQ_API_KEY")
        if not self.api_key:
            raise ValueError("GROQ_API_KEY environment variable is not set!")
        
        self.client = Groq(api_key=self.api_key)
        self.model_name = model_name

    def extract_structured_news(self, title: str, content: str, url: str) -> Optional[Dict[str, Any]]:
        prompt = EXTRACTION_PROMPT.format(
            title=title,
            url=url,
            content=content[:3000]
        )
        try:
            chat_completion = self.client.chat.completions.create(
                messages=[
                    {"role": "user", "content": prompt}
                ],
                model=self.model_name,
                response_format={"type": "json_object"},
                temperature=0.1,
            )
            raw = chat_completion.choices[0].message.content
            return self.validate_and_clean_json(raw)
        except Exception:
            return None
