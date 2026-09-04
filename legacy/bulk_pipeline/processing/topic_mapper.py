import re
import json
from typing import List, Dict, Any, Tuple

ALLOWED_CATEGORIES = [
    "product_launch",
    "model_release",
    "funding",
    "acquisition",
    "partnership",
    "research",
    "investment",
    "company_announcement",
    "industry_news",
    "regulation",
    "other"
]

CATEGORY_PATTERNS = [
    ("model_release", [
        r"\b(new|open-source|latest|frontier|custom|proprietary)\s+(model|llm|checkpoint|architecture)\b",
        r"\b(gpt|claude|llama|gemini|mistral|deepseek|qwen|phi|gemma|grok)[-\s]?\d",
        r"\b(model release|weights|model launch|evals|benchmark|fine-tuning)\b"
    ]),
    ("product_launch", [
        r"\b(launch|launches|launched|launching)\s+(a|an|new|the)?\s*(product|feature|agent|tool|app|platform|service|copilot|assistant|sdk|api)\b",
        r"\b(unveil|unveils|unveiled|unveiling|introduce|introduces|introduced|introducing|rollout|rolls out|rolled out)\b",
        r"\b(available now|public preview|general availability|beta release)\b",
        r"\bis building\s+(an?|new)?\s*(ai agent|app|tool|platform|system)\b"
    ]),
    ("funding", [
        r"\b(raised|raises|raising|raise)\s+\$\d+(\.\d+)?\s*(million|billion|m|b)\b",
        r"\b(series [a-z]|seed round|venture capital|funding round|capital raise|valuation of \$\d+)\b",
        r"\b(secures|secured)\s+\$\d+\b",
        r"\b(funding|funded)\b"
    ]),
    ("acquisition", [
        r"\b(acquir(ed|es|ing|e|ision|isions)|bought|buyout|merger)\b"
    ]),
    ("partnership", [
        r"\b(partner(ed|ships|ship|s)?|alliance|collaborat(ed|ion|e|ive)|joint venture|integrates with)\b"
    ]),
    ("research", [
        r"\b(research paper|arxiv|study|breakthrough|researchers|scientific publication|peer-reviewed)\b"
    ]),
    ("regulation", [
        r"\b(regulat(ion|ory|ed|or|ors)|governance|policy|lawsuit|copyright|ftc|eu ai act|biden executive order|compliance)\b"
    ]),
    ("company_announcement", [
        r"\b(announc(ed|es|ing|ement)|appoint(ed|s|ment)?|hired|executive|ceo|cto|cfo|restructuring|layoffs|office open)\b"
    ]),
    ("investment", [
        r"\b(invest(ed|ment|or|ors|ing)?|backed by|stake in|capital injection)\b"
    ])
]

TAG_KEYWORDS = [
    ("AI", r"\bai\b|\bartificial intelligence\b"),
    ("Generative AI", r"\bgenerative ai\b|\bgenai\b"),
    ("LLM", r"\bllm\b|\blarge language model\b"),
    ("Machine Learning", r"\bmachine learning\b|\bml\b"),
    ("Deep Learning", r"\bdeep learning\b"),
    ("Computer Vision", r"\bcomputer vision\b|\bvision model\b"),
    ("Multimodal AI", r"\bmultimodal\b|\bvision-language\b"),
    ("AI Startup", r"\bstartup\b|\bearly-stage\b"),
    ("AI Funding", r"\bfunded\b|\braised\b|\bseries [a-z]\b|\bseed\b"),
    ("AI Model", r"\bmodel\b|\bweights\b|\bcheckpoint\b"),
    ("AI Product", r"\bproduct\b|\btool\b|\bapp\b|\bplatform\b"),
    ("AI Research", r"\bresearch\b|\bpaper\b|\barxiv\b"),
    ("AI Chips", r"\bchip\b|\bgpu\b|\bsemiconductor\b|\bnvidia\b|\bhardware\b"),
    ("Enterprise AI", r"\benterprise\b|\bcloud\b|\bbusiness\b|\bcorporate\b")
]

TOPIC_PATTERNS = [
    ("Large Language Models", r"\bllm\b|\blarge language model\b|\bgpt\b|\bclaude\b|\bgemini\b|\bllama\b"),
    ("Generative AI", r"\bgenerative ai\b|\bgenai\b|\btext-to-image\b|\btext-to-video\b"),
    ("Multimodal AI", r"\bmultimodal\b|\bvision\b|\baudio\b|\bspeech\b"),
    ("Autonomous Agents", r"\bagent\b|\bagentic\b|\bautonomous\b"),
    ("AI Chips & Hardware", r"\bgpu\b|\btpu\b|\bchip\b|\bsemiconductor\b|\bhardware\b|\bnvidia\b"),
    ("AI Safety & Alignment", r"\bsafety\b|\balignment\b|\bgovernance\b|\bethics\b|\bregulation\b"),
    ("Enterprise & Cloud AI", r"\benterprise\b|\bcloud\b|\baws\b|\bazure\b|\bgoogle cloud\b"),
    ("AI Venture Capital", r"\bventure capital\b|\bfunding\b|\bseries [a-z]\b|\bseed\b|\bvaluation\b")
]

class TopicMapper:
    @staticmethod
    def infer_category(title: str, dek: str = "", content: str = "", raw_category: str = "") -> str:
        """Determines the news category using controlled vocabulary and title-heavy precedence."""
        # Prioritize matching title and dek first
        primary_text = f"{title} {dek}".lower()
        full_text = f"{primary_text} {content} {raw_category}".lower()

        # Check primary text first
        for cat, patterns in CATEGORY_PATTERNS:
            for pat in patterns:
                if re.search(pat, primary_text, re.IGNORECASE):
                    return cat

        # Fallback check full text
        for cat, patterns in CATEGORY_PATTERNS:
            for pat in patterns:
                if re.search(pat, full_text, re.IGNORECASE):
                    return cat

        return "industry_news"

    @staticmethod
    def extract_filter_tags(title: str, dek: str = "") -> str:
        """Returns JSON formatted string of matching filter tags."""
        text = f"{title} {dek}".lower()
        tags = []
        for tag_name, pat in TAG_KEYWORDS:
            if re.search(pat, text, re.IGNORECASE):
                tags.append(tag_name)

        if not tags:
            tags = ["AI"]

        return json.dumps(tags)

    @staticmethod
    def extract_topics(title: str, dek: str = "") -> str:
        """Returns JSON formatted string of matching topic names."""
        text = f"{title} {dek}".lower()
        topics = []
        for topic_name, pat in TOPIC_PATTERNS:
            if re.search(pat, text, re.IGNORECASE):
                topics.append(topic_name)

        if not topics:
            topics = ["Artificial Intelligence"]

        return json.dumps(topics)
