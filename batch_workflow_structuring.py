#!/usr/bin/env python3
from __future__ import annotations
import csv, json, os, sys, time
from pathlib import Path
import httpx

URL = os.environ.get('WORKFLOW_URL', 'http://124.74.245.74:34045/v1/workflows/run')
TOKEN = os.environ.get('WORKFLOW_TOKEN', '')
ROOT = Path('/home/zhangyuan/mywork/Medical')
DATA = ROOT / 'data'
INPUT = DATA / 'patient_medicalrecord_2017_06_sample20_structured.csv'
OUTDIR = DATA / 'workflow_structured_20_raw'
MANIFEST = DATA / 'workflow_structured_20_raw_manifest.json'
USER = os.environ.get('WORKFLOW_USER', 'medical-structure-batch-20261028')
RETRIES = int(os.environ.get('WORKFLOW_RETRIES', '2'))
TIMEOUT = float(os.environ.get('WORKFLOW_TIMEOUT', '900'))

if not TOKEN:
    raise SystemExit('WORKFLOW_TOKEN is required')

OUTDIR.mkdir(parents=True, exist_ok=True)
OUTDIR.chmod(0o700)
headers = {
    'Accept': '*/*',
    'Authorization': f'Bearer {TOKEN}',
    'Content-Type': 'application/json',
}

with INPUT.open(encoding='utf-8-sig', newline='') as f:
    rows = list(csv.DictReader(f))
if len(rows) != 20:
    raise SystemExit(f'expected 20 input rows, got {len(rows)}')

results = []
with httpx.Client(headers=headers, timeout=TIMEOUT) as client:
    for index, row in enumerate(rows, 1):
        case_id = row.get('病例ID') or f'case-{index:03d}'
        safe_id = f'{index:03d}_{case_id.replace("/", "_")}'
        out = OUTDIR / f'{safe_id}.json'
        if out.exists():
            try:
                old = json.loads(out.read_text(encoding='utf-8'))
                if old.get('workflow_status') == 'succeeded':
                    print(f'{index:02d}/20 SKIP succeeded', flush=True)
                    results.append(old.get('summary', {}))
                    continue
            except Exception:
                pass
        payload = {
            'inputs': {'inpatient_medical_info': row.get('原始病历文本', '')},
            'response_mode': 'blocking',
            'user': USER,
        }
        summary = {
            'index': index, 'case_id': case_id,
            'patient_id': row.get('患者ID', ''), 'visit_id': row.get('就诊ID', ''),
            'source_document': row.get('文书名称', ''),
        }
        saved = None
        for attempt in range(1, RETRIES + 2):
            started = time.time()
            try:
                response = client.post(URL, json=payload)
                elapsed = round(time.time() - started, 3)
                body = response.json()
                data = body.get('data', {}) if isinstance(body, dict) else {}
                outputs = data.get('outputs', {}) if isinstance(data, dict) else {}
                text = outputs.get('text', '') if isinstance(outputs, dict) else ''
                parsed = None
                parse_error = None
                if text:
                    try:
                        parsed = json.loads(text)
                    except Exception as exc:
                        parse_error = str(exc)
                summary.update({
                    'http_status': response.status_code,
                    'workflow_status': data.get('status'),
                    'workflow_run_id': body.get('workflow_run_id') if isinstance(body, dict) else None,
                    'task_id': body.get('task_id') if isinstance(body, dict) else None,
                    'elapsed_seconds': elapsed,
                    'attempt': attempt,
                    'output_json': parsed is not None,
                    'output_parse_error': parse_error,
                })
                saved = {
                    'summary': summary,
                    'input_metadata': {k: row.get(k, '') for k in ('病例ID','患者ID','就诊ID','记录类型','文书名称','科室')},
                    'workflow_response': body,
                    'structured_result': parsed if parsed is not None else text,
                }
                if response.status_code == 200 and data.get('status') == 'succeeded' and parsed is not None:
                    break
                if attempt <= RETRIES:
                    time.sleep(5 * attempt)
            except Exception as exc:
                summary.update({'http_status': None, 'workflow_status': 'request_error', 'attempt': attempt, 'error': repr(exc), 'elapsed_seconds': round(time.time()-started,3)})
                saved = {'summary': summary, 'input_metadata': {k: row.get(k, '') for k in ('病例ID','患者ID','就诊ID','记录类型','文书名称','科室')}, 'error': repr(exc)}
                if attempt <= RETRIES:
                    time.sleep(5 * attempt)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(saved, f, ensure_ascii=False, indent=2)
            f.write('\n')
        results.append(summary)
        print(f'{index:02d}/20 {summary.get("workflow_status")} http={summary.get("http_status")} seconds={summary.get("elapsed_seconds")}', flush=True)

manifest = {
    'input': str(INPUT), 'output_dir': str(OUTDIR), 'count': len(rows),
    'url': URL, 'user': USER, 'raw_records_sent_without_deidentification': True,
    'results': results,
}
fd = os.open(MANIFEST, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w', encoding='utf-8') as f:
    json.dump(manifest, f, ensure_ascii=False, indent=2)
    f.write('\n')
print('manifest', MANIFEST, flush=True)
