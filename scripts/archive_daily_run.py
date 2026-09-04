import os
import sys
import shutil
import json
from datetime import datetime, timezone

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

from utils.logging_utils import setup_logger

def archive_daily_run():
    logger = setup_logger("scripts.archive_daily_run")
    
    # 1. Determine base directories
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    daily_final_dir = os.path.join(base_dir, "data", "daily", "final")
    clusters_dir = os.path.join(base_dir, "data", "daily", "clusters")
    historical_base = os.path.join(base_dir, "data", "historical")

    # 2. Extract date from daily_report.json if present, else use today's UTC date
    report_file = os.path.join(daily_final_dir, "daily_report.json")
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    
    if os.path.exists(report_file):
        try:
            with open(report_file, 'r', encoding='utf-8') as f:
                rep_data = json.load(f)
                run_ts = rep_data.get("run_timestamp")
                if run_ts:
                    date_str = run_ts.split("T")[0]
        except Exception as e:
            logger.warning(f"Could not parse run_timestamp from report: {e}")

    archive_target_dir = os.path.join(historical_base, date_str)
    os.makedirs(archive_target_dir, exist_ok=True)
    logger.info(f"=== ARCHIVING DAILY RUN TO: {archive_target_dir} ===")

    # 3. Define target files to archive
    files_to_archive = [
        ("selected_stories.json", [os.path.join(daily_final_dir, "selected_stories.json")]),
        ("selected_stories.csv", [os.path.join(daily_final_dir, "selected_stories.csv")]),
        ("selection_audit.json", [os.path.join(daily_final_dir, "selection_audit.json")]),
        ("rejected_audit.json", [os.path.join(daily_final_dir, "rejected_audit.json")]),
        ("validation_report.json", [os.path.join(daily_final_dir, "validation_report.json")]),
        ("daily_report.json", [os.path.join(daily_final_dir, "daily_report.json")]),
        ("database_ingestion_preview.json", [os.path.join(daily_final_dir, "database_ingestion_preview.json")]),
        ("database_ingestion_report.json", [os.path.join(daily_final_dir, "database_ingestion_report.json")]),
        ("event_clusters.json", [
            os.path.join(daily_final_dir, "event_clusters.json"),
            os.path.join(clusters_dir, "event_clusters.json")
        ])
    ]

    archived_count = 0
    for file_name, candidates in files_to_archive:
        copied = False
        for src_path in candidates:
            if os.path.exists(src_path):
                dest_path = os.path.join(archive_target_dir, file_name)
                shutil.copy2(src_path, dest_path)
                logger.info(f"Archived: {file_name} -> {dest_path}")
                copied = True
                archived_count += 1
                break
        if not copied:
            logger.warning(f"File not found to archive: {file_name}")

    logger.info(f"Archival complete! Preserved {archived_count} files in {archive_target_dir}")
    return archive_target_dir

if __name__ == "__main__":
    archive_daily_run()
