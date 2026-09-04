import os
import json
import csv
import time
import pandas as pd
import yaml
from datetime import datetime
from typing import Dict, Any, List
from dotenv import load_dotenv
from tqdm import tqdm
from utils.logging_utils import setup_logger
from enrichment.gemini_client import GeminiClient
from enrichment.groq_client import GroqClient
from processing.publisher_mapper import PublisherMapper
from processing.topic_mapper import TopicMapper

class ArticleEnricher:
    def __init__(self, settings_path: str = "config/settings.yaml"):
        load_dotenv()
        with open(settings_path, 'r', encoding='utf-8') as f:
            self.settings = yaml.safe_load(f)
            
        self.scored_path = os.path.join(self.settings['paths']['scored_dir'], "top_10k_news.csv")
        self.final_dir = self.settings['paths']['final_dir']
        self.output_csv = os.path.join(self.final_dir, "AI_NEWS_FINAL_10K.csv")
        self.prisma_csv = os.path.join(self.final_dir, "news_prisma_import.csv")
        self.publishers_csv = os.path.join(self.final_dir, "publishers.csv")
        self.report_path = self.settings['paths']['report_file']
        os.makedirs(self.final_dir, exist_ok=True)

        self.logger = setup_logger("enrichment.enricher", os.path.join(self.settings['paths']['logs_dir'], "enrichment.log"))
        self.pub_mapper = PublisherMapper()
        
        provider = os.getenv("LLM_PROVIDER", "gemini").lower()
        self.client = self._init_client(provider)

    def _init_client(self, provider: str):
        if provider == "groq" and os.getenv("GROQ_API_KEY"):
            model = self.settings.get('llm', {}).get('groq_model', 'llama-3.3-70b-versatile')
            self.logger.info(f"Using Groq LLM client ({model})")
            return GroqClient(model_name=model)
        elif os.getenv("GEMINI_API_KEY"):
            model = self.settings.get('llm', {}).get('gemini_model', 'gemini-2.5-flash')
            self.logger.info(f"Using Gemini LLM client ({model})")
            return GeminiClient(model_name=model)
        else:
            self.logger.warning("No API keys found for Gemini or Groq! Mocking/Skipping LLM calls.")
            return None

    def _load_enriched_ids(self) -> set:
        if os.path.exists(self.output_csv):
            try:
                with open(self.output_csv, 'r', encoding='utf-8') as f:
                    header = f.readline().strip().split(',')
                if 'publisherId' not in header:
                    self.logger.warning("Resetting stale output CSV due to schema update.")
                    os.remove(self.output_csv)
                    return set()
                df = pd.read_csv(self.output_csv, usecols=['article_id'], dtype=str, on_bad_lines='skip')
                return set(df['article_id'].dropna())
            except Exception as e:
                self.logger.warning(f"Could not load enriched IDs cleanly: {e}")
                pass
        return set()

    def run(self, max_articles: int = None) -> pd.DataFrame:
        self.logger.info("=== STARTING STAGE 6: LLM ENRICHMENT & PRISMA MAPPING ===")
        if not os.path.exists(self.scored_path):
            self.logger.error(f"Scored data file not found at {self.scored_path}")
            return pd.DataFrame()

        df = pd.read_csv(self.scored_path, dtype=str)
        available_count = len(df)
        min_required = self.settings.get('volume_safety', {}).get('min_relevant_for_enrichment', 10000)

        if available_count < min_required and not max_articles:
            self.logger.warning("=" * 75)
            self.logger.warning(
                f"VOLUME SAFETY CHECK WARNING:\n"
                f"Only {available_count} relevant articles are available.\n"
                f"At least {min_required} are required for the final production enrichment.\n"
                f"Additional sources or scraping coverage are required before starting LLM enrichment."
            )
            self.logger.warning("=" * 75)
            self.generate_report(available_count, 0, 0)
            return pd.DataFrame()

        if max_articles:
            df = df.head(max_articles)

        total_target = len(df)
        self.logger.info(f"Target articles for enrichment: {total_target}")

        already_enriched_ids = self._load_enriched_ids()
        self.logger.info(f"Already enriched: {len(already_enriched_ids)} records. Resuming.")

        fieldnames = [
            'article_id', 'title', 'dek', 'aiSummary', 'articleUrl', 'publisherId',
            'publisher_key', 'category', 'filterTags', 'topics', 'publishedAt',
            'upvotes', 'downvotes', 'source_name', 'author', 'company', 'company_domain',
            'company_type', 'ai_relevance_score', 'company_relevance_score',
            'freshness_score', 'source_quality_score', 'final_score',
            'ingestion_source', 'scraped_at'
        ]

        file_exists = os.path.exists(self.output_csv)
        success_count = len(already_enriched_ids)
        failed_count = 0

        if len(already_enriched_ids) < total_target:
            try:
                with open(self.output_csv, 'a', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    if not file_exists:
                        writer.writeheader()

                    for _, row in tqdm(df.iterrows(), total=len(df), desc="Enriching & Mapping Articles"):
                        art_id = str(row['article_id'])
                        if art_id in already_enriched_ids:
                            continue

                        title = str(row.get('title', '') or '').strip()
                        url = str(row.get('article_url', row.get('articleUrl', '') or '')).strip()
                        content = str(row.get('raw_content', '') or '').strip()
                        dek = str(row.get('dek', row.get('description', '') or '')).strip()
                        pub_date = str(row.get('published_at', row.get('published_date', row.get('publishedAt', '') or ''))).strip()
                        src_name = str(row.get('source_name', row.get('publisher_name', '') or '')).strip()

                        # Strict Article Quality Validation
                        from processing.article_validator import ArticleValidator
                        is_valid, reason = ArticleValidator.is_valid_article(title, url, content, dek)
                        if not is_valid:
                            self.logger.warning(f"Rejecting invalid article during enrichment {url}: {reason}")
                            continue

                        # Resolve publisher
                        pkey, pname, pdomain = self.pub_mapper.resolve(src_name, url)

                        # Infer Prisma topic fields
                        category = TopicMapper.infer_category(title, dek, content)
                        filter_tags = TopicMapper.extract_filter_tags(title, dek)
                        topics = TopicMapper.extract_topics(title, dek)

                        extracted = None
                        if self.client:
                            extracted = self.client.extract_structured_news(title, content, url)

                        if not extracted:
                            failed_count += 1
                            ai_summary = dek if dek and len(dek) >= 30 else title
                            extracted = {
                                'company': None,
                                'company_domain': None,
                                'company_type': 'Other',
                                'summary': ai_summary
                            }
                        else:
                            success_count += 1
                            ai_summary = extracted.get('summary') or dek or title

                        record = {
                            'article_id': art_id,
                            'title': title,
                            'dek': dek,
                            'aiSummary': ai_summary,
                            'articleUrl': url,
                            'publisherId': pkey,
                            'publisher_key': pkey,
                            'category': category,
                            'filterTags': filter_tags,
                            'topics': topics,
                            'publishedAt': pub_date,
                            'upvotes': 0,
                            'downvotes': 0,
                            'source_name': pname,
                            'author': str(row.get('author', '') or ''),
                            'company': extracted.get('company'),
                            'company_domain': extracted.get('company_domain'),
                            'company_type': extracted.get('company_type'),
                            'ai_relevance_score': row.get('ai_relevance_score'),
                            'company_relevance_score': row.get('company_relevance_score'),
                            'freshness_score': row.get('freshness_score'),
                            'source_quality_score': row.get('source_quality_score'),
                            'final_score': row.get('final_score'),
                            'ingestion_source': str(row.get('ingestion_source', 'rss')),
                            'scraped_at': str(row.get('scraped_at', '') or '')
                        }

                        writer.writerow(record)
                        f.flush()
                        already_enriched_ids.add(art_id)
            except PermissionError:
                self.logger.warning(f"File handle locked for {self.output_csv}. Proceeding with existing records.")

        self.logger.info(f"Enrichment & Prisma Mapping complete. Enriched: {success_count}, Failed LLM: {failed_count}")
        
        # Export Publishers dataset
        self.pub_mapper.export_publishers_csv(self.publishers_csv)
        self.logger.info(f"Exported publishers dataset to {self.publishers_csv}")

        # Export strict Prisma import CSV
        final_df = pd.read_csv(self.output_csv, dtype=str, on_bad_lines='skip')
        self._export_prisma_csv(final_df, self.prisma_csv)
        self.logger.info(f"Exported strict Prisma CSV to {self.prisma_csv}")

        # Export styled Excel file
        output_xlsx = os.path.join(self.final_dir, "AI_NEWS_FINAL_10K.xlsx")
        try:
            self._export_styled_excel(final_df, output_xlsx)
            self.logger.info(f"Exported styled Excel file to {output_xlsx}")
        except Exception as e:
            self.logger.warning(f"Could not export Excel file: {e}")

        self.generate_report(total_target, success_count, failed_count)
        return final_df

    def _export_prisma_csv(self, df: pd.DataFrame, filepath: str):
        """Exports dataset matching the exact Prisma News model fields with robust column resolution and ArticleValidator filtering."""
        from processing.article_validator import ArticleValidator

        records = []
        for _, row in df.iterrows():
            title = str(row.get('title', '') or '').strip()
            url = str(row.get('articleUrl', row.get('article_url', '') or '')).strip()
            dek = str(row.get('dek', row.get('description', row.get('summary', '') or ''))).strip()
            summary = str(row.get('aiSummary', row.get('summary', dek or title))).strip()
            pub_date = str(row.get('publishedAt', row.get('published_at', row.get('published_date', '') or ''))).strip()
            src_name = str(row.get('source_name', row.get('publisher_name', '') or '')).strip()

            # Strict Article Quality Validation
            is_valid, _ = ArticleValidator.is_valid_article(title, url, summary, dek)
            if not is_valid:
                continue

            pkey, pname, pdomain = self.pub_mapper.resolve(src_name, url)

            category = str(row.get('category', '') or '').strip()
            if not category or category == 'nan':
                category = TopicMapper.infer_category(title, dek, summary)

            filter_tags = str(row.get('filterTags', '') or '').strip()
            if not filter_tags or filter_tags == 'nan':
                filter_tags = TopicMapper.extract_filter_tags(title, dek)

            topics = str(row.get('topics', '') or '').strip()
            if not topics or topics == 'nan':
                topics = TopicMapper.extract_topics(title, dek)

            records.append({
                'title': title,
                'dek': dek,
                'aiSummary': summary,
                'articleUrl': url,
                'publisherId': '', # Unresolved DB CUID; mapped via publisher_domain during DB import
                'category': category,
                'filterTags': filter_tags,
                'topics': topics,
                'publishedAt': pub_date,
                'upvotes': 0,
                'downvotes': 0,
                'publisher_key': pkey,
                'publisher_domain': pdomain
            })

        out_df = pd.DataFrame(records)
        out_df.to_csv(filepath, index=False, encoding='utf-8')

    def _export_styled_excel(self, df: pd.DataFrame, filepath: str):
        """Exports dataframe to Excel with a top Summary/KPI header block and formatted table."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "AI News Articles"
        ws.views.sheetView[0].showGridLines = True

        total_articles = len(df)
        today_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

        # Summary KPI Banner Row 1
        ws.cell(row=1, column=1, value="TOTAL ARTICLES").font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        ws.cell(row=1, column=1).fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        ws.cell(row=1, column=1).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=1, column=2, value=total_articles).font = Font(name="Calibri", size=14, bold=True, color="002060")
        ws.cell(row=1, column=2).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        ws.cell(row=1, column=2).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=1, column=3, value="DATASET TYPE").font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        ws.cell(row=1, column=3).fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        ws.cell(row=1, column=3).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=1, column=4, value="AI Company & Product News (Prisma Aligned)").font = Font(name="Calibri", size=11, bold=True, color="1F4E78")
        ws.cell(row=1, column=4).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        ws.cell(row=1, column=4).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=1, column=5, value="GENERATED AT").font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        ws.cell(row=1, column=5).fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        ws.cell(row=1, column=5).alignment = Alignment(horizontal="center", vertical="center")

        ws.cell(row=1, column=6, value=today_str).font = Font(name="Calibri", size=11, color="1F4E78")
        ws.cell(row=1, column=6).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        ws.cell(row=1, column=6).alignment = Alignment(horizontal="center", vertical="center")

        # Table Headers Row 3
        headers = list(df.columns)
        header_fill = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )

        for col_num, header_title in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col_num, value=header_title)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        # Data Rows Row 4+
        alt_fill = PatternFill(start_color="F2F4F8", end_color="F2F4F8", fill_type="solid")
        data_font = Font(name="Calibri", size=10)

        for row_idx, row_data in enumerate(df.values, 4):
            use_alt = (row_idx % 2 == 0)
            for col_idx, val in enumerate(row_data, 1):
                val_str = "" if pd.isna(val) else str(val)
                cell = ws.cell(row=row_idx, column=col_idx, value=val_str)
                cell.font = data_font
                cell.border = thin_border
                if use_alt:
                    cell.fill = alt_fill

        ws.freeze_panes = "A4"

        for col in ws.columns:
            col_letter = get_column_letter(col[0].column)
            max_len = 0
            for cell in col:
                val = str(cell.value or '')
                if len(val) > max_len:
                    max_len = len(val)
            ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 50)

        wb.save(filepath)

    def generate_report(self, total_target: int, success: int, failed: int):
        """Generates pipeline report JSON summary."""
        raw_file = self.settings['paths'].get('all_raw_file', os.path.join(self.settings['paths']['raw_dir'], "all_articles.csv"))
        if not os.path.exists(raw_file):
            raw_file = os.path.join(self.settings['paths']['raw_dir'], "raw_news.csv")

        raw_df = pd.read_csv(raw_file, dtype=str) if os.path.exists(raw_file) else pd.DataFrame()
        total_raw = len(raw_df)

        by_source = {"website": 0, "rss": 0, "news_api": 0}
        if not raw_df.empty and 'ingestion_source' in raw_df.columns:
            counts = raw_df['ingestion_source'].value_counts().to_dict()
            for k, v in counts.items():
                if k in by_source:
                    by_source[k] = v

        clean_cnt = len(pd.read_csv(os.path.join(self.settings['paths']['cleaned_dir'], "clean_news.csv"))) if os.path.exists(os.path.join(self.settings['paths']['cleaned_dir'], "clean_news.csv")) else 0
        dedup_cnt = len(pd.read_csv(os.path.join(self.settings['paths']['deduplicated_dir'], "deduplicated_news.csv"))) if os.path.exists(os.path.join(self.settings['paths']['deduplicated_dir'], "deduplicated_news.csv")) else 0
        scored_cnt = len(pd.read_csv(os.path.join(self.settings['paths']['scored_dir'], "top_10k_news.csv"))) if os.path.exists(os.path.join(self.settings['paths']['scored_dir'], "top_10k_news.csv")) else 0

        report = {
            "ingestion_sources": by_source,
            "total_raw_articles": total_raw,
            "cleaned_articles": clean_cnt,
            "deduplicated_articles": dedup_cnt,
            "top_scored_selected": scored_cnt,
            "enrichment": {
                "target": total_target,
                "successful": success,
                "failed": failed
            }
        }
        with open(self.report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2)
        self.logger.info(f"Pipeline quality report saved to {self.report_path}")
