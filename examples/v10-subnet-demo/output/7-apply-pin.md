# Bittensor 11 migration: automatic rewrite

`work` · bittensor 10.5.0 -> 11.3.16 · written

| Findings before | Rewritten | Not rewritten | Left for tasks | Files changed |
|---:|---:|---:|---:|---:|
| 1 | 1 | 0 | 0 | 1 |

## Rewritten

### `requirements.txt` (1)

- L1 `bittensor==10.5.0` -> `bittensor>=11.3.16,<11.4`

## Diff

Lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact patch.

```diff
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,4 +1,4 @@
-bittensor==10.5.0
+bittensor>=11.3.16,<11.4
 fastapi>=0.110
 httpx>=0.27
 pydantic>=2.0
```
