# Increment 7 grace interval

Verified locally on 2026-12-01. The publisher waits 60 seconds after confirming a pointer switch that retires a card. A retry after a confirmed switch waits the full interval again. Remote publication rejects a changed duration; an isolated local store can use a shorter interval for testing. A generation without new retirements requires no wait.

Run from the repository root:

```powershell
python -m unittest discover -s scripts -p test_catalog_retention.py -v
```

Observed: four tests passed. The integration test used three synthetic cards and a local two-card limit. It first interrupted publication before the pointer switch, leaving the old pointer. It then injected an interruption after the new pointer had been confirmed but before sleeping. The old card's resources remained present. A subsequent run waited two seconds and failed after its first deletion. Two retries each held the shared local publisher lock and waited at least two seconds; the first finished cleanup and the second made zero additional deletions. The under-limit publication completed without a retirement or wait. The test store was removed afterward. See the [cleanup evidence](cleanup.md) for deletion and Worker route results.
