import os
import json
import time
import pandas as pd
from typing import Dict, Any, List, Set
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

from utils.logging_utils import setup_logger
from utils.url_utils import normalize_url, extract_domain
from utils.text_utils import clean_title, parse_date
from ingestion.fast_fetcher import FastArticleFetcher
from processing.deep_extractor import DeepArticleExtractor
from processing.article_validator import ArticleValidator
from processing.company_extractor import CompanyExtractor
from processing.topic_mapper import TopicMapper
from processing.publisher_mapper import PublisherMapper
from enrichment.summarizer import ArticleSummarizer

class DatasetCompleter:
    def __init__(self,
                 input_path: str = "data/input/AI_NEWS_6200.jsonl",
                 checkpoint_dir: str = "data/checkpoints",
                 final_dir: str = "data/final",
                 batch_size: int = 100,
                 max_workers: int = 20):
        self.input_path = input_path
        self.checkpoint_dir = checkpoint_dir
        self.final_dir = final_dir
        self.batch_size = batch_size
        self.max_workers = max_workers

        os.makedirs(self.checkpoint_dir, exist_ok=True)
        os.makedirs(self.final_dir, exist_ok=True)

        self.logger = setup_logger("processing.dataset_completer")
        self.fetcher = FastArticleFetcher(timeout=12, max_retries=2)
        self.pub_mapper = PublisherMapper()
        self.summarizer = ArticleSummarizer()

    def _load_completed_ids(self) -> Tuple[Set[str], List[Dict[str, Any]]]:
        """Loads completed records from existing checkpoint files."""
        completed_ids = set()
        completed_records = []

        checkpoint_files = sorted([
            os.path.join(self.checkpoint_dir, f)
            for f in os.listdir(self.checkpoint_dir)
            if f.startswith("batch_") and f.endswith(".jsonl")
        ])

        for cfile in checkpoint_files:
            try:
                with open(cfile, 'r', encoding='utf-8') as f:
                    for line in f:
                        if line.strip():
                            rec = json.loads(line)
                            art_id = str(rec.get('article_id', ''))
                            if art_id:
                                completed_ids.add(art_id)
                                completed_records.append(rec)
            except Exception as e:
                self.logger.warning(f"Error loading checkpoint file {cfile}: {e}")

        self.logger.info(f"Loaded {len(completed_ids)} completed records from {len(checkpoint_files)} checkpoint files.")
        return completed_ids, completed_records

    def process_record(self, raw_record: Dict[str, Any]) -> Dict[str, Any]:
        """Processes a single article record through fetching, deep extraction, validation, and enrichment."""
        art_id = str(raw_record.get('article_id', ''))
        url = str(raw_record.get('articleUrl', raw_record.get('article_url', '')) or '').strip()

        # 1. Fetch webpage content
        fetch_res = self.fetcher.fetch_url(url)
        html = fetch_res.get("html_content", "")
        final_url = fetch_res.get("final_url", url)

        # 2. Extract article data
        extracted = DeepArticleExtractor.extract_article_data(html, final_url)

        # 3. Resolve Title
        title = extracted.get("title") or raw_record.get("title")
        title = str(title or "").strip()

        # 4. Resolve Dek / Description
        dek = raw_record.get("dek") if (raw_record.get("dek") and str(raw_record.get("dek")) != "nan") else None
        if not dek or len(str(dek)) < 15:
            dek = extracted.get("dek")

        # 5. Resolve Author
        author = raw_record.get("author") if (raw_record.get("author") and str(raw_record.get("author")) not in ("nan", "None")) else None
        if not author:
            author = extracted.get("author")

        # 6. Resolve Publication Date
        pub_at = raw_record.get("publishedAt") or raw_record.get("published_at") or raw_record.get("published_date")
        if not pub_at or str(pub_at) == "nan":
            pub_at = extracted.get("publishedAt")
        pub_at = parse_date(str(pub_at or ""))

        # 7. Quality & Bot Validation
        main_text = extracted.get("main_text") or ""
        is_valid, reason = ArticleValidator.is_valid_article(title, final_url, main_text, dek or "")

        verification_status = "verified"
        if not is_valid:
            if "bot_protection" in reason or "cookie_consent" in reason:
                verification_status = "rejected"
            elif not fetch_res["success"]:
                verification_status = "unverified"
            else:
                verification_status = "partially_verified"

        # 8. Identify Primary Company & Verified Domain
        comp_name, comp_domain, comp_type = CompanyExtractor.identify_primary_company(title, dek or "", main_text)
        if not comp_name:
            # Fallback to existing if valid
            existing_comp = raw_record.get("company")
            if existing_comp and str(existing_comp) != "nan":
                comp_name = str(existing_comp)
                comp_domain = str(raw_record.get("company_domain") or "") or None
                comp_type = str(raw_record.get("company_type") or "Other")

        # 9. Publisher Mapping
        src_name = str(raw_record.get("source_name", extracted.get("publisher_name") or "") or "").strip()
        pkey, pname, pdomain = self.pub_mapper.resolve(src_name, final_url)

        # 10. Categorization & Topics
        category = raw_record.get("category")
        if not category or str(category) in ("nan", "AI Company News", "other"):
            category = TopicMapper.infer_category(title, dek or "", main_text)

        filter_tags = TopicMapper.extract_filter_tags(title, dek or "")
        topics = TopicMapper.extract_topics(title, dek or "")

        # 11. AI Summary Generation
        ai_summary = raw_record.get("aiSummary")
        if not ai_summary or str(ai_summary) == "nan" or len(str(ai_summary)) < 30:
            if verification_status != "rejected" and (main_text or dek):
                ai_summary = self.summarizer.generate_summary(title, main_text, dek or "")
            else:
                ai_summary = dek or title

        # 12. Calculate Scores
        ai_rel = 100.0 if any(k in f"{title} {main_text}".lower() for k in ['ai', 'gpt', 'llm', 'model']) else 75.0
        comp_rel = 100.0 if comp_name else 40.0
        freshness = 90.0
        source_q = 80.0 if pkey in ['techcrunch', 'openai', 'mit-tech-review', 'wired', 'arstechnica'] else 65.0
        final_score = round(0.40 * ai_rel + 0.25 * comp_rel + 0.20 * freshness + 0.15 * source_q, 1)

        # Construct final completed record
        completed_record = {
            "article_id": art_id,
            "title": title,
            "dek": dek,
            "aiSummary": ai_summary,
            "articleUrl": final_url,
            "publisherId": "", # Unresolved DB CUID; mapped during DB import via publisher_domain
            "publisher_key": pkey,
            "publisher_domain": pdomain,
            "source_name": pname,
            "category": str(category),
            "filterTags": filter_tags,
            "topics": topics,
            "publishedAt": pub_at,
            "author": author,
            "company": comp_name,
            "company_domain": comp_domain,
            "company_type": comp_type or "Other",
            "upvotes": 0,
            "downvotes": 0,
            "ai_relevance_score": ai_rel,
            "company_relevance_score": comp_rel,
            "freshness_score": freshness,
            "source_quality_score": source_q,
            "final_score": final_score,
            "verification_status": verification_status,
            "verification_reason": reason,
            "http_status": fetch_res["status_code"],
            "scraped_at": raw_record.get("scraped_at") or fetch_res["fetched_at"]
        }

        return completed_record

    def _load_input_records(self) -> List[Dict[str, Any]]:
        """Loads records supporting both JSON array (.json) and JSON Lines (.jsonl) formats."""
        path = self.input_path
        if not os.path.exists(path):
            alt_json = os.path.join(os.path.dirname(path), "AI_NEWS_6200.json")
            alt_jsonl = os.path.join(os.path.dirname(path), "AI_NEWS_6200.jsonl")
            if os.path.exists(alt_json):
                path = alt_json
            elif os.path.exists(alt_jsonl):
                path = alt_jsonl

        records = []
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if content.startswith('['):
                records = json.loads(content)
            else:
                for line in content.splitlines():
                    if line.strip():
                        records.append(json.loads(line))
        return records

    def run(self, max_records: Optional[int] = None) -> List[Dict[str, Any]]:
        self.logger.info("=== STARTING AUTOMATED DATASET COMPLETION PIPELINE ===")

        # Load input dataset
        raw_records = self._load_input_records()

        total_input = len(raw_records)
        self.logger.info(f"Total input records in dataset: {total_input}")

        if max_records:
            raw_records = raw_records[:max_records]
            self.logger.info(f"Limiting execution to first {max_records} records.")

        completed_ids, all_completed = self._load_completed_ids()

        pending_records = [r for r in raw_records if str(r.get('article_id', '')) not in completed_ids]
        self.logger.info(f"Pending records to process: {len(pending_records)}")

        if not pending_records:
            self.logger.info("All records already processed in checkpoints! Exporting final outputs.")
            return self._export_final_outputs(all_completed, raw_records)

        # Process pending records in batches of 100
        batch_count = (len(pending_records) + self.batch_size - 1) // self.batch_size

        for b_idx in range(batch_count):
            batch_chunk = pending_records[b_idx * self.batch_size : (b_idx + 1) * self.batch_size]
            batch_num = (len(completed_ids) // self.batch_size) + b_idx + 1
            ckpt_path = os.path.join(self.checkpoint_dir, f"batch_{batch_num:04d}.jsonl")

            self.logger.info(f"--- Processing Batch {batch_num}/{batch_count} ({len(batch_chunk)} records) ---")

            batch_completed = []
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                future_to_rec = {executor.submit(self.process_record, rec): rec for rec in batch_chunk}
                for future in tqdm(as_completed(future_to_rec), total=len(batch_chunk), desc=f"Batch {batch_num}"):
                    try:
                        res = future.result()
                        batch_completed.append(res)
                        completed_ids.add(res['article_id'])
                    except Exception as e:
                        self.logger.error(f"Error processing record: {e}")

            # Save batch checkpoint
            with open(ckpt_path, 'w', encoding='utf-8') as f:
                for rec in batch_completed:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

            all_completed.extend(batch_completed)
            self.logger.info(f"Checkpoint saved: {ckpt_path} ({len(batch_completed)} records)")

        return self._export_final_outputs(all_completed, raw_records)

    def _export_final_outputs(self, completed_records: List[Dict[str, Any]], raw_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        self.logger.info("=== GENERATING FINAL OUTPUTS AND REPORTS ===")

        # Load records from all checkpoint files to guarantee 100% complete aggregation
        all_ckpt_records = list(completed_records)
        checkpoint_files = sorted([
            os.path.join(self.checkpoint_dir, f)
            for f in os.listdir(self.checkpoint_dir)
            if f.startswith("batch_") and f.endswith(".jsonl")
        ])

        for cfile in checkpoint_files:
            try:
                with open(cfile, 'r', encoding='utf-8') as f:
                    for line in f:
                        if line.strip():
                            all_ckpt_records.append(json.loads(line))
            except Exception:
                pass

        # Deduplicate completed_records by article_id
        unique_records = {}
        for r in all_ckpt_records:
            art_id = str(r.get('article_id', ''))
            if art_id:
                unique_records[art_id] = r
        final_records = list(unique_records.values())

        out_jsonl = os.path.join(self.final_dir, "AI_NEWS_6200_COMPLETED.jsonl")
        out_csv = os.path.join(self.final_dir, "AI_NEWS_6200_COMPLETED.csv")
        report_path = os.path.join(self.final_dir, "AI_NEWS_6200_VERIFICATION_REPORT.json")

        # Save JSONL
        with open(out_jsonl, 'w', encoding='utf-8') as f:
            for rec in final_records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.logger.info(f"Saved completed JSONL to {out_jsonl}")

        # Save CSV
        df = pd.DataFrame(final_records)
        df.to_csv(out_csv, index=False, encoding='utf-8')
        self.logger.info(f"Saved completed CSV to {out_csv}")

        # Generate Verification & Field Completion Report
        self._generate_report(raw_records, final_records, report_path)
        return final_records

    def _generate_report(self, raw_records: List[Dict[str, Any]], final_records: List[Dict[str, Any]], report_path: str):
        total_input = len(raw_records)
        total_processed = len(final_records)

        valid_articles = sum(1 for r in final_records if r.get('verification_status') == 'verified')
        rejected_articles = sum(1 for r in final_records if r.get('verification_status') == 'rejected')
        unverified_articles = sum(1 for r in final_records if r.get('verification_status') == 'unverified')
        partially_verified = sum(1 for r in final_records if r.get('verification_status') == 'partially_verified')

        bot_pages = sum(1 for r in final_records if "bot_protection" in str(r.get('verification_reason', '')))
        cookie_pages = sum(1 for r in final_records if "cookie_consent" in str(r.get('verification_reason', '')))
        error_404_pages = sum(1 for r in final_records if r.get('http_status') in (404, 410))

        seen_urls = set()
        duplicate_urls = 0
        for r in final_records:
            u = r.get('articleUrl')
            if u in seen_urls:
                duplicate_urls += 1
            else:
                seen_urls.add(u)

        # Field Completion Comparison: BEFORE vs AFTER
        fields_to_check = [
            "title", "dek", "aiSummary", "author", "company",
            "company_domain", "category", "topics", "filterTags", "publishedAt"
        ]

        def count_valid(records, field):
            cnt = 0
            for r in records:
                val = r.get(field)
                if val is not None and str(val).strip() not in ("nan", "None", "", "[]", "{}"):
                    cnt += 1
            return cnt

        field_completion = {}
        for f in fields_to_check:
            before_cnt = count_valid(raw_records, f)
            after_cnt = count_valid(final_records, f)
            pct = round((after_cnt / total_processed * 100), 1) if total_processed else 0
            field_completion[f] = {
                "before": before_cnt,
                "after": after_cnt,
                "completion_percentage": f"{pct}%"
            }

        report = {
            "dataset_summary": {
                "total_input_records": total_input,
                "total_processed_records": total_processed,
                "valid_articles": valid_articles,
                "partially_verified_articles": partially_verified,
                "unverified_articles": unverified_articles,
                "rejected_articles": rejected_articles,
                "bot_pages_detected": bot_pages,
                "cookie_pages_detected": cookie_pages,
                "error_404_pages": error_404_pages,
                "duplicate_urls": duplicate_urls
            },
            "field_completion_before_vs_after": field_completion
        }

        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2)

        self.logger.info(f"Verification and Field Completion Report saved to {report_path}")
