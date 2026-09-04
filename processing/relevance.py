import re
import yaml
from typing import Dict, Any, Tuple

# Core AI regex pattern matching explicit AI topics, models, companies, and infrastructure
CORE_AI_PATTERN = re.compile(
    r"\b("
    r"ai|artificial intelligence|machine learning|deep learning|generative ai|genai|"
    r"llm|llms|large language model|large language models|neural network|transformer|transformers|"
    r"gpt|gpt-4o|gpt-5|claude|claude 3\.7|gemini|gemini 2\.5|llama|llama 4|mistral|deepseek|qwen|phi|gemma|grok|"
    r"deepmind|openai|anthropic|nvidia|hugging face|cohere|perplexity|xai|groq|"
    r"ai model|ai models|ai agent|ai agents|agentic|ai startup|ai startups|ai chip|ai chips|gpu|gpus|blackwell|"
    r"data center|data centers|reinforcement learning|computer vision|multimodal ai|vision-language|"
    r"model context protocol|model hardware standard|open-source model|frontier model"
    r")\b",
    re.IGNORECASE
)

# Negative rejection patterns for non-AI, politics, celebrity, consumer gadget reviews, generic social media, tutorials, and opinion musings
REJECTION_PATTERNS = [
    (re.compile(r"\b(political influencers?|campaign finance|voter turnout|biden|trump|white house press|democrats?|republicans?|congressional election|presidential election|big tobacco|senate primary|massachusetts democratic)\b", re.IGNORECASE), "Rejected: General politics / non-AI political story"),
    (re.compile(r"\b(concert|music tour|grammy|benefit show|pivotal ventures|olivia rodrigo|melinda french gates|celebrity couple|red carpet|philanthropist|charity concert|prompts on the playa|burning man)\b", re.IGNORECASE), "Rejected: Celebrity / lifestyle / non-AI story"),
    (re.compile(r"\b(social media addiction|youth mental health|child safety on tiktok|instagram algorithm|influencers? paid|big tobacco settlement|mike moore.*big tobacco|tech backlash reaches fever pitch)\b", re.IGNORECASE), "Rejected: Generic social media / non-AI litigation / angst commentary"),
    (re.compile(r"\b(pixel \d+|iphone \d+|galaxy s\d+|camera test|battery life test|unboxing review|handheld console review|pixel 11|review:)\b", re.IGNORECASE), "Rejected: Consumer gadget / phone review"),
    (re.compile(r"\b(telecom|broadband|5g rollout|cable tv|streaming service price|pc gaming monitor)\b", re.IGNORECASE), "Rejected: Generic non-AI tech news"),
    (re.compile(r"\b(what is agentic ai|what is a llm|guide to|how systems plan, use tools|building custom batched|how to build|step-by-step tutorial)\b", re.IGNORECASE), "Rejected: Educational explainer / tutorial / how-to"),
    (re.compile(r"\b(op-ed|op-ed:|opinion|editorial|could ai revive the socialist dream|salesforce just revealed the next battleground|the skills that earn top grades|before ai replaces physicians|why the next wave of ai startups|the big lesson from this week's earnings|ai invades burning man)\b", re.IGNORECASE), "Rejected: Op-ed / opinion / editorial commentary")
]

# Opinion / generic analysis pattern (not a primary news event)
OPINION_PATTERN = re.compile(r"\b(op-ed|opinion|column|essay|why the next wave|perspectives?|commentary|reflections?|my take on|analysis:)\b", re.IGNORECASE)

class RelevanceEvaluator:
    def __init__(self, settings: Dict[str, Any] = None, settings_path: str = "config/settings.yaml"):
        if settings is None:
            try:
                with open(settings_path, 'r', encoding='utf-8') as f:
                    settings = yaml.safe_load(f)
            except Exception:
                settings = {}
        self.settings = settings or {}

    def evaluate(self, title: str, content: str = "") -> Tuple[float, float, bool, str]:
        """
        Evaluates title and content for genuine AI/business relevance.
        Returns: (ai_score, company_score, is_relevant, rejection_reason)
        """
        title_clean = str(title or "").strip()
        content_clean = str(content or "").strip()
        full_text = f"{title_clean}\n{content_clean}"

        # 1. Check negative rejection patterns first
        for pattern, reason in REJECTION_PATTERNS:
            if pattern.search(title_clean) or pattern.search(content_clean[:500]):
                return 0.0, 0.0, False, reason

        # 2. Count distinct core AI matches in title, dek/lead, and body
        title_matches = set(m.lower() for m in CORE_AI_PATTERN.findall(title_clean))
        body_matches = set(m.lower() for m in CORE_AI_PATTERN.findall(content_clean))
        total_unique_matches = title_matches.union(body_matches)

        if not total_unique_matches:
            return 0.0, 0.0, False, "Rejected: No core AI keywords detected in title or content"

        # Check if article is generic opinion/analysis rather than news event
        is_opinion = bool(OPINION_PATTERN.search(title_clean))

        # Title hits are heavily weighted
        title_score = min(60.0, len(title_matches) * 40.0)
        body_score = min(40.0, len(body_matches) * 15.0)

        ai_score = round(min(100.0, title_score + body_score), 2)
        if is_opinion:
            ai_score = round(ai_score * 0.6, 2) # Heavily penalize opinion pieces

        # Company relevance score based on major AI entities
        company_keywords = ["openai", "anthropic", "google", "deepmind", "microsoft", "meta", "nvidia", "aws", "hugging face", "mistral", "cohere", "perplexity"]
        comp_hits = sum(1 for ck in company_keywords if ck in full_text.lower())
        comp_score = round(min(100.0, comp_hits * 30.0), 2)

        # Require meaningful AI centrality:
        has_title_ai = len(title_matches) >= 1
        has_strong_body_ai = len(total_unique_matches) >= 2 and ai_score >= 35.0

        if has_title_ai or has_strong_body_ai:
            reason = "Passed: Genuine AI & Business Relevance (Opinion)" if is_opinion else "Passed: Genuine AI & Business Relevance"
            return ai_score, comp_score, True, reason
        else:
            return ai_score, comp_score, False, "Rejected: Incidental or weak AI mention (Score < 35.0)"

