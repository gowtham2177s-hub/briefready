"""Standalone safe Gemini diagnostic check (never exposes GEMINI_API_KEY)."""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).parent


def load_dotenv():
    env_file = ROOT / '.env'
    if env_file.exists():
        for line in env_file.read_text(encoding='utf-8-sig').splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())


def main():
    parser = argparse.ArgumentParser(description='Verify Gemini API key, model, and JSON output safely.')
    parser.add_argument('--extract', metavar='TEXT', help='Also run ai.extract() on a sample client message.')
    args = parser.parse_args()

    load_dotenv()
    import ai

    print('Gemini configured:', ai.configured())
    print('Gemini model:', os.getenv('GEMINI_MODEL') or '(not set)')

    res = ai.test_connection()
    safe_out = {
        'ok': res['ok'],
        'connected': res['status']['connected'],
        'model': res['status']['model'],
        'latency_ms': res['status']['latency_ms'],
        'error': res.get('error'),
    }
    print(json.dumps(safe_out, indent=2))

    if res['ok'] and args.extract:
        try:
            items, dropped = ai.extract(args.extract)
            print(f'Extract OK: {len(items)} finding(s), {dropped} dropped')
            for f in items:
                print(f" - [{f['kind']}] {f['label']} (quote: {f['quote']!r})")
        except ai.Unavailable as e:
            print(f'Extract failed safely ({e.code}): {e.message}')
            return 1

    return 0 if res['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
