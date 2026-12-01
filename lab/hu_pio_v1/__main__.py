"""B01/B02a diagnostics; strategy/EV/strength stages are not implemented."""
import argparse
import json
from pathlib import Path
import sys

from .baseline import execute
from .prices import execute_prices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('baseline', 'coverage', 'prices'))
    parser.add_argument('--spec', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True,
                        help='New unique directory below spec outputRoot; never overwritten')
    args = parser.parse_args()
    try:
        runner = execute_prices if args.command == 'prices' else None
        result = (runner(args.spec, args.output) if runner
                  else execute(args.command, args.spec, args.output))
    except (ValueError, OSError) as error:
        parser.exit(2, f'{type(error).__name__}: {error}\n')
    print(json.dumps({key: result[key] for key in ('status', 'command', 'elapsedSeconds')}
                     | {'receipt': str(args.output / 'receipt.json')}, ensure_ascii=False))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
