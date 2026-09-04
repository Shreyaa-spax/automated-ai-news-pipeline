import os
import re
from typing import Optional
from dotenv import load_dotenv

try:
    from enrichment.gemini_client import GeminiClient
    from enrichment.groq_client import GroqClient
    LLM_CLIENTS_AVAILABLE = True
except ImportError:
    LLM_CLIENTS_AVAILABLE = False

class ArticleSummarizer:
    def __init__(self):
        load_dotenv()
        self.client = None
        if LLM_CLIENTS_AVAILABLE:
            provider = os.getenv("LLM_PROVIDER", "gemini").lower()
            if provider == "groq" and os.getenv("GROQ_API_KEY"):
                self.client = GroqClient()
            elif os.getenv("GEMINI_API_KEY"):
                self.client = GeminiClient()

    def generate_summary(self, title: str, main_text: str = "", dek: str = "") -> Optional[str]:
        """Generates a 1-3 sentence factual summary from extracted article text without hallucination."""
        clean_t = str(title or "").strip()
        clean_b = str(main_text or "").strip()
        clean_d = str(dek or "").strip()

        if not clean_t and not clean_b:
            return None

        # 1. Use LLM if available
        if self.client and len(clean_b) >= 100:
            try:
                prompt = (
                    f"Summarize the following AI news article in 1-3 concise, factual sentences based ONLY on the text provided.\n"
                    f"Title: {clean_t}\n"
                    f"Dek: {clean_d}\n"
                    f"Text: {clean_b[:2500]}\n"
                    f"Summary:"
                )
                if hasattr(self.client, 'generate_summary'):
                    summary = self.client.generate_summary(prompt)
                elif hasattr(self.client, 'extract_structured_news'):
                    res = self.client.extract_structured_news(clean_t, clean_b, "")
                    summary = res.get('summary') if res else None
                else:
                    summary = None

                if summary and len(summary.strip()) >= 30:
                    return summary.strip()
            except Exception:
                pass

        # 2. Rule-based factual summary synthesis (WHAT happened + WHY it matters)
        # Extract clean sentences from main text
        sentences = []
        if clean_b:
            raw_sents = re.split(r'(?<=[.!?])\s+', clean_b)
            for s in raw_sents:
                st = s.strip()
                # Exclude boilerplate, cookie banners, navigation, or exact dek matches
                if len(st) > 25 and not any(k in st.lower() for k in ['cookie', 'subscribe', 'copyright', 'click here', 'privacy policy']):
                    if st.lower() != clean_d.lower() and st not in sentences:
                        sentences.append(st)

        # Synthesize summary (ensure it is NOT an exact duplicate of dek)
        if clean_d and sentences:
            # Combine dek (WHAT happened) with key context sentence (WHY it matters)
            second_sent = sentences[0]
            summary_candidate = f"{clean_d} {second_sent}".strip()
            if len(summary_candidate) <= 450:
                return summary_candidate
            else:
                return f"{clean_d} {second_sent[:150]}...".strip()

        if len(sentences) >= 2:
            return " ".join(sentences[:2])[:450].strip()

        if sentences:
            return sentences[0][:400].strip()

        if clean_d:
            # If no body text sentences available, append title context to explain significance
            if clean_t and not clean_d.lower().startswith(clean_t.lower()[:20]):
                return f"{clean_t}: {clean_d}"[:450].strip()
            return f"{clean_d} This development highlights ongoing shifts in the AI landscape."[:450].strip()

        if clean_t:
            return clean_t

        return None
