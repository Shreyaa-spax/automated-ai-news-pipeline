import json
import re
from typing import Dict, Any, Optional, Tuple
from bs4 import BeautifulSoup
import trafilatura
from utils.text_utils import clean_title, clean_html, parse_date, normalize_whitespace

class DeepArticleExtractor:
    @staticmethod
    def extract_article_data(html_content: str, url: str) -> Dict[str, Any]:
        """Extracts structured metadata and main body text from HTML with fallback priorities."""
        if not html_content or len(html_content) < 50:
            return {
                "title": None,
                "author": None,
                "publishedAt": None,
                "dek": None,
                "main_text": None,
                "canonical_url": url,
                "publisher_name": None
            }

        soup = BeautifulSoup(html_content, 'html.parser')

        title = None
        author = None
        published_at = None
        date_source = None
        dek = None
        publisher_name = None
        canonical_url = url

        # 0. Canonical URL
        canon_tag = soup.find('link', rel='canonical')
        if canon_tag and canon_tag.get('href'):
            canon_href = str(canon_tag['href']).strip()
            if canon_href.startswith('http'):
                canonical_url = canon_href

        # 1. JSON-LD Structured Metadata (Priority 1)
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                raw_txt = script.string or script.text or ''
                if not raw_txt.strip():
                    continue
                data = json.loads(raw_txt)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    # Check graph
                    graph_items = item.get('@graph', [item]) if isinstance(item.get('@graph'), list) else [item]
                    for node in graph_items:
                        if not isinstance(node, dict):
                            continue
                        ntype = str(node.get('@type', ''))
                        if ntype in ('NewsArticle', 'Article', 'BlogPosting', 'WebPage'):
                            # Title / Headline
                            if not title and node.get('headline'):
                                title = clean_title(node['headline'])
                            # Description / Dek
                            if not dek and node.get('description'):
                                dek = clean_html(str(node['description']))
                            # Date Published
                            if not published_at and node.get('datePublished'):
                                parsed_d = parse_date(str(node['datePublished']))
                                if parsed_d:
                                    published_at = parsed_d
                                    date_source = "jsonld"
                            # Author
                            if not author and node.get('author'):
                                auth_val = node['author']
                                if isinstance(auth_val, dict) and auth_val.get('name'):
                                    author = str(auth_val['name']).strip()
                                elif isinstance(auth_val, list) and auth_val and isinstance(auth_val[0], dict) and auth_val[0].get('name'):
                                    author = str(auth_val[0]['name']).strip()
                                elif isinstance(auth_val, str):
                                    author = auth_val.strip()
                            # Publisher
                            if not publisher_name and node.get('publisher'):
                                pub_val = node['publisher']
                                if isinstance(pub_val, dict) and pub_val.get('name'):
                                    publisher_name = str(pub_val['name']).strip()
            except Exception:
                pass

        # 2. OpenGraph & Meta Tags (Priority 2)
        if not title:
            og_title = soup.find('meta', property='og:title') or soup.find('meta', attrs={'name': 'title'})
            if og_title and og_title.get('content'):
                title = clean_title(og_title['content'])

        if not dek:
            og_desc = soup.find('meta', property='og:description') or soup.find('meta', attrs={'name': 'description'})
            if og_desc and og_desc.get('content'):
                dek = clean_html(og_desc['content'])

        if not author:
            meta_auth = (
                soup.find('meta', attrs={'name': 'author'}) or
                soup.find('meta', property='article:author') or
                soup.find('meta', attrs={'name': 'byl'})
            )
            if meta_auth and meta_auth.get('content'):
                auth_str = str(meta_auth['content']).strip()
                if not auth_str.startswith('http') and len(auth_str) < 80:
                    author = auth_str

        if not published_at:
            meta_date = (
                soup.find('meta', property='article:published_time') or
                soup.find('meta', attrs={'name': 'pubdate'}) or
                soup.find('meta', attrs={'name': 'publishdate'}) or
                soup.find('meta', attrs={'name': 'dc.date.issued'})
            )
            if meta_date and meta_date.get('content'):
                parsed_d = parse_date(meta_date['content'])
                if parsed_d:
                    published_at = parsed_d
                    date_source = "html_meta"

        # 3. Visible HTML Tags & Byline (Priority 3)
        if not title:
            h1 = soup.find('h1')
            if h1 and h1.text:
                title = clean_title(h1.text)
            elif soup.title and soup.title.text:
                title = clean_title(soup.title.text)

        if not published_at:
            time_tag = soup.find('time')
            if time_tag:
                dt_val = time_tag.get('datetime') or time_tag.text
                if dt_val:
                    parsed_d = parse_date(str(dt_val))
                    if parsed_d:
                        published_at = parsed_d
                        date_source = "html_time"

        if not author:
            byline = soup.find(class_=re.compile(r'byline|author-name|author', re.I))
            if byline and byline.text:
                byline_txt = normalize_whitespace(byline.text)
                if len(byline_txt) < 60 and not any(w in byline_txt.lower() for w in ['subscribe', 'share', 'comment', 'privacy']):
                    byline_txt = re.sub(r'^(by|written by)\s+', '', byline_txt, flags=re.I).strip()
                    if byline_txt:
                        author = byline_txt

        # 4. Trafilatura Main Body Text Extraction (Priority 4)
        main_text = trafilatura.extract(html_content, include_comments=False, include_tables=False)
        if not main_text or len(main_text) < 80:
            # Fallback to paragraph extraction
            article_elem = soup.find('article') or soup.find('main') or soup.body
            if article_elem:
                paragraphs = [p.text.strip() for p in article_elem.find_all('p') if len(p.text.strip()) > 30]
                main_text = "\n\n".join(paragraphs) if paragraphs else ""

        # Trafilatura metadata fallbacks if still missing
        if not title or not author or not published_at:
            try:
                traf_meta = trafilatura.extract_metadata(html_content)
                if traf_meta:
                    if not title and traf_meta.title:
                        title = clean_title(traf_meta.title)
                    if not author and traf_meta.author and len(traf_meta.author) < 80:
                        author = str(traf_meta.author).strip()
                    if not published_at and traf_meta.date:
                        parsed_d = parse_date(traf_meta.date)
                        if parsed_d:
                            published_at = parsed_d
                            date_source = "trafilatura"
                    if not dek and traf_meta.description:
                        dek = clean_html(traf_meta.description)
            except Exception:
                pass

        # Cleanup dek if it equals title
        if dek and title and dek.strip().lower() == title.strip().lower():
            dek = None

        return {
            "title": title,
            "author": author if author and len(author) > 1 else None,
            "publishedAt": published_at,
            "date_source": date_source,
            "dek": dek if dek and len(dek) >= 15 else None,
            "main_text": main_text if main_text and len(main_text) >= 50 else None,
            "canonical_url": canonical_url,
            "publisher_name": publisher_name
        }

