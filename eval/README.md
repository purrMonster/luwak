# Scores

20 approved questions about the public repos: 15 with an answer in the notes and 5 without (`public.yaml`).

| Search, 2026-12-23, by words only | Right file first | In the top 5 |
|---|---|---|
| luwak, question as written | 9 of 15 | 14 of 15 |
| Vault Cortex, question as written | 5 of 15 | 8 of 15 |
| Vault Cortex, key words only | 8 of 15 | 11 of 15 |

Read this with care:

- **It isn't Vault Cortex at its best.** By default it also searches by meaning and reorders the results. Both need models
  that couldn't be downloaded where this was run. luwak's own search by meaning was off too.
- Vault Cortex expects an AI to write its queries, and by words alone every word must match. That's why it is scored twice.
- luwak's top 5 are passages, and Vault Cortex's are files, which favours Vault Cortex slightly.
- Claude wrote the questions while building luwak, and the owner approved them.
- Same files for both: 7 repos, without `deprecated/` and pourOver's `docs/later/`. The Vault Cortex image is pinned in `on-node.sh`.

## The full comparison, on grinder

With luwak running there, in a checkout of this repo:

```bash
sudo bash eval/on-node.sh              # search, both tools at their best
sudo bash eval/on-node.sh --answers    # also luwak's answers, for you to mark
```
