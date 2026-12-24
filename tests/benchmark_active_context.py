"""Manual synthetic benchmark, not a timing assertion or production load test.

AGENT_WORK_SERVER=/absolute/optimized-server python3 tests/benchmark_active_context.py
Run with baseline and candidate optimized binaries and compare emitted JSON.
"""
import json
import statistics
import time
from test_active_context import ActiveContext

fixture = ActiveContext()
try:
    fixture.setUp()
    opened = fixture.call('a', 'task', 'create', '--title', 'Open')
    held = fixture.call('b', 'task', 'create', '--title', 'Held', '--paths', 'shared')
    held = fixture.call('b', 'claim', held['id'])
    other = fixture.call('a', 'project', 'create', '--name', 'Other')['id']
    results = []
    for history in (0, 2500):
        if history:
            fixture.seed(held, other, terminal_count=history, unrelated_count=history)
        row = {'terminal': history, 'unrelated': history}
        for name, suffix in [('full', '/context'), ('active', '/context?view=active')]:
            fixture.fetch(suffix)  # Warm-up.
            samples = []
            for _ in range(9):
                start = time.perf_counter()
                data = fixture.fetch(suffix)
                samples.append((time.perf_counter() - start) * 1000)
            value = json.loads(data)
            row[name] = {'bytes': len(data), 'tasks': len(value['tasks']),
                         'confirmed_active': value.get('view') == 'active',
                         'median_ms': round(statistics.median(samples), 3)}
        results.append(row)
    print(json.dumps(results, indent=2))
finally:
    fixture.doCleanups()
