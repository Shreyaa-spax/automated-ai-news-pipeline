import argparse
import sys

def main():
    parser = argparse.ArgumentParser(description="Automated Daily AI/Business News Pipeline CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # Primary Live Daily Pipeline Command (Default)
    daily_parser = subparsers.add_parser("daily", help="Run automated Daily AI/Business News Pipeline (selects top 20-30 stories)")
    daily_parser.add_argument("--test", action="store_true", help="Run in test mode with small source subset")
    daily_parser.add_argument("--dry-run", action="store_true", help="Run full pipeline and Pydantic validation without database write")
    daily_parser.add_argument("--config", type=str, default="config/news_settings.yaml", help="Path to news settings configuration")

    # Legacy Commands (Lazy Loaded)
    subparsers.add_parser("check-health", help="[Legacy] Run source health check")
    
    scrape_parser = subparsers.add_parser("scrape", help="[Legacy] Bulk web/RSS scraping")
    scrape_parser.add_argument("--limit-sources", type=int)
    scrape_parser.add_argument("--limit-pages", type=int)
    scrape_parser.add_argument("--limit-articles", type=int)

    complete_parser = subparsers.add_parser("complete-dataset", help="[Legacy] Run dataset completion pipeline")
    complete_parser.add_argument("--limit-records", type=int)
    complete_parser.add_argument("--batch-size", type=int, default=100)
    complete_parser.add_argument("--workers", type=int, default=10)

    convert_parser = subparsers.add_parser("convert-schema", help="[Legacy] Convert historical dataset into PostgreSQL News schema")
    convert_parser.add_argument("--limit-records", type=int)

    args = parser.parse_args()

    # If no command provided, default to daily help or daily pipeline
    if not args.command:
        print("No command specified. Defaulting to: python main.py daily --test")
        from news.daily_pipeline import DailyNewsPipeline
        pipeline = DailyNewsPipeline(is_test_mode=True, is_dry_run=True)
        pipeline.run()
        return

    if args.command == "daily":
        from news.daily_pipeline import DailyNewsPipeline
        pipeline = DailyNewsPipeline(config_path=args.config, is_test_mode=args.test, is_dry_run=args.dry_run)
        pipeline.run()


    elif args.command == "check-health":
        from legacy.bulk_pipeline.scraper.health_checker import SourceHealthChecker
        checker = SourceHealthChecker()
        checker.run()

    elif args.command == "scrape":
        from legacy.bulk_pipeline.scraper.scraper_runner import ScraperRunner
        from legacy.bulk_pipeline.ingestion.consolidator import DataConsolidator
        runner = ScraperRunner()
        runner.run(limit_sources=args.limit_sources, limit_pages=args.limit_pages, limit_articles=args.limit_articles)
        consolidator = DataConsolidator()
        consolidator.run()

    elif args.command == "complete-dataset":
        from legacy.bulk_pipeline.processing.dataset_completer import DatasetCompleter
        completer = DatasetCompleter(batch_size=args.batch_size, max_workers=args.workers)
        completer.run(max_records=args.limit_records)

    elif args.command == "convert-schema":
        from legacy.bulk_pipeline.processing.news_schema_converter import NewsSchemaConverter
        converter = NewsSchemaConverter()
        converter.run(max_records=args.limit_records)

if __name__ == "__main__":
    main()
