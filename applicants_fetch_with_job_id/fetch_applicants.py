#!/usr/bin/env python3
"""
Fetch Applicants by Funnel ID

Fetches all applicants for each funnel ID from the CSV file.
Handles pagination automatically.

Usage:
    python3 fetch_applicants.py
"""

import json
import csv
import sys
import os
import subprocess
from datetime import datetime
from typing import Dict, List
import time

# API Configuration
API_BASE_URL = "https://us-3.fountain.com/api/v2/applicants"
ACCESS_TOKEN = "jefx-Harxm4OdPHShiAYIw"
COOKIE = "__cf_bm=HMj1xPxiqB.D.VS5i4Kj1W0pnpY.IJeUVd6vcuZ9eZQ-1767372595-1.0.1.1-hzqwZntAzzTl8R0lt.Z0jgYWalySpQnTZlVfcGBTD_o5ybv1A.dwhypaHVSN7hhQNWHQ1bWWGYoD8FmrS7XZV7i7wUC.KF2JTl8nG0gUKhQ; __cf_bm=icm_pwgo7a7KZAJBKFtwXNLAbdxPZswWuIVOye.JqzQ-1768993249-1.0.1.1-3wzi7Taaca83ixG1dsc8cpCxAf47.Urs26VKDP8Zz4MY4Mh5gYruJru4N84Ptz8pKpyt8BCVK6v7iONnamPr60K2c1x_6H2UjKuBC4CI_Ms; _session_id=caa495efdd2521d3543ef40418c0298b"
UPDATED_AT = "2026-01-01T00:00:00.00"
REQUEST_TIMEOUT = 300  # 5 minutes timeout
DELAY_BETWEEN_REQUESTS = 0.2  # Delay in seconds between API requests to avoid rate limiting
DELAY_BETWEEN_FUNNELS = 0.1  # Delay between processing different funnel IDs

# Headers
HEADERS = {
    'X-ACCESS-TOKEN': ACCESS_TOKEN,
    'content-type': 'application/json',
    'Cookie': COOKIE
}

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAY = 5

# Transitions (stage history) fetch
DELAY_BETWEEN_TRANSITION_REQUESTS = 0.1  # Rate limit between transition API calls
TRANSITIONS_REQUEST_TIMEOUT = 30

# Progress tracking
# Progress file path will be set in main() function


def find_source_recursive(obj, depth=0, max_depth=3):
    """
    Recursively search for source in nested structures.
    Based on the reference implementation from funnel_data_fetch.
    """
    if depth > max_depth:
        return ''
    if isinstance(obj, dict):
        # Check multiple possible field names (case-sensitive first)
        for key in ['utm_source', 'source', 'utmSource', 'Source', 'UTM_SOURCE', 'utm-source', 'referral_source']:
            if key in obj and obj[key]:
                value = str(obj[key]).strip()
                if value and value.lower() not in ['none', 'null', '']:
                    return value
        # Also check case-insensitive for keys containing source-related terms
        for key, value in obj.items():
            key_lower = str(key).lower()
            if any(term in key_lower for term in ['utm_source', 'source', 'utm', 'referral', 'origin', 'channel', 'traffic']):
                if value and str(value).strip() and str(value).strip().lower() not in ['none', 'null', '']:
                    return str(value).strip()
        # Recursively search nested objects
        for value in obj.values():
            result = find_source_recursive(value, depth + 1, max_depth)
            if result:
                return result
    elif isinstance(obj, list):
        for item in obj:
            result = find_source_recursive(item, depth + 1, max_depth)
            if result:
                return result
    return ''


def extract_source(applicant_data):
    """
    Extract source from applicant data.
    Based on the reference implementation from funnel_data_fetch.
    """
    if not applicant_data:
        return ''
    
    # Check data field first
    data = applicant_data.get('data', {})
    if data:
        source = find_source_recursive(data)
        if source:
            return source
    
    # Check top-level fields
    for field_name in ['source', 'referral_id', 'referral_source', 'traffic_source']:
        value = applicant_data.get(field_name)
        if value and str(value).strip() and str(value).strip().lower() not in ['none', 'null', '']:
            return str(value).strip()
    
    # Search entire object recursively
    source = find_source_recursive(applicant_data)
    return source


def fetch_applicant_transitions(applicant_id: str, retry_count: int = 0) -> tuple:
    """
    Fetch stage transition history for an applicant.
    GET /api/v2/applicants/{id}/transitions
    Returns (list_of_transitions, None) or (None, error_string).
    Handles pagination (next/next_url). Transition may have transitions, data, or results key.
    """
    url = f"{API_BASE_URL}/{applicant_id}/transitions"
    all_transitions = []
    try:
        while url:
            curl_cmd = [
                'curl', '-s', '--insecure', '--location', url,
                '--header', f'X-ACCESS-TOKEN: {ACCESS_TOKEN}',
                '--header', 'Content-Type: application/json',
                '--header', f'Cookie: {COOKIE}'
            ]
            result = subprocess.run(curl_cmd, capture_output=True, text=True, timeout=TRANSITIONS_REQUEST_TIMEOUT)
            if result.returncode != 0:
                raise Exception(f"Curl failed: {result.stderr}")
            if not result.stdout:
                raise Exception("Empty response")
            data = json.loads(result.stdout)
            page = data.get("transitions") or data.get("data") or data.get("results")
            if page is None and isinstance(data, list):
                page = data
            if page is not None:
                all_transitions.extend(page if isinstance(page, list) else [])
            next_url = data.get("next") or data.get("next_url")
            if next_url and isinstance(next_url, str) and next_url.startswith("http"):
                url = next_url
                time.sleep(DELAY_BETWEEN_TRANSITION_REQUESTS)
            else:
                url = None
        return all_transitions, None
    except subprocess.TimeoutExpired:
        if retry_count < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
            return fetch_applicant_transitions(applicant_id, retry_count + 1)
        return None, "Timeout"
    except json.JSONDecodeError as e:
        if retry_count < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
            return fetch_applicant_transitions(applicant_id, retry_count + 1)
        return None, str(e)
    except Exception as e:
        if retry_count < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
            return fetch_applicant_transitions(applicant_id, retry_count + 1)
        return None, str(e)


def parse_transition_stage(transition: dict) -> dict:
    """
    Extract stage_id, stage_name, stage_created_at from a transition object.
    Matches fountain_upsert mapping: stage_title (Fountain API), stage.id/title, workflow_stage, etc.
    """
    stage = transition.get('stage') or {}
    workflow_stage = transition.get('workflow_stage') or {}
    stage_id = (
        stage.get('id') or workflow_stage.get('id') or
        transition.get('stage_id') or transition.get('workflow_stage_id') or ''
    )
    stage_name = (
        transition.get('stage_title') or
        stage.get('title') or stage.get('name') or
        workflow_stage.get('name') or workflow_stage.get('title') or
        transition.get('workflow_stage_name') or transition.get('stage_name') or
        transition.get('name') or transition.get('title') or ''
    )
    stage_created_at = transition.get('created_at') or transition.get('transitioned_at') or transition.get('date') or ''
    return {'stage_id': stage_id, 'stage_name': stage_name, 'stage_created_at': stage_created_at}


def fetch_applicants_page(funnel_id: str, page: int = 1, per_page: int = 1000, retry_count: int = 0):
    """
    Fetch a single page of applicants for a given funnel ID using curl.
    Uses --insecure flag to bypass SSL issues, following reference implementation.
    
    Args:
        funnel_id: The funnel ID to fetch applicants for
        page: Page number (1-indexed)
        per_page: Number of results per page
        retry_count: Current retry attempt
    
    Returns:
        Response JSON as dictionary or None on error
    """
    # Build URL with query parameters
    params = {
        'funnel_id': funnel_id,
        'page': page,
        'per_page': per_page
    }
    
    # Build query string
    query_string = '&'.join([f"{k}={v}" for k, v in params.items()])
    url = f"{API_BASE_URL}?{query_string}"
    
    try:
        curl_cmd = [
            'curl', '-s', '--insecure', '--location', url,
            '--header', f'X-ACCESS-TOKEN: {ACCESS_TOKEN}',
            '--header', 'content-type: application/json',
            '--header', f'Cookie: {COOKIE}'
        ]
        
        result = subprocess.run(curl_cmd, capture_output=True, text=True, timeout=REQUEST_TIMEOUT)
        
        if result.returncode != 0:
            if retry_count < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
                return fetch_applicants_page(funnel_id, page, per_page, retry_count + 1)
            print(f"  Curl error: {result.stderr}")
            return None
        
        try:
            data = json.loads(result.stdout)
            return data
        except json.JSONDecodeError:
            if retry_count < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
                return fetch_applicants_page(funnel_id, page, per_page, retry_count + 1)
            print(f"  Invalid JSON response: {result.stdout[:200]}")
            return None
            
    except subprocess.TimeoutExpired:
        if retry_count < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
            return fetch_applicants_page(funnel_id, page, per_page, retry_count + 1)
        print(f"  Request timeout")
        return None
    except Exception as e:
        if retry_count < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
            return fetch_applicants_page(funnel_id, page, per_page, retry_count + 1)
        print(f"  Error: {e}")
        return None


def fetch_all_applicants(funnel_id: str) -> List[Dict]:
    """
    Fetch all applicants for a funnel ID, handling pagination.
    
    Args:
        funnel_id: The funnel ID to fetch applicants for
    
    Returns:
        List of all applicants
    """
    all_applicants = []
    page = 1
    per_page = 1000
    
    print(f"  Fetching applicants for funnel ID: {funnel_id}")
    
    while True:
        print(f"    Fetching page {page}...", end=" ", flush=True)
        
        response_data = fetch_applicants_page(funnel_id, page, per_page)
        
        if response_data is None:
            print("Failed")
            break
        
        # Debug: Print response structure for first page to understand format
        if page == 1:
            print(f"\n    [DEBUG] Response type: {type(response_data)}")
            if isinstance(response_data, dict):
                print(f"    [DEBUG] Response keys: {list(response_data.keys())[:10]}")
            elif isinstance(response_data, list):
                print(f"    [DEBUG] Response is list with {len(response_data)} items")
        
        # Handle different possible response structures
        applicants = []
        if isinstance(response_data, list):
            applicants = response_data
        elif isinstance(response_data, dict):
            # Check for common pagination response formats
            if 'applicants' in response_data:
                applicants = response_data['applicants']
            elif 'data' in response_data:
                # Check if data is a list or dict
                data = response_data['data']
                if isinstance(data, list):
                    applicants = data
                elif isinstance(data, dict) and 'applicants' in data:
                    applicants = data['applicants']
            elif 'results' in response_data:
                applicants = response_data['results']
            else:
                # If it's a dict but no known key, check if it has pagination info
                # and assume the whole dict is metadata with applicants elsewhere
                # Try to extract applicants from any array values
                for key, value in response_data.items():
                    if isinstance(value, list) and len(value) > 0:
                        # Check if first item looks like an applicant (has common fields)
                        if isinstance(value[0], dict) and any(field in value[0] for field in ['id', 'applicant_id', 'email', 'name', 'first_name', 'last_name']):
                            applicants = value
                            break
        
        if not applicants:
            print("No applicants found")
            # Debug: Show what we got
            if page == 1:
                print(f"    [DEBUG] Full response (first 500 chars): {str(response_data)[:500]}")
            break
        
        all_applicants.extend(applicants)
        print(f"Found {len(applicants)} applicants (Total: {len(all_applicants)})")
        
        # Check if there are more pages
        # Common pagination indicators:
        # 1. Check if we got fewer results than per_page (last page)
        # 2. Check response for pagination metadata
        has_more = False
        
        if isinstance(response_data, dict):
            # Check for pagination metadata
            if 'pagination' in response_data:
                pagination = response_data['pagination']
                if isinstance(pagination, dict):
                    has_more = pagination.get('has_more', False) or pagination.get('next_page', None) is not None
            elif 'next' in response_data or 'next_page' in response_data:
                has_more = response_data.get('next') is not None or response_data.get('next_page') is not None
            elif 'total_pages' in response_data:
                total_pages = response_data.get('total_pages', 1)
                has_more = page < total_pages
            elif 'total' in response_data:
                total = response_data.get('total', 0)
                has_more = len(all_applicants) < total
        
        # If we got fewer results than requested, we're likely on the last page
        # (unless API doesn't support per_page parameter)
        if not has_more and len(applicants) < per_page:
            has_more = False
        
        if not has_more:
            break
        
        page += 1
        time.sleep(DELAY_BETWEEN_REQUESTS)  # Rate limiting
    
    return all_applicants


def load_progress(progress_file):
    """Load progress from previous run. Returns empty progress on missing/corrupted file."""
    try:
        with open(progress_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {'processed_funnels': [], 'results': {}}
    except json.JSONDecodeError as e:
        print(f"Warning: Progress file is corrupted or truncated ({e}). Starting with no progress.")
        print(f"  To start fresh, you can remove: {progress_file}")
        return {'processed_funnels': [], 'results': {}}


def save_progress(progress_file, processed_funnels, results):
    """Save progress to file (atomic write to avoid corruption on interrupt)."""
    progress_data = {
        'processed_funnels': processed_funnels,
        'results': results,
        'last_update': datetime.now().isoformat()
    }
    tmp_file = progress_file + '.tmp'
    try:
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(progress_data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_file, progress_file)
    except Exception:
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except OSError:
                pass
        raise


def read_funnel_ids(csv_file: str) -> List[str]:
    """
    Read funnel IDs from CSV file.
    
    Args:
        csv_file: Path to CSV file
    
    Returns:
        List of funnel IDs
    """
    funnel_ids = []
    
    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                req_id = row.get('Req ID', '').strip()
                if req_id:
                    funnel_ids.append(req_id)
    except FileNotFoundError:
        print(f"Error: CSV file not found: {csv_file}")
        sys.exit(1)
    except Exception as e:
        print(f"Error reading CSV file: {e}")
        sys.exit(1)
    
    return funnel_ids


def main():
    """Main function to fetch applicants for all funnel IDs."""
    csv_file = os.path.join(os.path.dirname(__file__), 'tcc_jobid.csv')
    progress_file = os.path.join(os.path.dirname(__file__), 'fetch_progress.json')
    
    print(f"[{datetime.now()}] Starting applicant fetch process...")
    print(f"Reading funnel IDs from: {csv_file}")
    
    # Read funnel IDs from CSV first
    funnel_ids = read_funnel_ids(csv_file)
    print(f"Found {len(funnel_ids)} funnel IDs to process")
    
    # Load existing progress
    progress = load_progress(progress_file)
    processed_funnels = set(progress.get('processed_funnels', []))
    existing_results = progress.get('results', {})
    
    # Only count processed funnels that are in the current CSV
    processed_in_current = [fid for fid in processed_funnels if fid in funnel_ids]
    processed_count = len(processed_in_current)
    
    # Filter out already processed funnels
    remaining_funnels = [fid for fid in funnel_ids if fid not in processed_funnels]
    print(f"Already processed (from current CSV): {processed_count}")
    print(f"Remaining to process: {len(remaining_funnels)}\n")
    
    # Results storage - start with existing results
    all_results = {
        'metadata': {
            'fetch_date': progress.get('last_update', datetime.now().isoformat()),
            'total_funnels': len(funnel_ids),
            'processed_funnels': len(processed_funnels),
            'resumed': len(processed_funnels) > 0
        },
        'results': existing_results.copy()
    }
    
    # Process each remaining funnel ID
    for idx, funnel_id in enumerate(remaining_funnels, 1):
        current_position = processed_count + idx
        print(f"\n[{current_position}/{len(funnel_ids)}] Processing funnel ID: {funnel_id}")
        
        try:
            applicants = fetch_all_applicants(funnel_id)
            
            # Extract source for each applicant
            applicants_with_source = []
            for applicant in applicants:
                applicant_copy = applicant.copy() if isinstance(applicant, dict) else applicant
                if isinstance(applicant_copy, dict):
                    source = extract_source(applicant_copy)
                    applicant_copy['extracted_source'] = source
                applicants_with_source.append(applicant_copy)
            
            all_results['results'][funnel_id] = {
                'funnel_id': funnel_id,
                'applicant_count': len(applicants),
                'applicants': applicants_with_source
            }
            
            processed_funnels.add(funnel_id)
            
            print(f"  ✓ Completed: {len(applicants)} applicants found")
            
            # Save progress after each funnel (prevents data loss on timeout)
            save_progress(progress_file, list(processed_funnels), all_results['results'])
            
            # Small delay between funnel IDs
            if idx < len(remaining_funnels):
                time.sleep(DELAY_BETWEEN_FUNNELS)
                
        except KeyboardInterrupt:
            print(f"\n\n[{datetime.now()}] Process interrupted by user.")
            print(f"Saving progress...")
            save_progress(progress_file, list(processed_funnels), all_results['results'])
            print(f"Progress saved. You can resume by running the script again.")
            sys.exit(0)
        except Exception as e:
            print(f"  ✗ Error processing funnel {funnel_id}: {e}")
            # Still mark as processed to avoid retrying failed ones
            processed_funnels.add(funnel_id)
            save_progress(progress_file, list(processed_funnels), all_results['results'])
            continue
    
    # Update metadata
    all_results['metadata']['fetch_date'] = datetime.now().isoformat()
    all_results['metadata']['processed_funnels'] = len(processed_funnels)
    
    # Save final results to JSON file
    output_file = os.path.join(
        os.path.dirname(__file__),
        f'applicants_results_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json'
    )
    
    print(f"\n[{datetime.now()}] Saving final results to: {output_file}")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)
    
    # Print summary
    total_applicants = sum(r['applicant_count'] for r in all_results['results'].values())
    print(f"\n[{datetime.now()}] Fetch complete!")
    print(f"Summary:")
    print(f"  - Total funnels processed: {len(funnel_ids)}")
    print(f"  - Total applicants found: {total_applicants}")
    print(f"  - Results saved to: {output_file}")
    
    # Also create a summary file
    summary_file = os.path.join(
        os.path.dirname(__file__),
        f'applicants_summary_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt'
    )
    with open(summary_file, 'w', encoding='utf-8') as f:
        f.write(f"Applicant Fetch Summary\n")
        f.write(f"{'=' * 50}\n\n")
        f.write(f"Fetch Date: {all_results['metadata']['fetch_date']}\n")
        f.write(f"Total Funnels: {len(funnel_ids)}\n")
        f.write(f"Total Applicants: {total_applicants}\n\n")
        f.write(f"{'=' * 50}\n\n")
        f.write(f"Per Funnel Breakdown:\n\n")
        for funnel_id, result in all_results['results'].items():
            f.write(f"Funnel ID: {funnel_id}\n")
            f.write(f"  Applicants: {result['applicant_count']}\n\n")
    
    print(f"  - Summary saved to: {summary_file}")
    
    # Clean up progress file on successful completion
    if os.path.exists(progress_file):
        print(f"\n[{datetime.now()}] Cleaning up progress file...")
        os.remove(progress_file)
        print(f"  - Progress file removed (processing complete)")
    
    # Also create a CSV file with source information
    csv_file = os.path.join(
        os.path.dirname(__file__),
        f'applicants_with_source_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    )
    
    print(f"\n[{datetime.now()}] Creating CSV file with source: {csv_file}")
    csv_headers = ['Funnel ID', 'Applicant ID', 'Name', 'Email', 'Funnel', 'Stage', 'Created At', 'Updated At', 'Source']
    csv_data = []
    
    for funnel_id, result in all_results['results'].items():
        for applicant in result['applicants']:
            if isinstance(applicant, dict):
                name = applicant.get('first_name', '') + ' ' + applicant.get('last_name', '')
                name = name.strip() or applicant.get('name', '')
                
                funnel = applicant.get('funnel', {})
                funnel_name = funnel.get('title', '') if isinstance(funnel, dict) else ''
                
                stage = applicant.get('stage', {})
                stage_name = stage.get('title', '') if isinstance(stage, dict) else ''
                
                csv_data.append([
                    funnel_id,
                    applicant.get('id', ''),
                    name,
                    applicant.get('email', ''),
                    funnel_name,
                    stage_name,
                    applicant.get('created_at', ''),
                    applicant.get('updated_at', ''),
                    applicant.get('extracted_source', '')
                ])
    
    try:
        with open(csv_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(csv_headers)
            writer.writerows(csv_data)
        print(f"  - CSV file saved to: {csv_file}")
        print(f"  - CSV records: {len(csv_data)}")
    except Exception as e:
        print(f"  - Error creating CSV file: {e}")

    # --- Stage history CSV: one row per applicant per stage ---
    stage_history_csv = os.path.join(
        os.path.dirname(__file__),
        f'applicants_with_stage_history_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    )
    stage_headers = [
        'Funnel ID', 'Applicant ID', 'Name', 'Email', 'Funnel', 'Stage ID', 'Stage Name',
        'Stage Created At', 'Applied At', 'Source', 'Applicant Created At', 'Applicant Updated At'
    ]
    stage_rows = []
    total_applicants = sum(r['applicant_count'] for r in all_results['results'].values())
    current = 0
    print(f"\n[{datetime.now()}] Fetching stage history (transitions) for {total_applicants} applicants...")
    for funnel_id, result in all_results['results'].items():
        for applicant in result['applicants']:
            current += 1
            if current % 100 == 0 or current == total_applicants:
                print(f"  Stage history progress: {current}/{total_applicants} applicants", flush=True)
            if not isinstance(applicant, dict):
                continue
            applicant_id = applicant.get('id', '')
            if not applicant_id:
                continue
            name = applicant.get('first_name', '') + ' ' + applicant.get('last_name', '')
            name = name.strip() or applicant.get('name', '')
            funnel = applicant.get('funnel', {})
            funnel_name = funnel.get('title', '') if isinstance(funnel, dict) else ''
            applied_at = applicant.get('created_at', '')
            source = applicant.get('extracted_source', '')
            created_at = applicant.get('created_at', '')
            updated_at = applicant.get('updated_at', '')
            transitions, err = fetch_applicant_transitions(applicant_id)
            time.sleep(DELAY_BETWEEN_TRANSITION_REQUESTS)
            if err:
                # Fallback: one row with current stage only
                stage = applicant.get('stage', {}) or {}
                stage_id = stage.get('id', '') if isinstance(stage, dict) else ''
                stage_name = stage.get('title', '') if isinstance(stage, dict) else ''
                stage_created_at = applicant.get('last_transitioned_at', '') or updated_at
                stage_rows.append([
                    funnel_id, applicant_id, name, applicant.get('email', ''), funnel_name,
                    stage_id, stage_name, stage_created_at, applied_at, source, created_at, updated_at
                ])
                continue
            if not transitions:
                # No transitions: one row with current stage
                stage = applicant.get('stage', {}) or {}
                stage_id = stage.get('id', '') if isinstance(stage, dict) else ''
                stage_name = stage.get('title', '') if isinstance(stage, dict) else ''
                stage_created_at = applicant.get('last_transitioned_at', '') or updated_at
                stage_rows.append([
                    funnel_id, applicant_id, name, applicant.get('email', ''), funnel_name,
                    stage_id, stage_name, stage_created_at, applied_at, source, created_at, updated_at
                ])
            else:
                for t in transitions:
                    parsed = parse_transition_stage(t)
                    stage_rows.append([
                        funnel_id, applicant_id, name, applicant.get('email', ''), funnel_name,
                        parsed['stage_id'], parsed['stage_name'], parsed['stage_created_at'],
                        applied_at, source, created_at, updated_at
                    ])
    try:
        with open(stage_history_csv, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(stage_headers)
            writer.writerows(stage_rows)
        print(f"\n[{datetime.now()}] Stage history CSV saved to: {stage_history_csv}")
        print(f"  - Rows (one per applicant per stage): {len(stage_rows)}")
    except Exception as e:
        print(f"  - Error creating stage history CSV: {e}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n[{datetime.now()}] Process interrupted by user.")
        print(f"Progress has been saved. Run the script again to resume.")
        sys.exit(0)
    except Exception as e:
        print(f"\n\n[{datetime.now()}] Unexpected error: {e}")
        print(f"Progress has been saved. Run the script again to resume.")
        sys.exit(1)
