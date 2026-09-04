import os
from typing import Dict, Any, Optional
from google import genai
from enrichment.llm_client import BaseLLMClient, EXTRACTION_PROMPT

class GeminiClient(BaseLLMClient):
    def __init__(self, api_key: str = None, model_name: str = "gemini-2.5-flash"):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable is not set!")
        
        self.client = genai.Client(api_key=self.api_key)
        self.model_name = model_name

    def extract_structured_news(self, title: str, content: str, url: str) -> Optional[Dict[str, Any]]:
        prompt = EXTRACTION_PROMPT.format(
            title=title,
            url=url,
            content=content[:3000] # Truncate long content to save tokens
        )
        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config={
                    'response_mime_type': 'application/json',
                    'temperature': 0.1,
                }
            )
            return self.validate_and_clean_json(response.text)
        except Exception as e:
            # Handle rate limits or errors gracefully
            return None
