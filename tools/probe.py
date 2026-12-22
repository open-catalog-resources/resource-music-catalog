"""Build a small synthetic verification release that is never published."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_catalogue import fixture, group

if __name__ == '__main__':
    fixture(Path(sys.argv[1]), '20261222-000001', [group(1, 'Fixture', ['jazz'], 'Album')])
