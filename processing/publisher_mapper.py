import os
import re
import pandas as pd
from typing import Dict, Any, Tuple
from utils.url_utils import extract_domain

KNOWN_PUBLISHERS = {
    "techcrunch": {
        "name": "TechCrunch",
        "domain": "techcrunch.com",
        "website": "https://techcrunch.com",
        "match_patterns": [r"techcrunch"]
    },
    "openai": {
        "name": "OpenAI",
        "domain": "openai.com",
        "website": "https://openai.com",
        "match_patterns": [r"openai"]
    },
    "google": {
        "name": "Google AI",
        "domain": "blog.google",
        "website": "https://blog.google",
        "match_patterns": [r"google_ai", r"google\s*ai", r"blog\.google"]
    },
    "google-deepmind": {
        "name": "Google DeepMind",
        "domain": "deepmind.google",
        "website": "https://deepmind.google",
        "match_patterns": [r"deepmind"]
    },
    "microsoft": {
        "name": "Microsoft",
        "domain": "microsoft.com",
        "website": "https://blogs.microsoft.com",
        "match_patterns": [r"microsoft"]
    },
    "meta": {
        "name": "Meta AI",
        "domain": "ai.meta.com",
        "website": "https://ai.meta.com",
        "match_patterns": [r"meta"]
    },
    "nvidia": {
        "name": "NVIDIA",
        "domain": "blogs.nvidia.com",
        "website": "https://blogs.nvidia.com",
        "match_patterns": [r"nvidia"]
    },
    "aws": {
        "name": "AWS Machine Learning",
        "domain": "aws.amazon.com",
        "website": "https://aws.amazon.com/blogs/machine-learning/",
        "match_patterns": [r"aws"]
    },
    "huggingface": {
        "name": "Hugging Face",
        "domain": "huggingface.co",
        "website": "https://huggingface.co",
        "match_patterns": [r"hugging\s*face", r"huggingface"]
    },
    "anthropic": {
        "name": "Anthropic",
        "domain": "anthropic.com",
        "website": "https://www.anthropic.com",
        "match_patterns": [r"anthropic"]
    },
    "perplexity": {
        "name": "Perplexity AI",
        "domain": "perplexity.ai",
        "website": "https://www.perplexity.ai",
        "match_patterns": [r"perplexity"]
    },
    "mistral": {
        "name": "Mistral AI",
        "domain": "mistral.ai",
        "website": "https://mistral.ai",
        "match_patterns": [r"mistral"]
    },
    "cohere": {
        "name": "Cohere",
        "domain": "cohere.com",
        "website": "https://cohere.com",
        "match_patterns": [r"cohere"]
    },
    "apple": {
        "name": "Apple Machine Learning",
        "domain": "machinelearning.apple.com",
        "website": "https://machinelearning.apple.com",
        "match_patterns": [r"apple"]
    },
    "mit-tech-review": {
        "name": "MIT Technology Review",
        "domain": "technologyreview.com",
        "website": "https://www.technologyreview.com",
        "match_patterns": [r"technologyreview", r"mit_tech_review"]
    },
    "wired": {
        "name": "Wired",
        "domain": "wired.com",
        "website": "https://www.wired.com",
        "match_patterns": [r"wired"]
    },
    "venturebeat": {
        "name": "VentureBeat",
        "domain": "venturebeat.com",
        "website": "https://venturebeat.com",
        "match_patterns": [r"venturebeat"]
    },
    "arstechnica": {
        "name": "Ars Technica",
        "domain": "arstechnica.com",
        "website": "https://arstechnica.com",
        "match_patterns": [r"arstechnica", r"ars\s*technica"]
    },
    "ieee-spectrum": {
        "name": "IEEE Spectrum",
        "domain": "spectrum.ieee.org",
        "website": "https://spectrum.ieee.org",
        "match_patterns": [r"ieeespectrum", r"ieee"]
    },
    "the-decoder": {
        "name": "The Decoder",
        "domain": "the-decoder.com",
        "website": "https://the-decoder.com",
        "match_patterns": [r"decoder"]
    },
    "siliconangle": {
        "name": "SiliconANGLE",
        "domain": "siliconangle.com",
        "website": "https://siliconangle.com",
        "match_patterns": [r"siliconangle"]
    },
    "theresanaiforthat": {
        "name": "There's An AI For That",
        "domain": "theresanaiforthat.com",
        "website": "https://theresanaiforthat.com",
        "match_patterns": [r"theresanaiforthat"]
    },
    "arxiv": {
        "name": "arXiv",
        "domain": "arxiv.org",
        "website": "https://arxiv.org",
        "match_patterns": [r"arxiv"]
    },
    "stanford-hai": {
        "name": "Stanford HAI",
        "domain": "hai.stanford.edu",
        "website": "https://hai.stanford.edu",
        "match_patterns": [r"stanford"]
    },
    "bair": {
        "name": "Berkeley AI Research",
        "domain": "bair.berkeley.edu",
        "website": "https://bair.berkeley.edu",
        "match_patterns": [r"bair", r"berkeley"]
    }
}

import threading

class PublisherMapper:
    def __init__(self):
        self.publishers = dict(KNOWN_PUBLISHERS)
        self.lock = threading.Lock()

    def resolve(self, source_name: str, article_url: str = "") -> Tuple[str, str, str]:
        """Resolves source_name or article_url to (publisher_key, name, domain) safely across threads."""
        src_clean = str(source_name or "").strip().lower()
        domain = extract_domain(article_url or "").lower()

        # Check known regex matches against source_name or domain safely using list snapshot
        with self.lock:
            pub_items = list(self.publishers.items())

        for pkey, info in pub_items:
            for pat in info['match_patterns']:
                if re.search(pat, src_clean, re.IGNORECASE) or (domain and re.search(pat, domain, re.IGNORECASE)):
                    return pkey, info['name'], info['domain']

        # Fallback to domain if available
        if domain:
            pkey = re.sub(r'[^a-z0-9]+', '-', domain.replace('www.', '')).strip('-')
            name = domain.replace('www.', '').capitalize()
            with self.lock:
                if pkey not in self.publishers:
                    self.publishers[pkey] = {
                        "name": name,
                        "domain": domain,
                        "website": f"https://{domain}",
                        "match_patterns": [pkey]
                    }
            return pkey, name, domain

        # Final default fallback
        pkey = re.sub(r'[^a-z0-9]+', '-', src_clean).strip('-') or 'unknown-publisher'
        name = source_name.strip() if source_name else 'Unknown Publisher'
        return pkey, name, 'unknown.com'

    def export_publishers_csv(self, filepath: str = "data/final/publishers.csv"):
        """Exports publisher dataset to CSV."""
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        records = []
        for pkey, info in self.publishers.items():
            records.append({
                'publisher_key': pkey,
                'name': info['name'],
                'domain': info['domain'],
                'website': info['website']
            })
        df = pd.DataFrame(records)
        df.to_csv(filepath, index=False, encoding='utf-8')
        return df
