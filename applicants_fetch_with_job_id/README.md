# Funnel Applicants Fetch

This script fetches all applicants for each funnel ID listed in the CSV file. It also extracts source information from each applicant using recursive search, following the same pattern as the `funnel_data_fetch` tools.

## Setup

No dependencies required! The script uses Python standard library and `curl` command (standard on Unix systems).

## Usage

Run the script:
```bash
python3 fetch_applicants.py
```

The script will:
1. Read funnel IDs from `tcc_jobid.csv`
2. For each funnel ID, fetch all applicants
3. Handle pagination automatically
4. Extract source information from each applicant (recursively searches nested JSON)
5. Save results to JSON, CSV, and summary files

## Output Files

- `applicants_results_YYYYMMDD_HHMMSS.json` - Complete results with all applicant data including extracted source
- `applicants_with_source_YYYYMMDD_HHMMSS.csv` - CSV file with key fields and source
- `applicants_summary_YYYYMMDD_HHMMSS.txt` - Summary of counts per funnel

## Source Extraction

The script uses recursive source extraction (based on `funnel_data_fetch` implementation):

### Field Names Searched
- `utm_source` (primary)
- `source`
- `utmSource`
- `Source`
- `UTM_SOURCE`
- `utm-source`
- `referral_source`
- And any key containing: 'utm', 'source', 'referral', 'origin', 'channel', 'traffic'

### Extraction Logic
- Recursively searches nested objects (up to 3 levels deep)
- Handles arrays and dictionaries
- Checks `data` field first, then entire object
- Returns first match found

## CSV Output Format

The CSV file includes:
- `Funnel ID` - The funnel UUID
- `Applicant ID` - Applicant UUID
- `Name` - Applicant name (first_name + last_name or name field)
- `Email` - Applicant email
- `Funnel` - Funnel name (from `funnel.title`)
- `Stage` - Stage name (from `stage.title`)
- `Created At` - Creation timestamp
- `Updated At` - Last update timestamp
- `Source` - Extracted source value

## Configuration

You can modify the following constants in `fetch_applicants.py`:
- `per_page` - Number of applicants per page (default: 1000)
- `DELAY_BETWEEN_REQUESTS` - Delay between API requests (default: 0.2 seconds)
- `DELAY_BETWEEN_FUNNELS` - Delay between processing different funnel IDs (default: 0.1 seconds)
- `REQUEST_TIMEOUT` - Timeout for API requests (default: 300 seconds)
- `MAX_RETRIES` - Maximum retry attempts (default: 3)
- `RETRY_DELAY` - Delay between retries (default: 5 seconds)

## API Implementation

- Uses `curl` with `--insecure` flag to bypass SSL certificate issues
- Follows the same pattern as `funnel_data_fetch` scripts
- Automatic retry logic with exponential backoff

## Progress Tracking & Resumption

The script automatically saves progress after each funnel ID is processed to prevent data loss:

- **Progress File**: `fetch_progress.json` - Automatically created and updated
- **Resume Capability**: If the script is interrupted (timeout, Ctrl+C, etc.), simply run it again and it will:
  - Skip already processed funnel IDs
  - Continue from where it left off
  - Merge results with previously processed data
- **Auto-cleanup**: Progress file is automatically removed when all funnels are successfully processed

### To Start Fresh

If you want to start over, simply delete the `fetch_progress.json` file before running the script.

## Notes

- The script handles pagination automatically by checking response structure
- Uses `per_page=1000` to fetch more applicants per API call (reduces number of requests)
- It includes rate limiting delays between requests (reduced to prevent timeouts)
- Debug output is shown for the first page of each funnel to help understand API response format
- Source extraction follows the same recursive pattern as the reference implementation
- Results are saved incrementally after each funnel, so you can stop and resume anytime
- The script prints progress as it processes each funnel ID
- Keyboard interrupt (Ctrl+C) is handled gracefully - progress is saved before exiting
